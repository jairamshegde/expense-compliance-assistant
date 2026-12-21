# The web client, built once. Only the public demo login is passed in: Render passes every
# environment variable as a build argument, and an undeclared one never reaches the image.
FROM node:24-slim AS web
WORKDIR /web
ARG VITE_DEMO_USERNAME
ARG VITE_DEMO_PASSWORD
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

# The API. It runs from the source tree: settings find data/ and web/dist from there.
FROM python:3.12-slim
WORKDIR /app
ENV PYTHONPATH=/app/src \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    TIKTOKEN_CACHE_DIR=/app/.tiktoken
COPY requirements.txt ./
RUN pip install -r requirements.txt
# The message cap's tokenizer, fetched now so a cold start does not download it.
RUN python -c "import tiktoken; tiktoken.get_encoding('o200k_base')"
COPY alembic.ini ./
COPY migrations/ migrations/
COPY data/ data/
COPY src/ src/
COPY scripts/seed_users.py scripts/start.sh scripts/
COPY --from=web /web/dist web/dist
RUN useradd --create-home --uid 10001 app && chown -R app /app/.tiktoken
USER app
CMD ["scripts/start.sh"]
