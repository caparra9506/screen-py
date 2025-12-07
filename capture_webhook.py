#!/usr/bin/env python3
"""Captura la pantalla, sube la imagen a MinIO y envía la URL presignada a un webhook."""

import argparse
import json
import os
import sys
import time
import uuid
from datetime import datetime, timezone
from io import BytesIO
from typing import Optional
from urllib.parse import quote

import boto3
from botocore.config import Config
from PIL import Image
import pyautogui
import requests


def parse_region(region_str: Optional[str]):
    """Convierte 'left,top,width,height' en tupla de enteros."""
    if not region_str:
        return None
    try:
        left, top, width, height = map(int, region_str.split(","))
        if min(width, height) <= 0:
            raise ValueError
        return left, top, width, height
    except ValueError as exc:  # pragma: no cover - validación CLI
        raise argparse.ArgumentTypeError(
            "Usa --region como left,top,width,height con enteros positivos."
        ) from exc


def parse_resize(resize_str: Optional[str]):
    """Convierte 'widthxheight' en tupla de enteros."""
    if not resize_str:
        return None
    try:
        width_str, height_str = resize_str.lower().split("x")
        width, height = int(width_str), int(height_str)
        if min(width, height) <= 0:
            raise ValueError
        return width, height
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            "Usa --resize como widthxheight con enteros positivos (ej: 1280x720)."
        ) from exc


def capture(args):
    """Realiza la captura y devuelve (bytes, tamaño, extensión, content-type)."""
    shot = pyautogui.screenshot(region=args.region)
    shot = transform_image(shot, args)
    buffer = BytesIO()
    format_name = "PNG" if args.format == "png" else "JPEG"
    save_kwargs = {}
    if args.format == "jpeg":
        save_kwargs["quality"] = args.jpeg_quality
        save_kwargs["optimize"] = True
    shot.save(buffer, format=format_name, **save_kwargs)
    content_type = "image/png" if args.format == "png" else "image/jpeg"
    extension = "png" if args.format == "png" else "jpg"
    return buffer.getvalue(), shot.size, extension, content_type


def transform_image(image, args):
    """Aplica escalado y redimensionado para reducir tamaño del payload."""
    shot = image
    if args.scale and args.scale != 1.0:
        width = max(1, int(shot.width * args.scale))
        height = max(1, int(shot.height * args.scale))
        shot = shot.resize((width, height), resample=Image.LANCZOS)
    if args.resize:
        shot = shot.resize(args.resize, resample=Image.LANCZOS)
    return shot


def send_webhook(url, payload, *, timeout):
    """Envía el payload al webhook/API y propaga cualquier error HTTP."""
    resp = requests.post(url, json=payload, timeout=timeout)
    resp.raise_for_status()
    return resp


def capture_and_send(args, *, meta):
    """Orquesta la captura y el envío."""
    image_bytes, (width, height), extension, content_type = capture(args)
    object_key, presigned_url = upload_to_minio(
        args.minio_client,
        bucket=args.minio_bucket,
        prefix=args.minio_prefix,
        body=image_bytes,
        content_type=content_type,
        extension=extension,
        presign_ttl=args.presign_ttl,
    )
    if args.image_link_mode == "console":
        image_url = build_console_url(args, object_key)
    else:
        image_url = presigned_url
    meta = {
        **meta,
        "width": width,
        "height": height,
        "format": args.format,
        "object_key": object_key,
    }
    payload = build_webhook_payload(
        args, image_url=image_url, object_key=object_key, meta=meta
    )
    send_webhook(args.webhook, payload, timeout=args.timeout)


def manual_mode(args, meta):
    """Modo que espera ENTER del usuario para cada captura."""
    print("Modo manual. Presiona ENTER para capturar o escribe q para salir.")
    while True:
        user_input = input("> ").strip().lower()
        if user_input in {"q", "quit", "exit"}:
            break
        try:
            payload_meta = {**meta, "trigger": "manual"}
            capture_and_send(args, meta=payload_meta)
            print("Captura enviada.")
        except Exception as exc:  # pragma: no cover - salida estándar
            print(f"Error al enviar captura: {exc}", file=sys.stderr)


def interval_mode(args, meta):
    """Modo automático que dispara capturas cada N segundos."""
    print(f"Modo automático cada {args.interval} segundos. Ctrl+C para detener.")
    try:
        while True:
            start = time.time()
            try:
                payload_meta = {**meta, "trigger": "interval"}
                capture_and_send(args, meta=payload_meta)
                timestamp = datetime.now().strftime("%H:%M:%S")
                print(f"Captura enviada ({timestamp}).")
            except Exception as exc:  # pragma: no cover - salida estándar
                print(f"Error al enviar captura: {exc}", file=sys.stderr)
            sleep_for = max(0, args.interval - (time.time() - start))
            time.sleep(sleep_for)
    except KeyboardInterrupt:
        print("\nProceso detenido por el usuario.")


