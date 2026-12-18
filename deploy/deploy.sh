#!/usr/bin/env bash
# Build the image (API + web UI) with Cloud Build and deploy it to Cloud Run (docs/deployment_gcp.md).
#
# Usage:
#   PROJECT_ID=my-project ./deploy/deploy.sh                                   # access code, Gemini on Vertex AI
#   PROJECT_ID=my-project ACCESS=iap USERS=user:ann@example.org ./deploy/deploy.sh   # IAP (needs an organization)
#   PROJECT_ID=my-project PROVIDER=anthropic ./deploy/deploy.sh                # server key from Secret Manager
#   PROJECT_ID=my-project DEMO=true ./deploy/deploy.sh                         # offline demo LLM, no API costs
#
# ACCESS decides who can open the service:
#   token    (default) reachable by URL, but every API call needs the access code from Secret Manager
#            (mal-copilot-access-token, created by setup_gcp.sh) - works with a private Google account
#   iap      Identity-Aware Proxy: browser login with a Google account of your organization; only USERS
#   private  IAM only: callers send an identity token (CLI/curl; not usable from a browser)
#   public   anyone with the URL - not recommended: every visitor can use the server's model
#            credentials and read all runs
set -euo pipefail

: "${PROJECT_ID:?set PROJECT_ID}"
REGION="${REGION:-europe-west1}"
SERVICE="${SERVICE:-mal-copilot-api}"
BUCKET="${BUCKET:-${PROJECT_ID}-mal-copilot}"
PROVIDER="${PROVIDER:-gemini}"                 # default provider: gemini | anthropic | openai
MODEL_MAIN="${MODEL_MAIN:-}"                   # pinned main model, e.g. gpt-5.5-2026-04-23 (evaluation, D-070)
VERTEX_LOCATION="${VERTEX_LOCATION:-global}"
WITH_RAG="${WITH_RAG:-true}"                   # CAPEC retrieval as in MAL-LLM (larger image); false: without (D-072)
ACCESS="${ACCESS:-token}"                      # token | iap | private | public
USERS="${USERS:-}"                             # IAP principals, e.g. user:ann@example.org,group:x@example.org
DEMO="${DEMO:-false}"                          # true: offline fake LLM with the demo case's answers
MIN_INSTANCES="${MIN_INSTANCES:-0}"             # 1: keep the instance alive while experiments run (D-084, costs ~24/7)
MEMORY="${MEMORY:-2Gi}"                        # raise (e.g. 4Gi) if the logs show "Memory limit exceeded"
TAG="${TAG:-$(git rev-parse --short HEAD)}"
IMAGE="${REGION}-docker.pkg.dev/${PROJECT_ID}/mal-copilot/api:${TAG}"
SA="mal-copilot-api@${PROJECT_ID}.iam.gserviceaccount.com"

gcloud builds submit --project "$PROJECT_ID" --config deploy/cloudbuild.yaml \
  --substitutions "_IMAGE=${IMAGE},_WITH_RAG=${WITH_RAG},_GIT_COMMIT=$(git rev-parse HEAD)" .

SECRETS=""
case "$PROVIDER" in
  anthropic) SECRETS="--set-secrets=MALC_ANTHROPIC_API_KEY=anthropic-api-key:latest" ;;
  openai)    SECRETS="--set-secrets=MALC_OPENAI_API_KEY=openai-api-key:latest" ;;
esac

ENV_VARS="MALC_ENV=gcp,MALC_STORAGE_BACKEND=gcs,MALC_GCS_BUCKET=${BUCKET},MALC_VERTEX_PROJECT=${PROJECT_ID},MALC_VERTEX_LOCATION=${VERTEX_LOCATION}"
# The image keeps Vertex AI off (D-036); this script enables the API (setup_gcp.sh) and uses it.
ENV_VARS="${ENV_VARS},MALC_GEMINI_USE_VERTEX=true"
# UI and API share one origin (D-030): no cross-origin requests are needed.
ENV_VARS="${ENV_VARS},MALC_CORS_ORIGINS=[]"
if [ "$DEMO" = "true" ]; then
  ENV_VARS="${ENV_VARS},MALC_LLM_PROVIDER=fake,MALC_FAKE_FIXTURES_DIR=/app/demo-fixtures"
  SECRETS=""
