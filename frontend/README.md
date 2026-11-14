# MAL Copilot – web UI

Web UI of the MAL Copilot (spec: [`docs/plan/UI_spec.md`](../docs/plan/UI_spec.md)). A supervisor walks a run
through the three stages, decides at each gate, and inspects results and the Lifecycle Context Object (LCO).
It keeps the look and feel of the original MAL-LLM frontend (`MAL-LLM Frontend/`, unchanged): React + Vite +
TypeScript, Tailwind, shadcn/ui, sonner, dark theme with the green accent.

## Structure

```
src/
  lib/          API client (api.ts), backend types (types.ts), settings/keys (settings.ts), qualified
                element names, artifact attribution from the token ledger, CDF, MAL highlighting
  hooks/        settings context (models, keys, supervisor), run queries, long-running actions
  components/
    layout/     header with run selector and model indicator, settings dialog, stage stepper
    stage/      shared stage screen: Copilot · Artifact · Validation · Decisions · Gate
    gate/       gate panel: crossing conditions, approve / override / reopen (in place or as branch run),
                send gaps to gate 1, digest
    instance/   stage 2: assets, links, graph (Cytoscape), gap report, coverage
    simulation/ stage 3: config form, results (metrics, CDF chart, attack paths), report
    lco/        LCO viewer: overview, decisions, questions, glossary, artifacts, digests, gate log,
                tokens, next context
    common/     status chips, code/diff view (CodeMirror), safe Markdown, element/decision chips, …
  pages/        runs list, workspace, full-screen LCO, classic mode (/generate-mal)
e2e/            Playwright click-through of cases/demo (UI spec §13 acceptance)
```

Routes: `/` runs · `/runs/:id/{dsl|instance|simulation|report}` workspace · `/runs/:id/lco` LCO explorer ·
`/classic` the original single-page flow.

## Development

```bash
# terminal 1 – API with the offline demo LLM (repository root)
MALC_LLM_PROVIDER=fake MALC_FAKE_FIXTURES_DIR=cases/demo/fixtures uv run uvicorn mal_copilot.api.app:app --port 8000
# terminal 2 – UI with hot reload on http://localhost:8080 (proxies /v1 to :8000)
cd frontend && npm install && npm run dev
```

Checks: `npm run typecheck`, `npm test` (unit tests of the pure helpers), `npm run build`.

End-to-end test against the built UI served by the API (same container layout as on Cloud Run):

```bash
cd frontend && npm run build && cd ..
MALC_LLM_PROVIDER=fake MALC_FAKE_FIXTURES_DIR=cases/demo/fixtures MALC_STORAGE_BACKEND=memory \
  MALC_FRONTEND_DIST=frontend/dist uv run uvicorn mal_copilot.api.app:app --port 8000 &
cd frontend && npx playwright test        # PW_CHROMIUM=/path/to/chrome to use a preinstalled browser
```

## Models and API keys

The settings dialog lists the providers and models the server allows (`GET /v1/llm/models`, configured with
`MALC_LLM_ALLOWED_MODELS`). Keys are kept only in the browser (localStorage with "Remember keys", otherwise
sessionStorage) and sent with each LLM-calling request in `X-LLM-*` headers; the server uses them for that request
only and never stores or logs them (ADR D-029). The original frontend's Gemini key (`mal-llm-api-key`) is migrated.
Model output is rendered as Markdown without raw HTML.
