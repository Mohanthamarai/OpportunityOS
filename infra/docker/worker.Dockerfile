FROM python:3.12-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

COPY --from=ghcr.io/astral-sh/uv:0.6.14 /uv /uvx /bin/
COPY apps/api/pyproject.toml apps/api/README.md ./
COPY apps/api/src ./src

RUN uv pip install --system --no-cache ".[s3]" && useradd --create-home --shell /bin/bash appuser
USER appuser

CMD ["celery", "-A", "opportunityos.workers.celery_app:celery_app", "worker", "--loglevel=info", "-Q", "default,ingest,extract"]