def build_parser():
    parser = argparse.ArgumentParser(
        description="Captura la pantalla y envía la imagen a un webhook."
    )
    parser.add_argument("--webhook", required=True, help="URL del webhook objetivo.")
    parser.add_argument(
        "--webhook-mode",
        choices=["match-product", "legacy"],
        default=os.getenv("WEBHOOK_MODE", "match-product"),
        help=(
            "Define el formato del payload enviado. 'match-product' envía URIs minio:// "
            "en frame_urls; 'legacy' usa la estructura original con image_url y meta."
        ),
    )
    parser.add_argument(
        "--interval",
        type=float,
        help="Segundos entre capturas. Si se omite, se usa modo manual.",
    )
    parser.add_argument(
        "--region",
        type=parse_region,
        help="Región a capturar como left,top,width,height.",
    )
    parser.add_argument(
        "--scale",
        type=float,
        help="Factor de escala (0 < valor <= 1). Útil para reducir la resolución.",
    )
    parser.add_argument(
        "--resize",
        type=parse_resize,
        help="Redimensiona la imagen final (ej: 1280x720). Se aplica después de --scale.",
    )
    parser.add_argument(
        "--format",
        choices=["png", "jpeg"],
        default="png",
        help="Formato de salida. JPEG suele producir archivos más ligeros.",
    )
    parser.add_argument(
        "--jpeg-quality",
        type=int,
        default=85,
        help="Calidad JPEG (1-95). Se usa solo si --format=jpeg.",
    )
    parser.add_argument("--tag", help="Etiqueta personalizada para el payload.")
    parser.add_argument(
        "--extra-meta",
        help="JSON adicional para fusionar en el campo meta (ej: '{\"session\":\"demo\"}').",
    )
    parser.add_argument(
        "--username",
        default=os.getenv("STREAM_USERNAME"),
        help="Usuario asociado a la transmisión (ej: @pepita).",
    )
    parser.add_argument(
        "--timeout", type=float, default=10.0, help="Timeout del webhook en segundos."
    )
    parser.add_argument(
        "--minio-endpoint",
        default=os.getenv("MINIO_ENDPOINT", "localhost"),
        help="Host o dominio del servidor MinIO (sin protocolo).",
    )
    parser.add_argument(
        "--minio-port",
        type=int,
        default=int(os.getenv("MINIO_PORT", "443")),
        help="Puerto del servicio MinIO.",
    )
    parser.add_argument(
        "--minio-use-ssl",
        type=str2bool,
        default=env_bool("MINIO_USE_SSL", True),
        help="Indica si se usa HTTPS (true/false).",
    )
    parser.add_argument(
        "--minio-access-key",
        default=os.getenv("MINIO_ACCESS_KEY"),
        help="Access key de MinIO.",
    )
    parser.add_argument(
        "--minio-secret-key",
        default=os.getenv("MINIO_SECRET_KEY"),
        help="Secret key de MinIO.",
    )
    parser.add_argument(
        "--minio-bucket",
        default=os.getenv("MINIO_BUCKET", "live-shopping-frames"),
        help="Bucket donde guardar las capturas.",
    )
    parser.add_argument(
        "--minio-prefix",
        default=os.getenv("MINIO_PREFIX", ""),
        help="Prefijo (carpeta) para los objetos. Déjalo vacío para guardar en la raíz del bucket.",
    )
    parser.add_argument(
        "--minio-region",
        default=os.getenv("MINIO_REGION", "us-east-1"),
        help="Región virtual usada para firmar (por defecto us-east-1).",
    )
    parser.add_argument(
        "--presign-ttl",
        type=int,
        default=int(os.getenv("MINIO_PRESIGN_TTL", "3600")),
        help="Duración (segundos) del enlace presignado enviado al webhook.",
    )
    parser.add_argument(
        "--image-link-mode",
        choices=["presigned", "console"],
        default=os.getenv("IMAGE_LINK_MODE", "presigned"),
        help="Modo de URL para el webhook: presigned S3 (default) o enlace del MinIO Console.",
    )
    parser.add_argument(
        "--minio-console-base-url",
        default=os.getenv("MINIO_CONSOLE_BASE_URL"),
        help="Base URL del Console de MinIO (ej: https://console-minio.example.com). Requerido si --image-link-mode=console.",
    )
    return parser


