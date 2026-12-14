# MAL Copilot - one container image for Google Cloud Run: API + web UI (ADR D-030).
# Build:  docker build -t mal-copilot .                       (without retrieval, small image)
#         docker build --build-arg WITH_RAG=false -t mal-copilot .  (without retrieval, small image; default: with, D-072)
#         add --build-arg GIT_COMMIT=$(git rev-parse HEAD) so experiment manifests name the commit
# Run:    docker run -p 8080:8080 -e MALC_STORAGE_BACKEND=local \
#           -e MALC_LLM_PROVIDER=fake -e MALC_FAKE_FIXTURES_DIR=/app/demo-fixtures mal-copilot
#         then open http://localhost:8080 (offline demo; real providers need a key in the UI settings)

# Base images from Google's Docker Hub mirror (no anonymous pull limits in Cloud Build).
ARG NODE_IMAGE=mirror.gcr.io/library/node:22-alpine
ARG PYTHON_IMAGE=mirror.gcr.io/library/python:3.12-slim

# ---- stage 1: build the web UI (frontend/) -------------------------------------------------------
FROM ${NODE_IMAGE} AS ui
WORKDIR /ui
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ---- stage 2: project documentation for the UI (D-065): every README.md and docs/*.md, paths kept --
FROM ${PYTHON_IMAGE} AS docs
WORKDIR /src
COPY . .
RUN mkdir -p /out && find . \( -name node_modules -o -name .venv -o -name .git -o -path './MAL-LLM *' \) -prune -o -type f \
      \( -name README.md -o -path './docs/*.md' \) -exec cp --parents {} /out \;

# ---- stage 3: API ---------------------------------------------------------------------------------
FROM ${PYTHON_IMAGE}

ARG WITH_RAG=true
# Commit of the source, recorded in every experiment manifest (FR-16; the image has no .git, D-067).
ARG GIT_COMMIT=""
ENV MALC_GIT_COMMIT=${GIT_COMMIT} \
    PYTHONDONTWRITEBYTECODE=1 \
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

# Built web UI, served by the API at / (MALC_FRONTEND_DIST), and the recorded answers of the demo
# case for the offline "fake" provider.
COPY --from=ui /ui/dist /app/ui
COPY cases/demo/fixtures /app/demo-fixtures
# Evaluation cases, legacy baseline prompt, probe predicates and templates (WP7, UI section "Evaluation").
COPY eval /app/eval
# READMEs and docs/ shown on the Documentation page of the UI (D-065).
COPY --from=docs /out /app/repo-docs

# Gemini without a user key does NOT fall back to Vertex AI unless enabled explicitly (D-036):
# deploy/deploy.sh sets MALC_GEMINI_USE_VERTEX=true, a console deployment leaves it off.
ENV PATH="/app/.venv/bin:$PATH" \
    MALC_ENV=gcp \
    MALC_GEMINI_USE_VERTEX=false \
    MALC_STORAGE_BACKEND=gcs \
    MALC_MALC_PATH=/app/malc \
    MALC_RAG_INDEX_PATH=/app/faiss_index \
    MALC_FRONTEND_DIST=/app/ui \
    MALC_EVAL_DIR=/app/eval \
    MALC_DOCS_DIR=/app/repo-docs \
    MALC_DEMO_FIXTURES_DIR=/app/demo-fixtures \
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
