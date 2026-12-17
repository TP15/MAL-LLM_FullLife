# Deployment on Google Cloud

The deployment is deliberately simple (ADR D-015, D-030): **one Cloud Run service** that serves the
API *and* the web UI, **one Cloud Storage bucket**, **Secret Manager** for third-party API keys and a
**service account** for Vertex AI. There is no database: each run is one versioned JSON document in
the bucket, next to its content-addressed artifacts. Access is protected by an **access code**
(stored in Secret Manager, ADR D-033) - this works with a private Google account. Projects inside a
Google Cloud organization can use **Identity-Aware Proxy (IAP)** instead (D-032).

```mermaid
flowchart LR
    U[Browser: web UI] -->|HTTPS + access code<br/>or IAP sign-in| CR
    CLI[CLI / curl] -->|IAM identity token| CR[Cloud Run<br/>mal-copilot-api<br/>API + web UI]
    CR -->|service account| VA[Vertex AI<br/>Gemini · Claude on Vertex]
    CR -->|API key from Secret Manager| EXT[Anthropic API / OpenAI API]
    CR --> GCS[(Cloud Storage bucket<br/>runs/&lt;id&gt;/lco.json<br/>runs/&lt;id&gt;/&lt;stage&gt;/&lt;sha256&gt;.*)]
    SM[Secret Manager] -.-> CR
```

## 0. Quickest path: Cloud Run console, deploy from GitHub

No command line is needed. Cloud Build builds the [Dockerfile](../Dockerfile) on every push to the
chosen branch and redeploys the service.

**Once, before the first deployment**

1. **Bucket.** Cloud Storage → *Create bucket*: a name such as `<project>-mal-copilot`, location
   type *Region*, `europe-west1`, uniform access control. Everything the tool stores lives here.
2. **Access code.** Secret Manager → *Create secret*: name `mal-copilot-access-token`, value a long
   random string (e.g. from `openssl rand -base64 24` in Cloud Shell). Keep it in your password
   manager - it is what you type into the sign-in screen.

**Create the service** (Cloud Run → *Connect repository*)

3. *Continuously deploy from a repository* → *Set up with Cloud Build*: provider GitHub, authorise
   and install the Cloud Build GitHub app for `TP15/MAL-LLM_FullLife`, select the repository.
   Branch `^main$`, build type **Dockerfile**, source location `/Dockerfile`.
4. Service name `mal-copilot`, region `europe-west1`.
5. Authentication: **allow public access** (unauthenticated invocations). The access code protects
   the API; only the static UI files and `/health` are reachable without it.
6. Billing **instance-based** (CPU always allocated), minimum instances `0`, **maximum instances `1`**.
   Evaluation experiments run in a worker thread after the start request has returned; with
   request-based billing Cloud Run throttles the CPU between requests and an experiment never
   finishes (D-048).
7. Container (*Edit container*):
   * port `8080`, **memory 2 GiB, CPU 2**, **request timeout 3600** seconds;
   * *Variables*: `MALC_GCS_BUCKET` = your bucket name. `MALC_GEMINI_USE_VERTEX` is `false` in the
     image (D-036): every user brings an own key in the UI. Set it to `true` only if calls without
     a key should go to Vertex AI (API enabled, billed to the project);
   * *Secrets*: reference `mal-copilot-access-token` (version *latest*) as environment variable
     **`MALC_ACCESS_TOKEN`**; accept the offer to grant the service account access to the secret.
8. *Create*. The first build takes about 5–10 minutes.
9. **Bucket permission.** The service runs as the Compute Engine default service account
   (`<project-number>-compute@developer.gserviceaccount.com`, shown on the service's *Security*
   tab). In Cloud Storage → bucket → *Permissions* → *Grant access*, give it **Storage Object Admin**.

**Use it**

10. Open the service URL, enter the access code, open the settings (gear icon), enter your Gemini,
    OpenAI or Anthropic key, choose the models, and start a *New run*. Keys stay in your browser
    (ADR D-029).
11. Every push to `main` builds and deploys a new revision automatically.

The previous MAL-LLM services (e.g. `mal-llm-backend`) are not affected; they can keep running or
be deleted once the new service is in use.

**Troubleshooting** (Cloud Run → service → *Logs*)

| Log message | Cause and fix |
|---|---|
| `MALC_GCS_BUCKET must be set for storage_backend=gcs` | The variable is missing or misspelt. *Edit & deploy new revision* → *Variables & Secrets* → `MALC_GCS_BUCKET` = bucket name (with or without `gs://`). |
| `403 ... storage.objects.list` / `storage.objects.create` (code `GOOGLE_CLOUD_ERROR`) | Wrong bucket name in `MALC_GCS_BUCKET` (it must be *your* bucket, bucket names are global), or the service account lacks *Storage Object Admin* on it (step 9). |
| `LLM_NOT_CONFIGURED` in the UI | No key for the active provider: enter it in the settings (gear icon). |
| `VERTEX_AI_DISABLED`, or `403 PERMISSION_DENIED ... aiplatform.googleapis.com ... SERVICE_DISABLED` | A Gemini call without a user key went to Vertex AI, which is not enabled in the project. Set `MALC_GEMINI_USE_VERTEX` = `false` (the image default since D-036) and enter the Gemini key in the settings; or enable the Vertex AI API and give the service account *Vertex AI User* if the server should pay for the calls. |
| Settings dialog: "The server could not provide the model list" | The message below it names the server error; see the rows above. |

