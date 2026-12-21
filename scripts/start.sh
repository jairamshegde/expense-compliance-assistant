#!/bin/sh
# Container start: bring the schema up to date, create or update the two accounts, then serve.
# Render's free plan has no pre-deploy step, so both run here; both are safe to repeat.
set -eu

alembic upgrade head
python scripts/seed_users.py
# --no-proxy-headers: the API reads X-Forwarded-For itself, from trusted hops only.
exec uvicorn expense_compliance.api.main:create_app --factory \
    --host 0.0.0.0 --port "${PORT:-8000}" --no-proxy-headers
