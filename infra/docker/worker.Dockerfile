FROM python:3.12-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

COPY --from=ghcr.io/astral-sh/uv:0.6.14 /uv /uvx /bin/
COPY apps/api/pyproject.toml apps/api/uv.lock apps/api/README.md ./
COPY apps/api/src ./src

RUN uv export --frozen --no-dev --extra s3 --no-emit-project --format requirements-txt -o /tmp/requirements.txt \
    && uv pip install --system --no-cache -r /tmp/requirements.txt \
    && uv pip install --system --no-cache --no-deps . \
    && rm /tmp/requirements.txt \
    && useradd --create-home --shell /bin/bash appuser
USER appuser

CMD ["celery", "-A", "opportunityos.workers.celery_app:celery_app", "worker", "--loglevel=info", "-Q", "default,ingest,extract"]
