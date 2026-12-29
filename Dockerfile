# AskNone: one image for the app, the worker, the demo gate and the one-shot initialiser. Synthetic data only.
# No dataset, database or secret is in the image (.dockerignore); they are mounted or passed at run time. See DEPLOYMENT.md.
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
# Streamlit's own loading page shows AskNone instead of its placeholder and developer controls
RUN python scripts/demo_loading_page.py
RUN useradd --create-home --uid 10001 asknone && mkdir -p /data /backups && chown asknone /data /backups
USER asknone
EXPOSE 8501

HEALTHCHECK --interval=30s --timeout=20s --start-period=40s --retries=3 \
  CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8501/_stcore/health', timeout=4).read()==b'ok' else 1)"]

CMD ["streamlit", "run", "app.py", "--server.address=0.0.0.0", "--server.port=8501", "--server.headless=true"]