## 1. One-time setup (command line)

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
# web UI + API protected by the access code from Secret Manager (created by setup_gcp.sh)
PROJECT_ID=<project> ./deploy/deploy.sh
gcloud secrets versions access latest --secret=mal-copilot-access-token   # the code to sign in

# projects in a Google Cloud organization: Google sign-in through IAP instead
PROJECT_ID=<project> ACCESS=iap USERS=user:ann@example.org,user:bob@example.org ./deploy/deploy.sh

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
* `--no-cpu-throttling` (instance-based billing): evaluation experiments run in a background worker
  thread, which request-based CPU would starve between requests (D-048). An experiment whose worker
  disappears (new revision, instance shutdown) is shown as *interrupted* and resumes with Start,
  because finished units are kept,
* `--min-instances 0` by default (`MIN_INSTANCES`). Cloud Run may stop an instance after up to 15
  minutes without requests even with instance-based billing, which interrupts a running experiment
  when nobody has its page open. For evaluation campaigns deploy with `MIN_INSTANCES=1` (the instance
  then runs and is billed around the clock) or set it in the console, and back to 0 afterwards (D-080),
* `--memory 2Gi` by default (`MEMORY`); if the logs show *Memory limit exceeded*, use `MEMORY=4Gi`,
* `ACCESS=token` (default): `--allow-unauthenticated` plus the secret `mal-copilot-access-token`
  as `MALC_ACCESS_TOKEN`. The UI asks for the code once and keeps an HttpOnly session cookie for 30
  days; scripts send `X-Access-Token: <code>` (D-033).
* `ACCESS=iap`: `--no-allow-unauthenticated --iap`; IAP signs users in with their Google
  account; the script grants the IAP service agent `roles/run.invoker` and every principal in `USERS`
  the role `roles/iap.httpsResourceAccessor` (more people: rerun with `USERS=...`, or Security → IAP
  in the console). By default IAP admits identities of the project's organization; for users outside
  it (e.g. private Gmail accounts) configure IAP with your own OAuth client, see the
  [IAP for Cloud Run documentation](https://cloud.google.com/run/docs/securing/identity-aware-proxy-cloud-run).
* `MALC_CORS_ORIGINS=[]`: UI and API share one origin, so no cross-origin requests are allowed.

Open the service URL in the browser. Verify the API from the command line:

```bash
URL=$(gcloud run services describe mal-copilot-api --region europe-west1 --format 'value(status.url)')
CODE=$(gcloud secrets versions access latest --secret=mal-copilot-access-token)
curl -H "X-Access-Token: $CODE" "$URL/v1/runs"                                  # ACCESS=token
curl -H "Authorization: Bearer $(gcloud auth print-identity-token)" "$URL/health" # ACCESS=private
```

### Which LLM is used, and whose key?

Each user chooses provider and models in the UI settings and may enter their own API key for
Gemini, OpenAI or Anthropic. The key is kept in the browser and sent with each request
(`X-LLM-*` headers); the server uses it for that request only and never stores or logs it (D-029).
Without a key, the server-side credentials of the deployment apply (Gemini via the service account
on Vertex AI, or the key in Secret Manager for `PROVIDER=anthropic|openai`). Restrict the selectable
models with `MALC_LLM_ALLOWED_MODELS='{"gemini":["gemini-3.1-pro-preview","gemini-3.1-flash-lite"]}'`
or disable client-side selection completely with `MALC_CLIENT_LLM_SELECTION=false`.

**Settings in the running tool (D-074).** Apart from storage, secrets, server paths and the security
switches above, every setting (default provider and models, Vertex project/location, repair attempts,
limits, simulation and analysis bounds, evaluation settings such as the ExPerT alignment, judge models,
concurrency and prices, length caps) is changed on the page *Server settings* of the UI. The values are
stored in the bucket (`settings/runtime.json`), apply from the next request without a new revision and
win over the environment variables, which remain the start values. Other instances see a change within
10 seconds.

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
* **Base languages from GitHub (D-042).** Importing a base language fetches from `api.github.com` and
  `raw.githubusercontent.com` (Cloud Run has outbound internet access by default; behind a VPC
  connector with egress `all-traffic` a NAT is needed). Without a token the GitHub API allows 60
  requests per hour per IP; the import then still works for the usual layout but records the branch
  instead of the commit. For private repositories or a higher limit, put a token in Secret Manager
  and expose it as `MALC_GITHUB_TOKEN`.
* **RAG index.** The image contains the CAPEC index of the original MAL-LLM and the `rag` extra by default
  (D-072; `WITH_RAG=false` builds without). Own index: `mal_copilot.stages.stage1_dsl.rag.build_index`, then set
  `MALC_RAG_INDEX_PATH`.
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
