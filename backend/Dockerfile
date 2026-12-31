FROM python:3.12-slim-bookworm
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends libzbar0 tesseract-ocr tesseract-ocr-eng && rm -rf /var/lib/apt/lists/*
COPY backend/requirements.txt backend/requirements.txt
RUN --mount=type=secret,id=ca,target=/etc/ssl/certs/ca-certificates.crt pip install --cert /etc/ssl/certs/ca-certificates.crt --no-cache-dir -r backend/requirements.txt
COPY src src
COPY backend backend
COPY data/sample_invoices data/sample_invoices
RUN chmod -R a+rX src backend data && useradd --create-home fiscal && mkdir /app/storage /app/backups && chown fiscal /app/storage /app/backups
ENV FISCALGUARD_DB=/app/storage/fiscalguard.db
VOLUME ["/app/storage"]
USER fiscal
CMD ["sh","-c","exec uvicorn src.api:app --no-access-log --host 0.0.0.0 --port ${PORT:-8100}"]
