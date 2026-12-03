FROM python:3.13-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    curl \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu torch

COPY pyproject.toml ./
COPY decimate_api ./decimate_api

RUN pip install --no-cache-dir ".[crawl,embeddings]"

RUN mkdir -p /app/data

EXPOSE 8000

CMD ["uvicorn", "decimate_api.main:app", "--host", "0.0.0.0", "--port", "8000"]
