# Deployment on Google Cloud

The deployment is deliberately simple (ADR D-015, D-030): **one Cloud Run service** that serves the
API *and* the web UI, **one Cloud Storage bucket**, **Secret Manager** for third-party API keys and a
**service account** for Vertex AI. There is no database: each run is one versioned JSON document in
the bucket, next to its content-addressed artifacts. Browser access is protected by
**Identity-Aware Proxy (IAP)**: users sign in with their Google account.

```mermaid
flowchart LR
    U[Browser: web UI] -->|HTTPS, Google sign-in| IAP[Identity-Aware Proxy]
    IAP --> CR
    CLI[CLI / curl] -->|IAM identity token| CR[Cloud Run<br/>mal-copilot-api<br/>API + web UI]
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
# web UI + API behind IAP; Gemini on Vertex AI as server-side default; two people get access
PROJECT_ID=<project> USERS=user:ann@example.org,user:bob@example.org ./deploy/deploy.sh

PROJECT_ID=<project> PROVIDER=anthropic ./deploy/deploy.sh   # server default: Claude (key from Secret Manager)
PROJECT_ID=<project> PROVIDER=openai    ./deploy/deploy.sh   # server default: OpenAI
PROJECT_ID=<project> DEMO=true          ./deploy/deploy.sh   # offline demo LLM: try the UI without API costs
PROJECT_ID=<project> ACCESS=private     ./deploy/deploy.sh   # no browser access, identity tokens only
```

[deploy/deploy.sh](../deploy/deploy.sh) builds the [Dockerfile](../Dockerfile) with Cloud Build (stage 1
builds the web UI with Node, stage 2 the Python API that serves it), pushes it to Artifact Registry
and deploys it with:

* `MALC_STORAGE_BACKEND=gcs`, `MALC_GCS_BUCKET`, `MALC_LLM_PROVIDER`, `MALC_VERTEX_PROJECT/LOCATION`,
* the matching secret mapped to `MALC_ANTHROPIC_API_KEY` or `MALC_OPENAI_API_KEY`,
* `--max-instances 1` (the in-process run lock is then authoritative; concurrent writers from other
  instances would additionally be stopped by the bucket's generation preconditions),
* `--timeout 3600` (a stage call may contain several LLM calls and repairs),
* `--no-allow-unauthenticated --iap` (default `ACCESS=iap`): IAP signs users in with their Google
  account; the script grants the IAP service agent `roles/run.invoker` and every principal in `USERS`
  the role `roles/iap.httpsResourceAccessor` (more people: rerun with `USERS=...`, or Security → IAP
  in the console). By default IAP admits identities of the project's organization; for users outside
  it (e.g. private Gmail accounts) configure IAP with your own OAuth client, see the
  [IAP for Cloud Run documentation](https://cloud.google.com/run/docs/securing/identity-aware-proxy-cloud-run).
* `MALC_CORS_ORIGINS=[]`: UI and API share one origin, so no cross-origin requests are allowed.

Open the service URL in the browser. Verify the API from the command line (with `ACCESS=private`):

```bash
URL=$(gcloud run services describe mal-copilot-api --region europe-west1 --format 'value(status.url)')
curl -H "Authorization: Bearer $(gcloud auth print-identity-token)" "$URL/health"
```

### Which LLM is used, and whose key?

Each user chooses provider and models in the UI settings and may enter their own API key for
Gemini, OpenAI or Anthropic. The key is kept in the browser and sent with each request
(`X-LLM-*` headers); the server uses it for that request only and never stores or logs it (D-029).
Without a key, the server-side credentials of the deployment apply (Gemini via the service account
on Vertex AI, or the key in Secret Manager for `PROVIDER=anthropic|openai`). Restrict the selectable
models with `MALC_LLM_ALLOWED_MODELS='{"gemini":["gemini-3.1-pro-preview","gemini-3.1-flash-lite"]}'`
or disable client-side selection completely with `MALC_CLIENT_LLM_SELECTION=false`.

### Why Cloud Run, and its limits for this prototype

Cloud Run fits the prototype: it scales to zero (no cost while idle), serves UI and API from one
container, and needs no server administration. Three properties matter:

* **Synchronous requests.** A generation step runs inside one HTTP request (D-012). The request
  timeout is set to the Cloud Run maximum of 60 minutes; a stage normally takes one to a few
  minutes. The UI shows the elapsed time and can cancel waiting. WP6 replaces this by background jobs.
* **One instance.** `--max-instances 1` keeps the run lock authoritative. This suits a research team
  (a handful of concurrent users), not a public service.
* **No local disk.** Everything is in the bucket (`MALC_STORAGE_BACKEND=gcs`); the container file
  system is ephemeral.

Alternatives are only worth it if these limits bite: a VM (Compute Engine) for very long-running
jobs, or GKE for many users. Static hosting of the UI (Firebase Hosting, Cloud Storage + CDN) is
possible but needs CORS and a second deployment, with no benefit at this scale.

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
* **Separate frontend.** The original MAL-LLM frontend (`MAL-LLM Frontend/`) calls `POST /generate-mal`
  from another origin; set `MALC_CORS_ORIGINS='["https://<frontend>"]'` if you keep using it.

## 5. Local container test

```bash
docker build -t mal-copilot .
docker run -p 8080:8080 -e MALC_STORAGE_BACKEND=local \
  -e MALC_LLM_PROVIDER=fake -e MALC_FAKE_FIXTURES_DIR=/app/demo-fixtures mal-copilot
# open http://localhost:8080 - the demo case runs offline; real models need a key in the settings
```

The end-to-end UI test can run against the container: `cd frontend && E2E_BASE_URL=http://localhost:8080 npx playwright test`.