def env_bool(key, default):
    """Lee booleanos desde variables de entorno."""
    value = os.getenv(key)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def str2bool(value):
    """Convierte strings en booleanos (para argparse)."""
    if isinstance(value, bool):
        return value
    value = value.strip().lower()
    if value in {"1", "true", "yes", "y"}:
        return True
    if value in {"0", "false", "no", "n"}:
        return False
    raise argparse.ArgumentTypeError("Usa true/false para valores booleanos.")


def create_minio_client(args):
    """Crea un cliente boto3 configurado para MinIO."""
    if not args.minio_access_key or not args.minio_secret_key:
        raise RuntimeError(
            "Faltan credenciales de MinIO. Proporciona --minio-access-key y --minio-secret-key "
            "o define las variables de entorno MINIO_ACCESS_KEY / MINIO_SECRET_KEY."
        )
    protocol = "https" if args.minio_use_ssl else "http"
    endpoint_url = f"{protocol}://{args.minio_endpoint}:{args.minio_port}"
    config = Config(signature_version="s3v4", s3={"addressing_style": "path"})
    return boto3.client(
        "s3",
        endpoint_url=endpoint_url,
        aws_access_key_id=args.minio_access_key,
        aws_secret_access_key=args.minio_secret_key,
        region_name=args.minio_region,
        config=config,
    )


def upload_to_minio(client, *, bucket, prefix, body, content_type, extension, presign_ttl):
    """Sube la captura a MinIO y devuelve (object_key, presigned_url)."""
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    filename = f"{timestamp}_{uuid.uuid4().hex}.{extension}"
    clean_prefix = prefix.strip("/") if prefix else ""
    object_key = f"{clean_prefix}/{filename}" if clean_prefix else filename
    client.put_object(
        Bucket=bucket,
        Key=object_key,
        Body=body,
        ContentType=content_type,
    )
    url = client.generate_presigned_url(
        "get_object",
        Params={"Bucket": bucket, "Key": object_key},
        ExpiresIn=presign_ttl,
    )
    return object_key, url


def build_minio_uri(bucket, object_key):
    """Construye un URI tipo minio://bucket/objeto."""
    normalized_key = object_key.lstrip("/")
    return f"minio://{bucket}/{normalized_key}"


def build_console_url(args, object_key):
    """Genera un enlace usando el endpoint del console de MinIO."""
    base_url = args.minio_console_base_url
    if not base_url:
        raise RuntimeError(
            "Define --minio-console-base-url o la variable MINIO_CONSOLE_BASE_URL cuando uses --image-link-mode=console."
        )
    base = base_url.rstrip("/")
    prefix_param = quote(object_key, safe="")
    version_param = "null"
    return (
        f"{base}/api/v1/buckets/{args.minio_bucket}/objects/download"
        f"?preview=true&prefix={prefix_param}&version_id={version_param}"
    )


def build_webhook_payload(args, *, image_url, object_key, meta):
    """Devuelve el payload según el modo configurado."""
    if args.webhook_mode == "match-product":
        frame_uri = build_minio_uri(args.minio_bucket, object_key)
        payload = {"frame_urls": [frame_uri]}
    else:
        capture_id = (meta or {}).get("capture_id", str(uuid.uuid4()))
        payload = {
            "capture_id": capture_id,
            "captured_at": datetime.now(timezone.utc).isoformat(),
            "image_url": image_url,
            "meta": meta or {},
        }
    if args.username:
        payload["username"] = args.username
    return payload


def main():
    parser = build_parser()
    args = parser.parse_args()

    if args.interval is not None and args.interval <= 0:
        parser.error("--interval debe ser positivo.")
    if args.scale is not None and not (0 < args.scale <= 1):
        parser.error("--scale debe ser un valor entre 0 y 1.")
    if args.jpeg_quality and not (1 <= args.jpeg_quality <= 95):
        parser.error("--jpeg-quality debe estar entre 1 y 95.")
    if not args.username:
        try:
            args.username = input("Usuario/TikTok (incluye @ si aplica): ").strip()
        except EOFError:
            args.username = ""
    if not args.username:
        parser.error(
            "Debes especificar un username (usa --username, STREAM_USERNAME o ingrésalo al iniciar)."
        )

    meta = {}
    if args.tag:
        meta["tag"] = args.tag
    if args.extra_meta:
        try:
            meta.update(json.loads(args.extra_meta))
        except json.JSONDecodeError as exc:
            parser.error(f"--extra-meta no es JSON válido: {exc}")
    meta["username"] = args.username

    args.minio_client = create_minio_client(args)

    if args.interval:
        interval_mode(args, meta)
    else:
        manual_mode(args, meta)


if __name__ == "__main__":
    main()
