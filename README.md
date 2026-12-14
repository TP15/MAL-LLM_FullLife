# MAL Copilot – LLM copilots across the Meta Attack Language lifecycle

**MAL Copilot** is a research prototype that extends *MAL-LLM* (Pathe & Hacks, ER 2025) from a
single task – turning unstructured security text into a compilable Meta Attack Language (MAL)
language – to the **full threat-modelling lifecycle of the MAL framework**:

| Stage | Input | Copilot output | Independent validator |
|---|---|---|---|
| 1 `dsl` | CTI reports, domain documentation | domain-specific MAL language (`.mal`) | MAL compilers (mal-toolbox + reference `malc` 0.2.0) |
| 2 `instance` | description of a concrete system | instance model conforming to the language + gap report | conformance checker |
| 3 `simulation` | analyst question | simulation configuration → Monte Carlo results → analyst report | configuration validator, report validator |

The copilots can run on **Google Gemini, Anthropic Claude or OpenAI GPT** models and the system is
deployable on **Google Cloud Run**. An offline mode with recorded model answers makes every case
study reproducible without API access.

---

## 1. Research context and contribution

MAL (Johnson et al., 2018) separates *language engineering* (defining assets, attack steps,
defenses and associations of a domain) from *system modelling* (instantiating the language for a
concrete system) and *analysis* (generating attack graphs and simulating attackers). MAL-LLM
showed that LLMs can automate the first step. Applying LLMs to all three steps raises two problems
that this prototype addresses:

1. **Context loss between stages.** Each stage is performed in a separate LLM session. Without a
   shared memory, later copilots do not know *why* earlier artifacts look the way they do, and
   they cannot honour or revise earlier design decisions.
2. **Error propagation.** An unvalidated artifact of one stage silently corrupts all later stages;
   an LLM's own claim of correctness is not evidence.

The core contributions are therefore:

* the **Lifecycle Context Object (LCO)** – a structured, append-only memory of a lifecycle run that
  stores validated artifacts (by content hash), design decisions with rationale, assumptions and
  affected model elements, open questions, glossaries, stage digests, gate events and a token
  ledger ([docs/protocol.md](docs/protocol.md));
* the **Validated Handoff Protocol** – a state machine that lets an artifact cross a stage boundary
  (*gate*) only if a deterministic validator accepted it **and** a human approved it, and that
  supplies downstream copilots with context exclusively through a deterministic, tiered context
  assembler.

Design principles (enforced in code and tests):

* autonomous *within* a stage, human-gated *between* stages;
* never trust the LLM's self-assessment – only deterministic validators decide;
* downstream copilots may only reference elements that exist upstream – otherwise they report a gap;
* `affected_elements` of decisions are computed in code, never taken from the LLM;
* overridden (invalidated) decisions never reappear in any context;
* every number in a report comes from deterministic code, never from LLM prose.

## 2. Architecture overview

```mermaid
flowchart LR
    subgraph S1["Stage 1 - DSL copilot"]
        A1[CTI / domain text] --> G1[LLM: MAL JSON] --> T1[transpile .mal] --> V1{{MAL compiler}}
        V1 -- errors --> R1[repair loop] --> T1
    end
    subgraph S2["Stage 2 - instance copilot"]
        A2[system description] --> I2[inventory] --> G2[LLM: instance proposal<br/>schema derived from language] --> V2{{conformance checker}}
        V2 -- errors --> R2[repair loop] --> V2
    end
    subgraph S3["Stage 3 - simulation copilot"]
        A3[analysis intent] --> G3[LLM: simulation config] --> V3{{config validator}}
        V3 -- pass --> GATE3((gate)) --> SIM[Monte Carlo engine] --> M3[metrics] --> REP[LLM report<br/>placeholders + citations] --> RV{{report validator}}
    end
    V1 -- pass --> GATE1((gate 1)) --> S2
    V2 -- pass --> GATE2((gate 2)) --> S3
    LCO[(Lifecycle Context Object<br/>artifacts · decisions · questions<br/>glossary · digests · gate events · ledger)]
    S1 <-.-> LCO
    S2 <-.-> LCO
    S3 <-.-> LCO
```

