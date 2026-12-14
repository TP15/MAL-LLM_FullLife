# MAL Copilot – web UI

Web UI of the MAL Copilot (spec: [`docs/plan/UI_spec.md`](../docs/plan/UI_spec.md)). A supervisor walks a run
through the three stages, decides at each gate, and inspects results and the Lifecycle Context Object (LCO).
React + Vite + TypeScript, Tailwind, shadcn/ui, sonner. The design system (ADR D-064): one accent colour for
actions and links, green/amber/red only for validator results and attack state, IBM Plex Sans/Mono (self-hosted),
dark by default with a light and a system theme (Settings → Appearance).

## Structure

```
src/
  lib/          API client (api.ts), backend types (types.ts), settings/keys, theme, qualified element
                names, language helpers (steps, inheritance, attack flow), attacker replay state, CDF,
                documentation links, experiment form, MAL highlighting
  hooks/        settings context (models, keys, supervisor), projects, run queries, long-running actions
  components/
    layout/     sidebar shell (project, sections, recent runs, model), page header, stepper, settings
    stage/      shared stage screen: Copilot · Artifact · Validation · Decisions · Gate
    gate/       gate review: independent checks, decision panel (approve / override / reopen, in place or as
                branch run), send gaps to gate 1, digest
    language/   stage 1: language graph (associations, inheritance, attack flow), attack steps of an asset type
    instance/   stage 2: assets with their attack steps, links, graph (Cytoscape), coverage and gaps
    simulation/ stage 3: config form, results (metrics, CDF chart, attack paths), attacker view, report
    lco/        context summary and the LCO viewer: overview, decisions, questions, glossary, artifacts,
                digests, gate log, tokens, next context
    runs/       runs list (tree with branches), new run dialog, projects
    eval/       evaluation module: cases, experiments, progress, results, judges, export
    common/     status chips, code/diff view (CodeMirror), safe Markdown, element/decision chips, …
  pages/        runs, workspace, full-screen LCO, evaluation, prompts, documentation, classic mode (/generate-mal)
e2e/            Playwright click-through of cases/demo (UI spec §13 acceptance) and further flows
```

Routes: `/` runs · `/runs/:id/{dsl|instance|simulation|report}` workspace · `/runs/:id/lco` LCO explorer ·
`/eval` evaluation · `/prompts` prompt catalogue · `/docs` documentation · `/classic` the original single-page flow.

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
