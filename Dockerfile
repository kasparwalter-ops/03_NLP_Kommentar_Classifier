FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HOME=/models \
    TOKENIZERS_PARALLELISM=false

WORKDIR /app

# torch als CPU-Wheel (ohne CUDA, deutlich kleineres Image), danach die übrigen Pakete
RUN pip install torch==2.11.0 --index-url https://download.pytorch.org/whl/cpu
COPY requirements.txt .
RUN pip install -r requirements.txt

# Nicht als root laufen; Modell-Cache gehört dem Service-User
RUN useradd --create-home --uid 1000 appuser \
    && mkdir -p /models && chown appuser:appuser /models
COPY --chown=appuser:appuser app ./app
USER appuser

EXPOSE 8080

# Healthy erst, wenn das Modell geladen ist (/healthz liefert vorher 503)
HEALTHCHECK --interval=15s --timeout=5s --start-period=600s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8080/healthz', timeout=4)"

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]
