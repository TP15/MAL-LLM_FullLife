# Deployment on Google Cloud

The deployment is deliberately simple (ADR D-015): **one Cloud Run service**, **one Cloud Storage
bucket**, **Secret Manager** for third-party API keys and a **service account** for Vertex AI. There
is no database: each run is one versioned JSON document in the bucket, next to its
content-addressed artifacts.

```mermaid
flowchart LR
    FE[Frontend / CLI / curl] -->|HTTPS + IAM identity token| CR[Cloud Run<br/>mal-copilot-api]
    CR -->|service account| VA[Vertex AI<br/>Gemini · Claude on Vertex]
    CR -->|API key from Secret Manager| EXT[Anthropic API / OpenAI API]
    CR --> GCS[(Cloud Storage bucket<br/>runs/&lt;id&gt;/lco.json<br/>runs/&lt;id&gt;/&lt;stage&gt;/&lt;sha256&gt;.*)]
    SM[Secret Manager] -.-> CR
```

## 1. One-time setup

Prerequisites: a Google Cloud project with billing, `gcloud` installed and logged in.

```bash
PROJECT_ID=<project> ./deploy/setup_gcp.sh
```

The script ([deploy/setup_gcp.sh](../deploy/setup_gcp.sh)) enables the required APIs, creates the
service account `mal-copilot-api` (role `roles/aiplatform.user`, object admin on the bucket, secret
accessor on the two secrets), a versioned bucket `<project>-mal-copilot` in `europe-west1`, an
Artifact Registry repository and the secrets `anthropic-api-key` / `openai-api-key`. Secret values
are added separately and never appear on the command line:

```bash
printf '%s' "$ANTHROPIC_KEY" | gcloud secrets versions add anthropic-api-key --data-file=-
printf '%s' "$OPENAI_KEY"    | gcloud secrets versions add openai-api-key --data-file=-
```

Recommended: set a billing budget with alerts for the project.

## 2. Build and deploy

```bash
PROJECT_ID=<project> PROVIDER=gemini    ./deploy/deploy.sh
PROJECT_ID=<project> PROVIDER=anthropic ./deploy/deploy.sh
PROJECT_ID=<project> PROVIDER=openai    ./deploy/deploy.sh
```

[deploy/deploy.sh](../deploy/deploy.sh) builds the [Dockerfile](../Dockerfile) with Cloud Build,
pushes it to Artifact Registry and deploys it with:

* `MALC_STORAGE_BACKEND=gcs`, `MALC_GCS_BUCKET`, `MALC_LLM_PROVIDER`, `MALC_VERTEX_PROJECT/LOCATION`,
* the matching secret mapped to `MALC_ANTHROPIC_API_KEY` or `MALC_OPENAI_API_KEY`,
* `--max-instances 1` (the in-process run lock is then authoritative; concurrent writers from other
  instances would additionally be stopped by the bucket's generation preconditions),
* `--timeout 3600` (a stage call may contain several LLM calls and repairs),
* `--no-allow-unauthenticated` (callers need an identity token).

Verify:

```bash
URL=$(gcloud run services describe mal-copilot-api --region europe-west1 --format 'value(status.url)')
curl -H "Authorization: Bearer $(gcloud auth print-identity-token)" "$URL/health"
```

## 3. Vertex AI locations

Preview models are often only served from the `global` endpoint; the default
`MALC_VERTEX_LOCATION=global` is therefore used for Vertex AI calls, while data (bucket, Cloud Run)
stays in `europe-west1` (ADR D-006). Record any deviation for the paper.

## 4. Optional components

* **Simulation as Cloud Run Job.** [Dockerfile.simjob](../Dockerfile.simjob) packages the stage-3
  engine without LLM dependencies. It reads inputs by blob reference and writes results to the
  bucket: `gcloud run jobs deploy mal-copilot-sim --image <simjob image> --args=--run-id,<id>,--language,<uri>#<sha>,...`.
  In the default configuration the API runs simulations in-process.
* **Reference MAL compiler.** Set `MALC_MALC_PATH` to a `malc` binary added to the image.
* **RAG index.** Build an index with `mal_copilot.stages.stage1_dsl.rag.build_index`, install the
  `rag` extra and mount/download it; set `MALC_RAG_INDEX_PATH`.
* **Frontend.** The browser frontend calls the API directly; set `MALC_CORS_ORIGINS='["https://<frontend>"]'`
  and decide on authentication (IAP or an API gateway) before exposing the service publicly.

## 5. Local container test

```bash
docker build -t mal-copilot .
docker run -p 8080:8080 -e MALC_STORAGE_BACKEND=local -e MALC_LLM_PROVIDER=fake mal-copilot
```
