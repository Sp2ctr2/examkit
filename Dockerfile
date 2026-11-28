# examkit server: the full engine + web UI, accounts on, data in /data
#   docker build -t examkit .  &&  docker run -p 8765:8765 -v examkit-data:/data -e EK_CORS=https://sp2ctr2.github.io examkit
FROM python:3.12-slim-bookworm
ENV DEBIAN_FRONTEND=noninteractive PYTHONUNBUFFERED=1 PYTHONUTF8=1 EK_SKIP_TESSERACT=1 \
    PLAYWRIGHT_BROWSERS_PATH=/opt/pw-browsers NODE_PATH=/app/node_modules
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates gnupg poppler-utils git \
 && curl -fsSL https://deb.nodesource.com/setup_20.x | bash - && apt-get install -y --no-install-recommends nodejs \
 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
RUN pip install --no-cache-dir opencv-python-headless pillow pillow-heif onnxruntime pyyaml numpy huggingface_hub \
 && npm install --no-save --no-audit --no-fund playwright@1 \
 && npx playwright install --with-deps chromium && rm -rf /var/lib/apt/lists/*
COPY . /app
RUN bash setup.sh && chmod +x ek && (useradd -m -u 1000 user || true) \
 && mkdir -p /data && chown -R 1000:1000 /data /app
# runs as an ordinary user (uid 1000, as Hugging Face Spaces require)
USER 1000
ENV HOME=/home/user
ENV EK_HOST=0.0.0.0 PORT=8765 EK_JOBS=2
EXPOSE 8765
VOLUME ["/data"]
CMD ["sh", "-c", "python3 engine/ui_server.py /data --users ${EK_EXTRA:-}"]
