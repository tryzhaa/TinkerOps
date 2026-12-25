# Build from the repository root: docker build -f apps/api/Dockerfile .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

COPY apps/api/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY packages/common/python /app/packages/common/python
COPY apps/api/src /app/apps/api/src
COPY apps/api/migrations /app/apps/api/migrations
COPY apps/api/alembic.ini /app/apps/api/alembic.ini

ENV PYTHONPATH=/app/apps/api/src:/app/packages/common/python
RUN useradd --system --no-create-home app
USER app
WORKDIR /app/apps/api

# Cloud Run supplies $PORT. Migrations are a separate, approved pipeline step, never run at boot.
CMD ["sh", "-c", "exec uvicorn main:app --host 0.0.0.0 --port ${PORT:-8080}"]
