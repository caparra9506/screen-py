# 📸 Screen Capture to Webhook

CLI para **capturar la pantalla** (completa o por región), **subir cada imagen a MinIO** y **avisar a un endpoint HTTP** con el URI `minio://bucket/objeto` listo para ser procesado por el API `match_product` u otro servicio compatible.

## ✨ Características

- Captura pantalla completa o por región (`left,top,width,height`).
- Modo manual (ENTER) o automático por intervalos.
- PNG o JPEG con escala/redimensionado para reducir peso.
- Sube a un bucket MinIO (S3-compatible) y genera enlaces presignados.
- El endpoint recibe un JSON con `frame_urls` y el `username` asociado (ej: `@pepita`).
- Compatible con Windows, macOS y Linux (requiere entorno gráfico).

## 📦 Requisitos

```bash
pip install -r requirements.txt
```

## 🚀 Uso rápido

```bash
python capture_webhook.py \
  --webhook "http://72.61.76.1:8002/match_product" \
  --username "@pepita" \
  --interval 5 \
  --format jpeg \
  --jpeg-quality 75 \
  --scale 0.5
```

### Opciones principales

| Opción | Descripción |
| --- | --- |
| `--interval <seg>` | Intervalo entre capturas (sin valor → modo manual). |
| `--webhook-mode match-product` | Payload con `frame_urls` (`match_product`) o formato legado (`legacy`). |
| `--username @pepita` | Usuario/TikTok asociado a la transmisión (se solicitará al iniciar si falta). |
| `--region left,top,width,height` | Limita la captura a una región específica. |
| `--scale 0.5` | Escalado proporcional (0-1). |
| `--resize 1280x720` | Tamaño fijo tras aplicar `--scale`. |
| `--format jpeg --jpeg-quality 80` | Formato/calidad de compresión. |
| `--tag <texto>` | Etiqueta personalizada incluida en el payload. |
| `--extra-meta '{"k":"v"}'` | JSON adicional en `meta`. |
| `--timeout <seg>` | Timeout del webhook (default 10s). |
| `--minio-endpoint <host>` | Host de MinIO (default `MINIO_ENDPOINT`). |
| `--minio-port 443` | Puerto de MinIO. |
| `--minio-use-ssl true/false` | HTTPS (true) o HTTP (false). |
| `--minio-access-key <key>` | Access key (o `MINIO_ACCESS_KEY`). |
| `--minio-secret-key <key>` | Secret key (o `MINIO_SECRET_KEY`). |
| `--minio-bucket live-shopping-frames` | Bucket destino. |
| `--minio-prefix carpeta` | Prefijo opcional para las capturas (vacío = raíz del bucket). |
| `--presign-ttl 3600` | Expiración del enlace presignado (segundos). |
| `--image-link-mode console` | Usa la URL del MinIO Console (solo en `--webhook-mode legacy`). |
| `--minio-console-base-url https://console-minio...` | Base URL para generar enlaces `preview=true`. |

Modo manual:

```bash
python capture_webhook.py --webhook "<URL>" --format jpeg --minio-access-key ... --minio-secret-key ...
```

> ¿Necesitas el comportamiento anterior (enlazar `image_url` + `meta` para un webhook propio)? Inicia el script con `--webhook-mode legacy` y seguirá funcionando como antes.
>
> Si omites `--username` (o la variable `STREAM_USERNAME`), el script te pedirá uno al iniciar.

### Configuración MinIO (ejemplo productivo)

```bash
export MINIO_ENDPOINT=minio-minio.shblkb.easypanel.host
export MINIO_PORT=443
export MINIO_USE_SSL=true
export MINIO_ACCESS_KEY=admin
export MINIO_SECRET_KEY=password
export MINIO_BUCKET=live-shopping-frames
export STREAM_USERNAME=@pepita
export MINIO_CONSOLE_BASE_URL=https://console-minio-minio.shblkb.easypanel.host
# export MINIO_PREFIX=  # déjala vacía para guardar en la raíz
```

Con esas variables ya no necesitas pasar los flags equivalentes.

## 🧩 Payload enviado

Por defecto (`--webhook-mode match-product`) el API recibe:

```json
{
  "frame_urls": [
    "minio://live-shopping-frames/20240603T123456_<hash>.jpg"
  ],
  "username": "@pepita"
}
```

Si necesitas el formato original activa `--webhook-mode legacy` y el payload vuelve a:

```json
{
  "capture_id": "a7a3d1df-4acd-4b42-9c32-1d07693f63f4",
  "captured_at": "2024-06-03T12:34:56.789Z",
  "image_url": "https://minio-minio.shblkb.easypanel.host/live-shopping-frames/20240603T123456_<hash>.jpg?...",
  "meta": {
    "width": 1280,
    "height": 720,
    "trigger": "interval",
    "format": "jpeg",
    "object_key": "20240603T123456_<hash>.jpg",
    "tag": "demo"
  },
  "username": "@pepita"
}
```

## ⚙️ Ejecución en producción

1. Instala dependencias (`pip install -r requirements.txt`).
2. Configura las credenciales/endpoint de MinIO (variables o flags).
3. Apunta el script al endpoint deseado (`--webhook ...`; por defecto se usa el payload `match-product`).
4. Usa `--interval` para envíos automáticos o modo manual sin el flag.
5. Ejecuta tras un supervisor (systemd, pm2, etc.) si debe quedar corriendo.

> **macOS:** recuerda otorgar permisos de *Screen Recording* al intérprete de Python.

## 📄 Licencia

MIT.
