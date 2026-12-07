#!/usr/bin/env sh
set -e

echo "Running Alembic database migrations..."
alembic upgrade head

if [ "${RUN_SEED_ON_START:-false}" = "true" ]; then
  echo "Seeding initial database catalog..."
  python -m app.utils.seed
fi

echo "Starting FastAPI production server..."
exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers "${UVICORN_WORKERS:-2}"
