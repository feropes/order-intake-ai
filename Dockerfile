FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.13.8 /uv /bin/uv
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy

# Dependencies first so code changes don't bust the cache.
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --locked --no-dev --no-install-project

COPY src ./src
COPY data ./data
RUN uv sync --locked --no-dev

ENV PORT=8000 DB_PATH=/data/orders.db CATALOG_PATH=/app/data/catalog.json
RUN mkdir -p /data
EXPOSE 8000
CMD ["/app/.venv/bin/order-intake"]