else
  ENV_VARS="${ENV_VARS},MALC_LLM_PROVIDER=${PROVIDER}"
  [ -n "$MODEL_MAIN" ] && ENV_VARS="${ENV_VARS},MALC_MODEL_MAIN=${MODEL_MAIN}"
fi

case "$ACCESS" in
  token)   AUTH_FLAGS=(--allow-unauthenticated);           DEPLOY=(gcloud run deploy)
           SECRETS="${SECRETS:+${SECRETS},}MALC_ACCESS_TOKEN=mal-copilot-access-token:latest"
           SECRETS="--set-secrets=${SECRETS#--set-secrets=}" ;;
  iap)     AUTH_FLAGS=(--no-allow-unauthenticated --iap); DEPLOY=(gcloud beta run deploy) ;;
  private) AUTH_FLAGS=(--no-allow-unauthenticated);        DEPLOY=(gcloud run deploy) ;;
  public)  AUTH_FLAGS=(--allow-unauthenticated);           DEPLOY=(gcloud run deploy)
           echo "WARNING: ACCESS=public exposes the service and all runs to anyone with the URL." >&2 ;;
  *) echo "ACCESS must be token, iap, private or public" >&2; exit 2 ;;
esac

# max-instances=1: run documents are additionally protected by GCS generation preconditions, but a
# single instance keeps the in-process run lock authoritative (D-015). Long timeout: a stage call
# may include several LLM calls and repairs (the UI waits for the synchronous request).
# --no-cpu-throttling: evaluation experiments run in a worker thread after the start request has
# returned; with request-based CPU the thread is starved between requests and an experiment never
# finishes (D-048). CPU is then billed for the lifetime of the instance, not only per request.
# --min-instances: Cloud Run still shuts an instance down after up to 15 minutes without requests, even
# with --no-cpu-throttling; that kills a background experiment (shown as interrupted). MIN_INSTANCES=1
# keeps it (D-084).
"${DEPLOY[@]}" "$SERVICE" --project "$PROJECT_ID" --region "$REGION" --image "$IMAGE" \
  --service-account "$SA" --memory "$MEMORY" --cpu 2 --timeout 3600 \
  --min-instances "$MIN_INSTANCES" --max-instances 1 --no-cpu-throttling \
  --set-env-vars "^@^${ENV_VARS//,/@}" \
  ${SECRETS} "${AUTH_FLAGS[@]}"

URL=$(gcloud run services describe "$SERVICE" --project "$PROJECT_ID" --region "$REGION" --format 'value(status.url)')

if [ "$ACCESS" = "iap" ]; then
  # IAP calls the service on behalf of the user: its service agent needs the invoker role.
  NUMBER=$(gcloud projects describe "$PROJECT_ID" --format 'value(projectNumber)')
  gcloud run services add-iam-policy-binding "$SERVICE" --project "$PROJECT_ID" --region "$REGION" \
    --member "serviceAccount:service-${NUMBER}@gcp-sa-iap.iam.gserviceaccount.com" --role roles/run.invoker >/dev/null
  IFS=',' read -ra PRINCIPALS <<< "$USERS"
  for principal in "${PRINCIPALS[@]}"; do
    [ -n "$principal" ] || continue
    gcloud beta iap web add-iam-policy-binding --project "$PROJECT_ID" --region "$REGION" \
      --resource-type cloud-run --service "$SERVICE" \
      --member "$principal" --role roles/iap.httpsResourceAccessor >/dev/null
    echo "IAP access granted to ${principal}"
  done
  echo "Deployed. Open ${URL} in a browser and sign in with a Google account that has access."
  [ -n "$USERS" ] || echo "No USERS given: grant access with USERS=user:<email> ./deploy/deploy.sh or in the console (Security > IAP)."
elif [ "$ACCESS" = "token" ]; then
  echo "Deployed. Open ${URL} and sign in with the access code:"
  echo "  gcloud secrets versions access latest --secret=mal-copilot-access-token --project ${PROJECT_ID}"
elif [ "$ACCESS" = "private" ]; then
  echo "Deployed. Call it with an identity token:"
  echo "  curl -H \"Authorization: Bearer \$(gcloud auth print-identity-token)\" ${URL}/health"
else
  echo "Deployed publicly at ${URL}"
fi
