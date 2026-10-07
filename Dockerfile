# MAL Copilot API - container image for Google Cloud Run.
# Build:  docker build -t mal-copilot .                       (without retrieval, small image)
#         docker build --build-arg WITH_RAG=true -t mal-copilot .   (+ CAPEC retrieval as in MAL-LLM)
# Run:    docker run -p 8080:8080 -e MALC_LLM_PROVIDER=fake -e MALC_STORAGE_BACKEND=local mal-copilot
FROM python:3.12-slim

ARG WITH_RAG=false
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /usr/local/bin/uv
WORKDIR /app

# libgomp1 is needed by faiss (retrieval), as in the original MAL-LLM image.
RUN if [ "$WITH_RAG" = "true" ]; then \
      apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*; \
    fi

# Dependencies first (cached layer), then the project itself.
COPY pyproject.toml uv.lock README.md ./
RUN EXTRAS="--extra all"; [ "$WITH_RAG" = "true" ] && EXTRAS="$EXTRAS --extra rag"; \
    uv sync --frozen --no-dev $EXTRAS --no-install-project
COPY src ./src
RUN EXTRAS="--extra all"; [ "$WITH_RAG" = "true" ] && EXTRAS="$EXTRAS --extra rag"; \
    uv sync --frozen --no-dev $EXTRAS --no-editable

# Reference MAL compiler (malc 0.2.0) and CAPEC index of the original MAL-LLM backend (D-017).
COPY ["MAL-LLM Backend/deployment_folder/malc", "/app/malc"]
COPY ["MAL-LLM Backend/deployment_folder/faiss_index", "/app/faiss_index"]
RUN chmod +x /app/malc

ENV PATH="/app/.venv/bin:$PATH" \
    MALC_ENV=gcp \
    MALC_STORAGE_BACKEND=gcs \
    MALC_MALC_PATH=/app/malc \
    MALC_RAG_INDEX_PATH=/app/faiss_index \
    SENTENCE_TRANSFORMERS_HOME=/app/model_cache

# Bake the embedding model into the image (avoids HuggingFace rate limits on cold starts).
RUN if [ "$WITH_RAG" = "true" ]; then \
      python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('sentence-transformers/all-mpnet-base-v2')"; \
    fi

# Run as an unprivileged user.
RUN useradd --create-home appuser
USER appuser

# Cloud Run sets $PORT (default 8080).
CMD ["sh", "-c", "exec uvicorn mal_copilot.api.app:app --host 0.0.0.0 --port ${PORT:-8080}"]
