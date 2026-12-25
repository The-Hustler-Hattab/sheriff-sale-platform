FROM ghcr.io/astral-sh/uv:0.13.14 AS uv
FROM python:3.12-slim-bookworm

COPY --from=uv /uv /usr/local/bin/uv
ENV UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PLAYWRIGHT_BROWSERS_PATH=/opt/playwright \
    SHERIFF_DATA_DIR=/data \
    PYTHONUNBUFFERED=1
WORKDIR /app

COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-default-groups --no-install-project \
    && apt-get update \
    && apt-get install -y --no-install-recommends libatomic1 tesseract-ocr tesseract-ocr-eng tini \
    && .venv/bin/playwright install --with-deps --only-shell chromium \
    && rm -rf /var/lib/apt/lists/*

COPY src ./src
COPY alembic.ini ./
RUN uv sync --locked --no-default-groups --no-editable \
    && useradd --uid 10001 --create-home pipeline \
    && mkdir -p /data \
    && chown pipeline:pipeline /data

USER 10001:10001
ENTRYPOINT ["/usr/bin/tini", "--", "/app/.venv/bin/sheriff-pipeline"]
CMD ["sync", "sheriff-sales"]