Each gate is a **human** approval recorded in the LCO; approving a stage triggers a digest of that
stage for its successors. A detailed description of all components, the data flow and the design
rationale is given in [docs/architecture.md](docs/architecture.md).

## 3. Repository layout

```
src/mal_copilot/
  config.py              settings (environment variables MALC_*)
  lco/                   LCO schemas, IDs, caps, handoff protocol, context assembler, digest, export
  storage/               run documents and content-addressed blobs (memory / local disk / Cloud Storage)
  llm/                   provider-neutral LLM interface; Gemini, Claude, OpenAI, offline fake,
                         fixture recorder, token ledger
  validators/            deterministic validators: MAL compiler, conformance, simulation config,
                         mal-toolbox model files
  analysis/              qualitative attack-graph analyses with mal-toolbox (reachability, defenses,
                         what-if association cuts, paths)
  stages/common/         repair loop, rationale capture, glossary, compiled-language view
  stages/stage1_dsl/     MAL JSON schema, transpiler, prompts, RAG, ingest, service
  stages/stage2_instance/ dynamic schema, inventory, conversion to mal-toolbox, service
  stages/stage3_sim/     config schema, Monte Carlo engine, metrics, linking, report, job, service
  api/app.py             FastAPI application (Cloud Run)
  cli.py                 command-line interface (`mal-copilot`)
  pipeline.py            wiring of all services; end-to-end case-study driver
frontend/                web UI (React, Vite, TypeScript): stages, gates, LCO viewer, results; served by the API
cases/demo/              demo case study: inputs, recorded LLM answers (fixtures), expected outputs
eval/                    evaluation module (WP7): cases, experiment templates, baselines, judge prompts,
                         probes, user-study material (study/E5)
MAL-LLM Backend/         original MAL-LLM backend (ER 2025): main.py, reference compiler malc 0.2.0, CAPEC index
MAL-LLM Frontend/        original React frontend (calls POST /generate-mal)
tests/unit/              offline test suite (no network)
tests/integration/       tests against real providers / Cloud Storage (skipped without credentials)
deploy/                  Google Cloud setup and deployment scripts
docs/                    architecture, protocol specification, providers, deployment, evaluation, notes
docs/plan/               work-package specifications and the decision log (ADR)
```

## 4. Quick start

