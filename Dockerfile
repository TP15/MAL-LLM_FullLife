# MAL Copilot API - container image for Google Cloud Run.
# Build:  docker build -t mal-copilot .
# Run:    docker run -p 8080:8080 -e MALC_LLM_PROVIDER=fake mal-copilot
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /usr/local/bin/uv
WORKDIR /app

# Dependencies first (cached layer), then the project itself.
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --extra all --no-install-project
COPY src ./src
RUN uv sync --frozen --no-dev --extra all --no-editable

ENV PATH="/app/.venv/bin:$PATH" \
    MALC_ENV=gcp \
    MALC_STORAGE_BACKEND=gcs

# Run as an unprivileged user.
RUN useradd --create-home appuser
USER appuser

# Cloud Run sets $PORT (default 8080).
CMD ["sh", "-c", "exec uvicorn mal_copilot.api.app:app --host 0.0.0.0 --port ${PORT:-8080}"]
