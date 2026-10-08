#!/usr/bin/env bash
# One-time setup of the Google Cloud resources for MAL Copilot (see docs/deployment_gcp.md).
# Deliberately minimal (D-015): Cloud Run + Cloud Storage + Secret Manager + Artifact Registry.
# Usage: PROJECT_ID=my-project ./deploy/setup_gcp.sh
set -euo pipefail

: "${PROJECT_ID:?set PROJECT_ID}"
REGION="${REGION:-europe-west1}"
BUCKET="${BUCKET:-${PROJECT_ID}-mal-copilot}"
SA_NAME="mal-copilot-api"
SA="${SA_NAME}@${PROJECT_ID}.iam.gserviceaccount.com"

gcloud config set project "$PROJECT_ID"

echo "== 1. Enable APIs"
gcloud services enable run.googleapis.com storage.googleapis.com secretmanager.googleapis.com \
  artifactregistry.googleapis.com cloudbuild.googleapis.com aiplatform.googleapis.com iap.googleapis.com

echo "== 2. Service account for the Cloud Run service (no key files)"
gcloud iam service-accounts describe "$SA" >/dev/null 2>&1 || \
  gcloud iam service-accounts create "$SA_NAME" --display-name="MAL Copilot API"
# Gemini (and Claude on Vertex AI) through Vertex AI:
gcloud projects add-iam-policy-binding "$PROJECT_ID" --member="serviceAccount:$SA" \
  --role=roles/aiplatform.user --condition=None >/dev/null

echo "== 3. Bucket for run documents and artifacts (versioned, region $REGION)"
gcloud storage buckets describe "gs://$BUCKET" >/dev/null 2>&1 || \
  gcloud storage buckets create "gs://$BUCKET" --location="$REGION" --uniform-bucket-level-access
gcloud storage buckets update "gs://$BUCKET" --versioning
gcloud storage buckets add-iam-policy-binding "gs://$BUCKET" --member="serviceAccount:$SA" \
  --role=roles/storage.objectAdmin >/dev/null

echo "== 4. Container registry"
gcloud artifacts repositories describe mal-copilot --location="$REGION" >/dev/null 2>&1 || \
  gcloud artifacts repositories create mal-copilot --repository-format=docker --location="$REGION"

echo "== 5. Secrets for non-Google providers (values are read from stdin, never from arguments)"
for secret in anthropic-api-key openai-api-key; do
  gcloud secrets describe "$secret" >/dev/null 2>&1 || gcloud secrets create "$secret" --replication-policy=automatic
  gcloud secrets add-iam-policy-binding "$secret" --member="serviceAccount:$SA" \
    --role=roles/secretmanager.secretAccessor >/dev/null
done
echo "Add secret values with:  printf '%s' \"\$KEY\" | gcloud secrets versions add anthropic-api-key --data-file=-"

echo "== 6. Access code of the public deployment (D-033): random, stored only in Secret Manager"
if ! gcloud secrets describe mal-copilot-access-token >/dev/null 2>&1; then
  gcloud secrets create mal-copilot-access-token --replication-policy=automatic
  openssl rand -base64 24 | tr -d '\n' | gcloud secrets versions add mal-copilot-access-token --data-file=-
fi
gcloud secrets add-iam-policy-binding mal-copilot-access-token --member="serviceAccount:$SA" \
  --role=roles/secretmanager.secretAccessor >/dev/null
echo "Show the access code with:  gcloud secrets versions access latest --secret=mal-copilot-access-token"
echo "Done. Bucket: gs://$BUCKET  Service account: $SA"
