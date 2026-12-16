FROM python:3.12-slim

WORKDIR /app

# Install Tesseract OCR & system dependencies for PDF/image rendering
RUN apt-get update && apt-get install -y --no-install-recommends \
    tesseract-ocr \
    tesseract-ocr-eng \
    libgl1 \
    libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

# Set INSTALL_ML_DEPS=true for full sentence-transformers/PyTorch builds on >=2 GB RAM hosts.
# Default (false) installs lightweight dependencies (RapidOCR + deterministic hash embeddings) for <=512 MB hosts.
ARG INSTALL_ML_DEPS=false
COPY requirements-lite.txt requirements-ml.txt requirements.txt ./
RUN if [ "$INSTALL_ML_DEPS" = "true" ]; then \
        pip install --no-cache-dir -r requirements-ml.txt; \
    else \
        pip install --no-cache-dir -r requirements-lite.txt; \
    fi

COPY . .

EXPOSE 8000
CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
