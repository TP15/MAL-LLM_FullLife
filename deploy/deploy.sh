#!/usr/bin/env bash
# Build the image with Cloud Build and deploy it to Cloud Run (see docs/deployment_gcp.md).
# Usage: PROJECT_ID=my-project PROVIDER=gemini [WITH_RAG=true] ./deploy/deploy.sh
set -euo pipefail

: "${PROJECT_ID:?set PROJECT_ID}"
REGION="${REGION:-europe-west1}"
BUCKET="${BUCKET:-${PROJECT_ID}-mal-copilot}"
PROVIDER="${PROVIDER:-gemini}"                 # gemini | anthropic | openai
VERTEX_LOCATION="${VERTEX_LOCATION:-global}"
WITH_RAG="${WITH_RAG:-false}"                  # true: CAPEC retrieval as in MAL-LLM (larger image)
TAG="${TAG:-$(git rev-parse --short HEAD)}"
IMAGE="${REGION}-docker.pkg.dev/${PROJECT_ID}/mal-copilot/api:${TAG}"
SA="mal-copilot-api@${PROJECT_ID}.iam.gserviceaccount.com"

gcloud builds submit --project "$PROJECT_ID" --config deploy/cloudbuild.yaml \
  --substitutions "_IMAGE=${IMAGE},_WITH_RAG=${WITH_RAG}" .

SECRETS=""
case "$PROVIDER" in
  anthropic) SECRETS="--set-secrets=MALC_ANTHROPIC_API_KEY=anthropic-api-key:latest" ;;
  openai)    SECRETS="--set-secrets=MALC_OPENAI_API_KEY=openai-api-key:latest" ;;
esac

# max-instances=1: run documents are additionally protected by GCS generation preconditions, but a
# single instance keeps the in-process run lock authoritative (D-015). Long timeout: a stage call
# may include several LLM calls and repairs.
gcloud run deploy mal-copilot-api --project "$PROJECT_ID" --region "$REGION" --image "$IMAGE" \
  --service-account "$SA" --memory 2Gi --cpu 2 --timeout 3600 --max-instances 1 \
  --set-env-vars "MALC_ENV=gcp,MALC_STORAGE_BACKEND=gcs,MALC_GCS_BUCKET=${BUCKET},MALC_LLM_PROVIDER=${PROVIDER},MALC_VERTEX_PROJECT=${PROJECT_ID},MALC_VERTEX_LOCATION=${VERTEX_LOCATION}" \
  ${SECRETS} --no-allow-unauthenticated

echo "Deployed. Call it with an identity token:"
echo "  curl -H \"Authorization: Bearer \$(gcloud auth print-identity-token)\" \$(gcloud run services describe mal-copilot-api --region $REGION --format 'value(status.url)')/health"
