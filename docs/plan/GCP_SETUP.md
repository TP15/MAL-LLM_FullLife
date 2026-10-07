# Google Cloud setup

> **Superseded for the current prototype.** Following the owner's request to keep Google Cloud simple, the
> deployment uses Cloud Run + Cloud Storage + Secret Manager only (no Cloud SQL, ADR D-015). The maintained
> instructions are in [`docs/deployment_gcp.md`](../deployment_gcp.md) and the scripts in `deploy/`. This file is
> kept as the original plan (relevant if a database is introduced later).

Resources for the pipeline (D-004, D-005, D-006). Commands are a starting point — review before running and
verify flags marked **VERIFY** with `--help` or the console. Claude Code may run these only with the owner's
explicit approval, one block at a time.

```bash
export PROJECT_ID=<your-project>
export REGION=europe-west1
export BUCKET=${PROJECT_ID}-mal-copilot-artifacts
gcloud config set project $PROJECT_ID
```

## 1. APIs
```bash
gcloud services enable run.googleapis.com sqladmin.googleapis.com secretmanager.googleapis.com \
  aiplatform.googleapis.com artifactregistry.googleapis.com storage.googleapis.com cloudbuild.googleapis.com
```

## 2. Service accounts (one per service, least privilege)
| Account | Used by | Roles |
|---|---|---|
| `mal-copilot-api` | Cloud Run API service | `roles/aiplatform.user`, `roles/cloudsql.client`, bucket `roles/storage.objectAdmin`, `roles/secretmanager.secretAccessor` on the DB secret only |
| `mal-copilot-simjob` | Cloud Run Job (WP5/WP6) | bucket `roles/storage.objectAdmin`, `roles/cloudsql.client` if it writes to the DB |

```bash
gcloud iam service-accounts create mal-copilot-api
gcloud iam service-accounts create mal-copilot-simjob
SA_API=mal-copilot-api@${PROJECT_ID}.iam.gserviceaccount.com
gcloud projects add-iam-policy-binding $PROJECT_ID --member=serviceAccount:$SA_API --role=roles/aiplatform.user
gcloud projects add-iam-policy-binding $PROJECT_ID --member=serviceAccount:$SA_API --role=roles/cloudsql.client
```
No service-account key files. Locally use `gcloud auth application-default login`.

## 3. Artifact storage (Cloud Storage)
```bash
gcloud storage buckets create gs://$BUCKET --location=$REGION --uniform-bucket-level-access
gcloud storage buckets update gs://$BUCKET --versioning
gcloud storage buckets add-iam-policy-binding gs://$BUCKET \
  --member=serviceAccount:$SA_API --role=roles/storage.objectAdmin
```

## 4. Database (Cloud SQL for PostgreSQL)
```bash
# VERIFY edition/tier: the smallest Enterprise-edition tier is enough for a research prototype.
gcloud sql instances create mal-copilot-db --database-version=POSTGRES_16 --region=$REGION \
  --edition=ENTERPRISE --tier=db-g1-small
gcloud sql databases create mal_copilot --instance=mal-copilot-db
gcloud sql users create mal_copilot --instance=mal-copilot-db --password="<generated>"
printf '%s' "<generated>" | gcloud secrets create mal-copilot-db-password --data-file=-
gcloud secrets add-iam-policy-binding mal-copilot-db-password \
  --member=serviceAccount:$SA_API --role=roles/secretmanager.secretAccessor
```
Same database later hosts the LangGraph checkpointer (WP6).

## 5. Container registry
```bash
gcloud artifacts repositories create mal-copilot --repository-format=docker --location=$REGION
```

## 6. Deploy (once WP3 M8 exists)
```bash
gcloud run deploy mal-copilot-api --image=$REGION-docker.pkg.dev/$PROJECT_ID/mal-copilot/api:<tag> \
  --region=$REGION --service-account=$SA_API \
  --add-cloudsql-instances=$PROJECT_ID:$REGION:mal-copilot-db \
  --set-secrets=MALC_DB_PASSWORD=mal-copilot-db-password:latest \
  --set-env-vars=MALC_GCS_BUCKET=$BUCKET,MALC_VERTEX_LOCATION=<location>
```
Authentication: the existing frontend calls the backend from the browser (CORS). Decide whether the API stays
public with app-level auth or sits behind IAP / an API gateway — record as an ADR before going beyond the demo.

## Things to verify
- **Vertex AI model availability:** preview models (the legacy code uses `gemini-3-pro-preview`) may only be
  served from the `global` endpoint or specific regions. Check and set `MALC_VERTEX_LOCATION`; record an
  exception to D-006 if needed.
- **Cost guard:** set a billing budget with alerts for the project.
- **RAG index:** decide whether the FAISS index stays baked into the image (as today) or is loaded from the
  bucket at start-up.
