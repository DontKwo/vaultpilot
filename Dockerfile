FROM node:22-alpine AS ui-builder

WORKDIR /ui
COPY ui/package.json ./
RUN npm install --no-audit --no-fund
COPY ui ./
COPY assets/logo.png ./public/logo.png
RUN npm run build

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src \
    VAULTPILOT_HOST=0.0.0.0 \
    VAULTPILOT_PORT=8080

RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    libimage-exiftool-perl \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY pyproject.toml README.md main.py ./
COPY src ./src
COPY assets ./assets
COPY --from=ui-builder /src/vaultpilot/gui/dist ./src/vaultpilot/gui/dist

RUN pip install --no-cache-dir .

RUN mkdir -p /data/archive /data/work && chown -R nobody:nogroup /data /app

USER nobody
EXPOSE 8080

ENTRYPOINT ["vaultpilot", "--headless", "--host", "0.0.0.0", "--port", "8080"]
