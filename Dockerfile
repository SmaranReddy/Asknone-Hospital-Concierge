# AskNone prototype: one Streamlit process + SQLite on a mounted volume. Synthetic data only.
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    ASKNONE_DB_PATH=/data/asknone.db \
    ASKNONE_DEMO=1 \
    ASKNONE_USE_LLM=0

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
RUN useradd --create-home --uid 10001 asknone && mkdir -p /data && chown asknone /data
USER asknone
VOLUME ["/data"]
EXPOSE 8501

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8501/_stcore/health', timeout=4).read()==b'ok' else 1)"

# Secrets (ANTHROPIC_API_KEY) come from the runtime environment, e.g. `docker run --env-file .env`; never baked into the image.
CMD ["streamlit", "run", "app.py", "--server.address=0.0.0.0", "--server.port=8501", "--server.headless=true"]