Requirements: Python ≥ 3.11 and [uv](https://docs.astral.sh/uv/).

```bash
uv sync --all-extras                       # install
uv run pytest -m "not integration"         # offline test suite
uv run mal-copilot e2e --case cases/demo --llm fake --out out
```

The last command runs the complete demo case study offline – phishing e-mail → stolen credentials
→ lateral movement via cached administrator credentials → exfiltration of a customer database –
and writes the language, instance model, gap report, simulation configuration, metrics, the
analyst report (`report.md`, `report.html`), the token ledger and a complete LCO export to
`out/<run_id>/`. The expected outputs are versioned in `cases/demo/expected/`.

### Using a real model

Copy `.env.example` to `.env` and choose a provider:

```bash
# Gemini via Vertex AI (Application Default Credentials)
gcloud auth application-default login
MALC_LLM_PROVIDER=gemini MALC_VERTEX_PROJECT=<project> uv run mal-copilot e2e --llm gemini

# Claude
MALC_ANTHROPIC_API_KEY=... uv run mal-copilot e2e --llm anthropic

# OpenAI
MALC_OPENAI_API_KEY=... uv run mal-copilot e2e --llm openai
```

With real models the gates of the case-study driver are approved automatically; in interactive
use every gate is approved by a person (CLI `mal-copilot gate approve <run> --stage dsl` or the
HTTP API).

### Step by step (CLI)

```bash
uv run mal-copilot dsl generate cases/demo/cti.md            # prints the result incl. run_id
uv run mal-copilot runs show <run_id>                        # status, artifacts, decisions
uv run mal-copilot gate approve <run_id> --stage dsl         # human gate 1
uv run mal-copilot instance generate <run_id> cases/demo/system.md
uv run mal-copilot instance show <run_id>                    # tables, mermaid graph, gap report
uv run mal-copilot gate approve <run_id> --stage instance    # human gate 2
uv run mal-copilot sim configure <run_id> cases/demo/analysis.md
uv run mal-copilot gate approve <run_id> --stage simulation  # human gate 3 (before execution)
uv run mal-copilot sim run <run_id>
uv run mal-copilot sim report <run_id>
uv run mal-copilot gate override <run_id> --stage dsl --decisions D-002 --reason "..."
uv run mal-copilot gate send-back <run_id> [--branch]          # gaps of stage 2 -> gate 1 (D-040)
uv run mal-copilot gate reopen <run_id> --stage instance --reason "..." --branch  # branch run (D-041)
uv run mal-copilot context <run_id> --stage instance         # inspect what a copilot sees
uv run mal-copilot ledger <run_id> --csv ledger.csv          # tokens, latency per call
```

### mal-toolbox: validating instance models and analysing attack graphs

Independent of the copilots, any instance model in mal-toolbox format can be validated against a
MAL language and analysed qualitatively (reachability under MAL semantics, defenses that cut off
the attacker, what-if association cuts, graph paths). No LLM is involved; see
[docs/notes/analysis.md](docs/notes/analysis.md).

```bash
E=cases/demo/expected
uv run mal-copilot toolbox validate $E/language.mal $E/instance_model.json
uv run mal-copilot toolbox analyze  $E/language.mal $E/instance_model.json --config $E/sim_config.json \
    --cut db-server.networks=office-lan --defense db-server:patched=on
uv run mal-copilot toolbox paths    $E/language.mal $E/instance_model.json office-lan:access customer-db:exfiltrate
uv run mal-copilot toolbox run <run_id>                       # current instance model of a run
```

### Web UI

The web UI ([frontend/](frontend/README.md), spec [docs/plan/UI_spec.md](docs/plan/UI_spec.md)) lets a
supervisor walk a run through all three stages, decide at each gate (approve, override, reopen) and
send the gaps of the instance model back to gate 1, inspect the results and the Lifecycle Context Object (decisions, questions, glossary, artifacts with
versions and diffs, digests, gate log, token ledger, next-context preview). Stage 1 shows the language as a
graph with the attack steps of every asset type, stage 2 shows coverage and gaps in one table and the attack
steps of every asset, and the results replay one simulation iteration on the instance graph to show where the
attackers are (ADR D-064). The sidebar also leads to the evaluation module, the catalogue of all prompts and
the project documentation (every README and `docs/`, ADR D-065). Provider, models and API keys
(Gemini, OpenAI, Anthropic) are chosen in the settings; keys stay in the browser (ADR D-029).

### Going back to an earlier gate

If stage 2 finds components the language cannot represent (gaps), use **Send gaps to gate 1…** (gap
report or gate 2) instead of adding the assets by hand. The gaps - with each component's description
and verbatim quote, optionally the validator errors and a note - go to stage 1 as a change request;
the stage-1 copilot extends the language, you approve gate 1 again and regenerate stage 2 (ADR D-040).
The copilot may propose answers to open questions the change settles; you take them over or not.

Going back (send back, reopen, override) **retires the work of the later stages**: they become stale,
their active decisions and open questions become *superseded* (kept in the audit trail, never shown to
a copilot or at a gate again) and their glossary is cleared. Artifacts, digests, the gate log, your
answers and everything of the reopened and earlier stages stay. Stage 2 keeps one question per open
gap and retires the question of a gap that a new version closes (ADR D-039).

Both dialogs offer **in this run** or **as a new branch run**. A branch copies the stages up to the
reopened one and starts the later ones fresh; the original run stays exactly as it was, so you can
compare or reuse it. Branches show their origin in the runs list; tokens are counted only in the run
that spent them (ADR D-041).

A run you no longer need can be deleted from the runs list (trash icon, with confirmation) or with
`mal-copilot runs delete <run>`. Its branches stay complete; runs of an evaluation experiment cannot be
deleted on their own (ADR D-063). Export a run first if you may want it back.

```bash
cd frontend && npm install && npm run build && cd ..
MALC_LLM_PROVIDER=fake MALC_FAKE_FIXTURES_DIR=cases/demo/fixtures MALC_FRONTEND_DIST=frontend/dist \
  uv run uvicorn mal_copilot.api.app:app --port 8000      # open http://localhost:8000
```

On Google Cloud the same container serves UI and API, protected by an access code; it can also be
deployed from the Cloud Run console by connecting this GitHub repository
(see [docs/deployment_gcp.md](docs/deployment_gcp.md) §0).

### HTTP API

`uv run uvicorn mal_copilot.api.app:app --reload` starts the API locally (OpenAPI UI at `/docs`).
The original MAL-LLM endpoint `POST /generate-mal` is kept with its response contract
`{status, mal_code, compiler_status, parsed_json}` for the existing frontend. All endpoints are
listed in the module docstring of [`api/app.py`](src/mal_copilot/api/app.py).

## 5. Configuration

All settings are environment variables with the prefix `MALC_` (see
[`config.py`](src/mal_copilot/config.py) and [`.env.example`](.env.example)). The most important ones:

| Variable | Default | Meaning |
|---|---|---|
| `MALC_LLM_PROVIDER` | `gemini` | `gemini`, `anthropic`, `openai` or `fake` |
| `MALC_MODEL_MAIN` / `MALC_MODEL_CHEAP` | per provider | generation model / auxiliary model (rationale, digest, inventory) |
| `MALC_STORAGE_BACKEND` | `local` | `memory`, `local` (`.data/`) or `gcs` |
| `MALC_GCS_BUCKET` | – | bucket for run documents and artifacts |
| `MALC_MAX_RETRIES` | `3` | validator-driven repair attempts per artifact |
| `MALC_RETRY_STRATEGY` | `patch` | `patch` (JSON-Patch repairs) or `full` (regeneration) – ablation switch |
| `MALC_MALC_PATH` | – (image: `/app/malc`) | reference MAL compiler binary (malc 0.2.0 of the original backend) |
| `MALC_RAG_INDEX_PATH` | – (image: `/app/faiss_index`) | FAISS index of a knowledge base; the original CAPEC index is supported as-is |
| `MALC_RECORD_FIXTURES_DIR` | – | record real model answers for offline replay |
| `MALC_CAP_*` | see config | configurable length caps of LCO text fields |
| `MALC_FRONTEND_DIST` | – (image: `/app/ui`) | built web UI served at `/` |
| `MALC_ACCESS_TOKEN` | – | access code of a public deployment (from Secret Manager) |
| `MALC_CLIENT_LLM_SELECTION` / `MALC_LLM_ALLOWED_MODELS` | `true` / defaults | per-request model and key selection from the UI, allow-list |
| `MALC_ANALYSIS_MAX_CUT_SIZE` | `2` | largest defense combination searched by the toolbox analysis |
| `MALC_ANALYSIS_MAX_PATH_HOPS` / `MALC_ANALYSIS_MAX_PATHS` | `8` / `20` | bounds of the path search |

## 6. Deployment on Google Cloud

The deployment is intentionally minimal: one Cloud Run service, one Cloud Storage bucket (run
documents and artifacts), Secret Manager for the Claude/OpenAI API keys, and a service account for
Vertex AI (Gemini). No database is required. See [docs/deployment_gcp.md](docs/deployment_gcp.md):

```bash
PROJECT_ID=<project> ./deploy/setup_gcp.sh      # once (bucket, secrets incl. the access code)
PROJECT_ID=<project> ./deploy/deploy.sh         # build + deploy UI and API, protected by the access code
```

## 7. Reproducibility and evaluation

* **Offline replay:** every LLM answer can be recorded (`MALC_RECORD_FIXTURES_DIR`) and replayed
  with the fake provider; the demo case study is replayed in CI and compared byte-wise with
  `cases/demo/expected/`.
* **Complete provenance:** a run is exported as one JSON file (LCO + all artifact contents,
  `mal-copilot runs export`) and can be re-imported and re-analysed anywhere.
* **Seeded simulation:** identical seeds give identical results; variants share random numbers
  (common random numbers) so that differences are caused by the defense variant only.
* **Instrumentation:** the token ledger records provider, model, purpose, attempt, token counts and
  latency of every LLM call.
* **Evaluation module:** experiments Q1–Q10 (historical MAL-LLM vs. the copilots, providers,
  ablations) run from the UI or with `mal-copilot eval run`; [docs/evaluation.md](docs/evaluation.md)
  describes the scorers, the LLM judges and the paper tables.

## 8. Documentation

| Document | Content |
|---|---|
| [docs/architecture.md](docs/architecture.md) | components, data flow, stage workflows, design rationale |
| [docs/protocol.md](docs/protocol.md) | specification of the LCO and the Validated Handoff Protocol (state machine, invariants, context tiers) |
| [docs/llm_providers.md](docs/llm_providers.md) | provider abstraction, structured output, authentication, model choice |
| [docs/deployment_gcp.md](docs/deployment_gcp.md) | Google Cloud deployment |
| [docs/evaluation.md](docs/evaluation.md) | how to run the experiments for the paper |
| [docs/evaluation_protocol.md](docs/evaluation_protocol.md) | evaluation protocol fixed before the final runs: claims, main model, counting rules (D-069) |
| [docs/notes/legacy_comparison.md](docs/notes/legacy_comparison.md) | comparison with the original MAL-LLM implementation, MAL correctness checks |
| [docs/notes/](docs/notes/) | technical notes (mal-toolbox format and API, MAL validator, attack-graph analysis, simulation engine, schema honesty) |
| [docs/plan/DECISIONS.md](docs/plan/DECISIONS.md) | architecture decision records (ADR) |
| [docs/plan/](docs/plan/) | work-package specifications WP2–WP8 and the UI spec, with implementation status |

## 9. Limitations

* Stage 1 re-implements the original MAL-LLM representation (now in `MAL-LLM Backend/`) and fixes
  three problems found in it (inverted role-name description, AND/OR mapping, TTC parameter order;
  [docs/notes/legacy_comparison.md](docs/notes/legacy_comparison.md)). The comparison with the original
  ER 2025 outputs is experiment Q1 of the evaluation module (cases `R`, `T1`–`T5`).
* The default model IDs are configuration and must be checked against the providers' current
  catalogues before an experiment.
* The simulation engine implements the standard MAL earliest-compromise semantics (OR = min,
  AND = max); which steps an enabled defense or an `E`/`!E` condition blocks comes from mal-simulator
  (ADR D-059). Model effects are not simulated ([docs/notes/simulation_engine.md](docs/notes/simulation_engine.md)).
* The prototype keeps the API synchronous; long LLM calls block an HTTP request (Cloud Run timeout
  is set to 60 minutes).

## 10. References

* P. Johnson, R. Lagerström, M. Ekstedt: *A Meta Language for Threat Modeling and Attack
  Simulations.* ARES 2018.
* T. R. Pathe, S. Hacks: *Towards Threat Modeling with Large Language Models – Automating
  Domain-Specific Language Creation in Meta Attack Language (MAL).* ER 2025.
* P. Johannesson, E. Perjons: *An Introduction to Design Science.* Springer.
* J. Venable, J. Pries-Heje, R. Baskerville: *FEDS: a Framework for Evaluation in Design Science
  Research.* European Journal of Information Systems, 2016.
* P. Bryan, M. Nottingham: *JavaScript Object Notation (JSON) Patch.* RFC 6902, 2013.
* mal-toolbox: https://github.com/mal-lang/mal-toolbox

## License

No license file has been added yet; please choose one before publishing the repository.
