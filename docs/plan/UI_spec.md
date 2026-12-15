# UI specification — MAL Copilot workspace (extends the MAL-LLM frontend)

> Scope: a simple research-prototype UI that lets one supervisor walk a run through all three stages, decide at
> each gate, and analyse the results and the Lifecycle Context Object (LCO).
> Builds on the existing MAL-LLM frontend (`ai-document-hub` on Cloud Run). Backend contracts come from WP2–WP5;
> this document lists the endpoints the UI needs (§9). Decisions: D-001, D-002, D-015, D-016.

---

## 1. Goals and non-goals

**Goals (MVP)**
1. Go through the whole process: stage 1 (language) → gate 1 → stage 2 (instance model) → gate 2 →
   stage 3 (simulation config) → gate 3 → simulation → report.
2. Keep what exists: file upload, prompt box, local API-key entry, the look and feel.
3. New: switch between three LLM models/providers and enter a key for each.
4. Make the LCO visible: artifacts and versions, validation results, design decisions, open questions, glossary,
   digests, gate log, token ledger, and a preview of the context the next copilot will receive.
5. Analyse results: compile/conformance diagnostics, instance model as table and graph, gap report, simulation
   metrics, attack paths, and a report whose findings link to decisions.

**Non-goals (MVP)**
User accounts and multi-user collaboration · real-time co-editing · graphical model editing (mal-gui / ADOxx
stay the editing tools) · mobile-first layout (must not break on mobile, but desktop is the target) ·
async job infrastructure (WP6; the MVP calls synchronous endpoints and shows progress).

---

## 2. Baseline: what the current frontend is (measured from the live site)

| Aspect | Current value | Keep / change |
|---|---|---|
| Stack | React + Vite + TypeScript, Tailwind, shadcn/ui, sonner toasts (Lovable project) | keep |
| Theme | dark only; `--background: 0 0% 7%`, `--card: 0 0% 10%`, `--border: 0 0% 18%`, `--muted-foreground: 0 0% 55%` | keep |
| Accent | `--primary: 142 70% 45%` (green, button `#22C35D`), `--accent: 142 50% 35%` | keep; add status colours (§3) |
| Type | Inter | keep; add a monospace (e.g. JetBrains Mono) for code |
| Shape | radius `0.75rem` (cards 12px, buttons 10px), cards `rgba(26,26,26,.8)` | keep |
| Layout | single column, `max-width: 768px`: header logo "MAL-LLM" → collapsible "Gemini API Key" card → upload dropzone + prompt + Send → response area | widen to a workspace (§4) |
| API key | password field with show/hide, note "stored locally in your browser", link to Google AI Studio; stored in `localStorage["mal-llm-api-key"]` | extend to three providers (§5) |
| Upload | dropzone "PDF, DOC, TXT, MD, CSV, JSON" | keep; reuse in stages 1–3; images (PNG, JPG, WEBP, GIF) are described as reviewable text (D-037) |
| Backend | `POST https://mal-llm-backend-…run.app/generate-mal` | keep working as "classic mode" until stage 1 v1 API is live |
| Empty state | prompt placeholder "Configure API settings first..." while no key is set | keep the pattern for every action |

---

## 3. Visual additions

- **Status colours** (as HSL tokens, used for chips, stepper, diagnostics):
  `--ok` green (reuse primary) · `--warn` amber · `--error` red · `--info` blue · `--stale` violet ·
  `--locked` muted grey. Never rely on colour alone: every chip also has an icon and a word.
- **Status chips:** `Not started` · `In progress` · `Ready for gate` · `Approved` · `Stale`;
  decisions: `Active` · `Invalidated`; validation: `Passed` · `Failed (n errors)` · `Warnings (n)`.
- **Code views:** read-only code viewer with line numbers and syntax highlighting for `.mal`, JSON and YAML
  (CodeMirror 6 or Monaco); copy and download buttons.
- **Graph view:** Cytoscape.js for the instance model and attack paths.
- **Charts:** Recharts (already common in Lovable projects) for TTC distributions and ledger totals.

---

## 4. Information architecture and layout

```
┌────────────────────────────────────────────────────────────────────────────────────────────┐
│ [logo] MAL-LLM   Run: demo-webshop ▾  (+ New run)          Model: Gemini · gemini-… ▾  [⚙] │  header
├────────────────────────────────────────────────────────────────────────────────────────────┤
│ ① Language ✓ ──◆ Gate 1 ✓ ── ② Instance model ● ──◆ Gate 2 ── ③ Simulation ○ ──◆ Gate 3 ── Report │  stepper
├───────────────────────────────────────────────────────────────┬────────────────────────────┤
│  STAGE AREA                                                   │  CONTEXT PANEL (LCO)       │
│  tabs: Copilot | Artifact | Validation | Decisions | Gate     │  toggle [▤ LCO]            │
│                                                               │  tabs: Overview · Decisions│
│  (stage-specific content, §6)                                 │  · Questions · Glossary ·  │
│                                                               │  Artifacts · Gate log ·    │
│                                                               │  Tokens · Next context     │
└───────────────────────────────────────────────────────────────┴────────────────────────────┘
```
- Desktop: stage area ≈ 65 %, context panel ≈ 35 %, panel collapsible. Max width 1440 px.
- < 1024 px: context panel becomes a slide-over sheet; stepper becomes a compact dropdown.
- Pages (routes): `/` runs list · `/runs/:runId/:stage` workspace (`dsl`, `instance`, `simulation`,
  `report`) · `/runs/:runId/lco` full-screen LCO explorer · `/classic` the current single-page flow.

### 4.1 Header
Logo + name (unchanged) · **run selector** (recent runs, "+ New run") · **model indicator** showing the active
provider and model (click opens settings) · **settings** button (§5).

### 4.2 Stage stepper
Seven nodes: three stages, three gates, report. Each shows its status chip. A node is clickable when it is
reachable (its upstream stage is approved); otherwise it is shown locked with a tooltip naming the reason
("Gate 1 not approved yet"). Stale stages show the stale colour and a "re-run needed" tooltip.

### 4.3 Runs list (`/`)
Table: run name · created · intent (first line) · stage chips · total tokens · last activity. Actions: open,
move to project, export JSON, delete (D-063: a confirmation dialog names the run and how many branches stay;
disabled for runs of an evaluation experiment; a branch of a deleted run shows its parent as "(deleted)"). "New run" opens a dialog: name, intent text (becomes the immutable user intent), optional files.
Make clear in the dialog that the intent text cannot be edited later.

---

## 5. Models and API keys (settings dialog)

```
┌ Models & API keys ──────────────────────────────────────────────┐
│  Active provider:  (•) Gemini   ( ) OpenAI   ( ) Anthropic       │
│ ┌ Gemini ─────────────────────────────────────────────────────┐ │
│ │ API key  [••••••••••••••••••••  👁 ]  [Test key]  ✓ valid    │ │
│ │ Main model    [ gemini-… ▾ ]   (stage generation)            │ │
│ │ Light model   [ gemini-…-flash ▾ ] (digests, glossary)       │ │
│ └──────────────────────────────────────────────────────────────┘ │
│  (same card for OpenAI and Anthropic)                            │
│  ⓘ Keys are stored only in this browser and sent with each       │
│    request. They are never stored on the server or in the LCO.   │
│  [Remember keys on this device ☑]   [Clear all keys]             │
└──────────────────────────────────────────────────────────────────┘
```
- Three provider cards, each with key (password field + show/hide, as today), **main** and **light** model
  dropdowns, and a **Test key** button that calls `POST /v1/llm/check`.
- Model lists come from `GET /v1/llm/models` (backend-configured allow-list), not hard-coded in the UI.
- "Remember keys": on → `localStorage` (today's behaviour, migrate `mal-llm-api-key` to the Gemini slot);
  off → `sessionStorage` only. "Clear all keys" removes both.
- Actions that call an LLM are disabled with the existing pattern ("Configure API settings first…") until the
  active provider has a key.
- **Every run records which provider and model produced each artifact** (from the token ledger); the UI shows it
  on every artifact version. Switching models mid-run is allowed but shows a notice, because it matters for
  reproducibility and the evaluation.

---

## 6. Stage screens

All three stages share the same tab structure so the supervisor learns it once:
**Copilot** (inputs + conversation) · **Artifact** (current version, version history) · **Validation**
(validator result for the selected version) · **Decisions** (decisions recorded in this stage) · **Gate**.

### 6.1 Stage 1 — Language (DSL)
**Copilot tab**
- Same input block as today: dropzone + prompt + Send ("Generate language").
- After generation, the same box becomes **Refine**: "Ask the copilot to change something" → `refine`.
- Conversation list below: each turn shows the instruction, the resulting artifact version, and the decisions it
  created (chips `D-007`).

**Artifact tab**
- Toggle `.mal` / JSON. Code viewer with copy / download.
- **Version history** (left rail): `v1 ✗ compile error` → `v2 (patch) ✓`; each with origin (copilot / human),
  attempt type (generation / patch retry / full retry), provider + model, timestamp, sha256 (short).
  Select two versions → **diff view**.
- **Edit** (human-directed change): opens the JSON in an editor; on save asks for a rationale (optional, with
  the note that the copilot will draft one if left empty) → `edit` endpoint → new version, re-validated.

**Validation tab**
- Result card: validator name + version, Passed/Failed, checked hash = artifact hash ✓.
- Diagnostics table: severity · code · message · location; clicking a row jumps to the line in the code view.
- Retry trace: how many attempts, which strategy, why each failed.

**Extras**
- **Glossary** list (element · kind · definition) and **Open questions** list with target stage.
- **Download handoff package** (zip of `.mal`, JSON, digest, decisions, questions, glossary).

### 6.2 Stage 2 — Instance model
**Copilot tab**: system description (textarea) + dropzone (e.g. architecture docs, inventories) + "Generate
instance model"; then Refine as in stage 1. A small info box shows **what the copilot knows from stage 1**:
language name, asset types count, digest summary (link to "Next context" in the LCO panel).

**Artifact tab** — three views of the same model:
- **Assets table:** id · name · type · source component · defenses (on/off) · links count. Filter by type.
- **Links table:** association · from · to.
- **Graph:** nodes coloured by asset type, edges labelled by association; click a node → side card with its
  attributes and the decisions that mention it.
- **Gap report** (prominent, amber): component · reason · closest type. Explain in one line that gaps are
  components the language cannot express, and offer "Reopen stage 1" as the way to close them.
- **Coverage:** inventory items extracted from the description → mapped / in gap report / unmapped (error).

**Validation tab**: conformance diagnostics grouped by code (unknown type, illegal association, multiplicity,
defense not defined, coverage), each linking to the asset/link.

### 6.3 Stage 3 — Simulation
**Copilot tab**: analysis intent (textarea), e.g. "Internet attacker with access to the DMZ — which paths reach
the database, and what changes if MFA is enabled?" → "Generate simulation config".

**Artifact tab — config (form view + JSON view)**
- Attackers and entry points (asset · attack step), targets, defense states, variants (e.g. `baseline`,
  `mfa_on`), TTC overrides, Monte Carlo: iterations, seed, time horizon.
- MVP editing: iterations, seed, horizon and variant defense toggles are editable in the form; any edit creates
  a human-directed version and re-validates. Everything else via Refine or JSON edit.

**Validation tab**: reference diagnostics; **reachability warnings** ("target `inst:db01.read` is not
reachable from the entry points") shown before the gate.

**Gate 3 approves the config.** Then **Run simulation** becomes available (§6.4).

### 6.4 Results and report (`/runs/:id/report`)
```
┌ Results ── variant: [baseline ▾] compare with: [mfa_on ▾] ───────────────────────────────┐
│ Target                     P(success)   TTC median   p10–p90      Δ vs baseline           │
│ inst:db01.read             0.82         4.1 d        1.9–9.6 d    −0.31 / +3.2 d          │
│ inst:web01.compromise      0.97         0.6 d        0.2–1.5 d     0.00 / +0.0 d          │
├──────────────────────────────────────────────────────────────────────────────────────────┤
│ TTC distribution (CDF, both variants)        │ Top attack paths                            │
│ [chart]                                      │ 1. internet → web01.exploit → … (61 %)       │
│                                              │    decisions: [D-003] [D-012] [D-031]        │
├──────────────────────────────────────────────────────────────────────────────────────────┤
│ Analyst report (rendered)  … this path exists because the plant network was modelled     │
│ as flat [D-017] …                                                    [Download .md/.html] │
└──────────────────────────────────────────────────────────────────────────────────────────┘
```
(numbers above are placeholders for the layout only)
- Progress while the simulation runs: elapsed time, iterations done if the backend reports them, cancel.
- **Metrics table** per target and variant; **variant comparison** with deltas (same seeds, D-011).
- **TTC chart:** CDF per variant (one line per variant; direct labels, not colour alone).
- **Top attack paths:** ordered step chain; click a path → highlighted in the instance graph; each path lists
  the linked decision chips.
- **Report:** rendered Markdown. Numbers come from metrics (the backend substitutes placeholders). Decision
  chips are clickable and open the decision in the LCO panel. A **Report validation** badge shows that all
  citations resolved and all cited decisions are active.
- If the report is unsatisfactory: **Override at gate 3** (invalidate decisions, edit config) → re-run.

---

## 7. Gate panel (shared by all three gates)

```
┌ Gate 1 — approve language v2 ─────────────────────────────────────────┐
│ Crossing conditions                                                   │
│  ✓ Latest artifact v2 validated by malc 2.x — passed, hash bound      │
│  ✓ No stale decisions in this stage                                   │
│  ⚠ 1 open question targeted at stage 2 (non-blocking)                 │
│  ○ Digest will be generated after approval                            │
│                                                                       │
│ Comment (optional) [______________________________]                   │
│ [ Approve ]   [ Override… ]   [ Reopen ] (only when approved)         │
└───────────────────────────────────────────────────────────────────────┘
```
- **Checklist** of the crossing conditions from the Validated Handoff Protocol, computed by the backend
  (`GET …/gates/{stage}` returns each condition with status and reason). Approve is disabled while a required
  condition fails, and the failing condition says why.
- **Approve:** confirmation dialog naming the artifact version and hash. After approval: show the generated
  **digest** (intent summary, key decisions, open questions) with a "regenerate digest" action if it failed.
- **Override:** dialog with the list of this stage's active decisions (checkboxes) and a required reason.
  Shows the consequence before confirming: "D-017 will be invalidated. Stage 2 and 3 will become stale."
- **Reopen** (approved stage): warns which downstream stages become stale.
- Each gate action records the actor name. MVP: the actor is a free-text name stored in the browser
  ("Supervisor name" in settings), sent with gate requests.

---

## 8. LCO viewer (context panel and full-screen `/runs/:id/lco`)

| Tab | Content | Analysis features |
|---|---|---|
| **Overview** | run id, schema version, created, stage statuses, user intent (verbatim, read-only, with "immutable" badge), attachments | export LCO JSON (with/without blobs) |
| **Decisions** | table: id · stage · summary · status · origin · affected elements · created; detail drawer: rationale, assumptions, alternatives considered, source artifact, invalidating gate event | filter by stage / status / origin / element; search; invalidated rows struck through but visible |
| **Open questions** | id · raised in · target stage · text · status · resolution | filter open / resolved; **Answer** an open question (D-034, also in the gate panel) |
| **Glossary** | element · kind · definition, grouped by stage | search; click element → highlight everywhere |
| **Artifacts** | per stage and kind: version tree (`supersedes`), created by, provider/model, sha256, validation status | open, download, diff two versions |
| **Digests** | per stage: current digest + previous ones | compare digest vs. decisions it references |
| **Gate log** | timeline of approve / override / reopen / send_back with actor, comment, invalidated and superseded decisions/questions, stale stages | — |
| **Tokens** | ledger table: stage · purpose · provider/model · input/output/cached tokens · latency · attempt · success | totals per stage and purpose (bar chart); CSV export (evaluation instrumentation) |
| **Next context** | what the next copilot will receive: sections with tier (0/1/task) and estimated tokens, from `GET …/context` | expand each section; shows that invalidated decisions are absent |

**Element linking (cross-cutting):** qualified element names (`Host.compromise`, `inst:web01`,
`assoc:NetworkAccess`) render as chips everywhere. Clicking one opens a popover: glossary definition, decisions
that affect it, where it appears (artifact line, graph node, attack paths).

---

## 9. Backend endpoints the UI needs

All under `/v1`. LLM-calling endpoints accept the headers in §10. Existing `/generate-mal` stays for `/classic`.

| Purpose | Method + path | Origin |
|---|---|---|
| List / create runs | `GET /runs`, `POST /runs` | WP2/WP3 |
| Run snapshot (LCO without blob contents) | `GET /runs/{id}` | WP3 M8 |
| Artifact content | `GET /runs/{id}/artifacts/{artifactId}/content` | new (small) |
| Artifact diff | `GET /runs/{id}/artifacts/diff?a=…&b=…` | new (optional; can be done client-side) |
| Stage actions | `POST /runs/{id}/{stage}/generate`, `/refine`, `/edit` (stage ∈ dsl, instance, simulation) | WP3–WP5 |
| Gate status + conditions | `GET /runs/{id}/gates/{stage}` | new (computed from protocol) |
| Gate actions | `POST /runs/{id}/gates/{stage}/approve`, `/override`, `/reopen`, `/regenerate-digest` | WP2/WP3 |
| Send gaps to gate 1 | `GET`/`POST /runs/{id}/instance/send-back`, then `POST /runs/{id}/dsl/apply-change-request` | D-040 |
| Branch run (reopen without changing the run) | `POST /runs/{id}/branches` | D-041 |
| Run simulation | `POST /runs/{id}/simulation/run`, `GET /runs/{id}/simulation/status` | WP5 |
| Metrics, paths, report | `GET /runs/{id}/simulation/metrics`, `/report` | WP5 |
| Attacker view (D-064) | `GET /runs/{id}/simulation/trace?variant=&iteration=` — one iteration replayed per attacker, not stored | UI-M10 |
| Documentation (D-065) | `GET /docs`, `GET /docs/content?path=` — READMEs and `docs/`, read-only | UI-M11 |
| Next-context preview | `GET /runs/{id}/context?stage=…&task=…&focus=…` | WP2 M5 (expose CLI as endpoint) |
| Token ledger | `GET /runs/{id}/ledger` (`?format=csv`) | WP2 |
| Export / import | `GET /runs/{id}/export`, `POST /runs/import` | WP2 |
| Delete run | `DELETE /runs/{id}` (204; 409 `RUN_IN_EXPERIMENT` for evaluation runs) | D-063 |
| Handoff package | `GET /runs/{id}/handoff/{stage}` (zip) | WP3 M7 |
| Models | `GET /llm/models` → providers with allowed main/light models | new |
| Key check | `POST /llm/check` (cheap call, returns ok / error code) | new |

Errors: the backend returns `{code, message, details}`. The UI maps protocol codes to plain messages, e.g.
`PREV_STAGE_NOT_APPROVED` → "Approve gate 1 first", `VALIDATION_FAILED` → "The latest version did not pass
validation", `STAGE_LOCKED` → "This stage is approved. Reopen it to make changes."

**Long requests (MVP):** generation can take minutes. Show a progress state with elapsed time and the current
step if the backend reports it ("generating", "compiling", "retry 2/3"). Set the Cloud Run request timeout high
enough for the MVP; WP6 replaces this with `run_id` + polling/SSE.

---

## 10. API keys and security

- Request headers for LLM-calling endpoints: `X-LLM-Provider`, `X-LLM-Model`, `X-LLM-Light-Model`,
  `X-LLM-Api-Key`. Never in the URL or body; HTTPS only.
- Backend: uses the key for that request only; never stores it, never logs it (redact the header in logs and
  error traces), never writes it to the LCO. The ledger records provider and model.
- Every action that triggers an LLM call sends the key, including **Approve** (digest generation) and **Run
  simulation** (report generation).
- **Render LLM output safely:** reports, rationales and glossary text come from a model. Render Markdown without
  raw HTML (e.g. `react-markdown` with HTML disabled) and never use `dangerouslySetInnerHTML` on model output.
  This matters more because keys live in browser storage.
- CORS: allow only the frontend origin (as today).
- Show in settings that keys in browser storage are readable by any script on this page, and offer the
  session-only option.

---

## 11. States, empty states and feedback

| Situation | UI behaviour |
|---|---|
| No key for active provider | LLM actions disabled, placeholder "Configure API settings first…", link to settings |
| Stage not reachable | stepper node locked + reason; deep link shows an explanation card instead of an empty page |
| Generating | progress state, elapsed time, step name; inputs disabled; cancel (MVP: abort the request) |
| Validation failed after all retries | red banner with diagnostics count, "Refine", "Edit", "Retry" actions |
| Stage stale | violet banner: "Stage 1 was reopened. This stage must be regenerated." + "Regenerate" |
| Backend/LLM error | toast (sonner) with message; details expandable; nothing lost from the form |
| Empty LCO tabs | one line explaining when the tab fills ("Decisions appear after the first generation") |

**Resetting fields (WP8 M8).** A field belongs to the action it feeds and returns to its default when that
action is done or abandoned:

| Where | Reset |
|---|---|
| Dialogs (new run, project, override, reopen, send back, edit, settings) | every opening starts empty (`useResetOnOpen`), so a cancelled entry never reappears; a run created from a use case no longer leaves the case selected for the next run |
| Stage view, LCO panel, results | keyed by run and stage: inputs, comments and choices of one stage or run never carry over to another |
| Copilot panel | instruction cleared after a refinement; attached files cleared after a generation; the stage input stays (it is the editable source text) |
| Questions, image descriptions, config form | Cancel clears the draft; the config form has "Discard changes" |
| Evaluation: new experiment | after Create the ID and the settings form return to the template |
| Evaluation: controls of an experiment | changing pilot or budget drops the dry run; after Start, Pause or Cancel pilot, budget and dry run return to their defaults, so a restart needs a new dry run; another experiment starts with fresh controls and filters |

---

## 12. Research instrumentation (for WP7, E5)
- Every gate action, override and edit is already in the LCO. Additionally log (client → backend, opt-in per
  run): time from "ready for gate" to the gate decision, which LCO tabs were opened before deciding.
- A run can be tagged with an evaluation condition (`integrated`, `no_lco`, `manual`). For `no_lco` the UI hides
  the context panel and the backend disables the assembler's Tier 1 (same UI, clean ablation).

---

## 13. Milestones

- [x] **UI-M0 Backend API for the UI** (added during implementation). Endpoints of §9 that did not exist,
  per-request LLM selection via the headers of §10 (D-029), `{code, message, details}` errors, optional run
  name (D-031), serving the built UI from the API container (D-030). *Tests:* `tests/unit/test_ui_api.py`.
- [x] **UI-M1 Shell.** Routes, header with run selector, stepper, two-column workspace, context-panel toggle,
  status tokens. `/classic` keeps the current page working.
- [x] **UI-M2 Models & keys.** Settings dialog with three providers, migration of the existing Gemini key,
  model lists from backend, key check, header injection in the API client.
- [x] **UI-M3 Stage 1.** Copilot, artifact (versions, diff, edit), validation, glossary, open questions.
- [x] **UI-M4 Gate panel.** Conditions checklist, approve / override / reopen dialogs, digest view.
- [x] **UI-M5 LCO viewer.** All tabs of §8 incl. element chips and "Next context".
- [x] **UI-M6 Stage 2.** Tables, graph, gap report, coverage, conformance diagnostics.
- [x] **UI-M7 Stage 3 + results.** Config form, reachability warnings, run simulation, metrics, chart, paths,
  report with decision chips.
- [x] **UI-M8 Polish & checks.** Error mapping, empty states, safe Markdown rendering, keyboard access,
  < 1024 px layout. End-to-end click-through on `cases/demo` against the backend with the fake LLM.
- [x] **UI-M9 Redesign (D-064).** Design tokens (one accent for actions, status colours only for validator
  results), self-hosted IBM Plex, dark/light/system theme, sidebar shell with projects and recent runs, run
  header with stepper, context summary with the full LCO in a drawer, gate review as checks table plus decision
  panel, quieter pages and forms (advanced options behind disclosures).
- [x] **UI-M10 Lifecycle visualisations (D-064).** Stage 1: language graph (associations, inheritance,
  attack flow) with the attack steps and defenses of each asset type. Stage 2: coverage and gap report in one
  view, attack steps of each asset next to the tables and graph. Stage 3: "Where the attackers are" – one
  iteration replayed per attacker and played over time on the instance graph.
- [x] **UI-M11 Documentation page (D-065).** Sidebar entry "Documentation" with every README of the
  repository and the files of `docs/`, rendered in the app; links between them stay in the app.
- [x] **UI-M12 Server settings (D-074).** Sidebar entry "Server settings" (`/settings`): every setting that is
  not a secret, a storage location, a server path or a security switch is changed in the running tool
  (`GET|PUT|DELETE /v1/settings`), stored on the server and applied from the next request without a restart.
- [x] **UI-M13 Evaluation as list and experiment page (D-075).** Experiments as a table, reference cases behind
  a switch, the form on its own page, one page per experiment with the status action and export in the header
  and the tabs Run, Results and Judges. The MAL-LLM helmet is the favicon.
- [x] **UI-M14 Discard open questions (D-078).** Every open question has "Not relevant…" next to Answer (optional
  reason, supervisor name required); a dismissed question is struck through with who/when/why and a Restore
  button; the LCO panel filters by "dismissed". `POST /v1/runs/{id}/questions/{qid}/dismiss|restore`.
  *Check:* `test_supervisor_dismisses_and_restores_a_question`, `frontend/e2e/dismiss-question.spec.ts`.

Acceptance for the MVP: a supervisor can complete `cases/demo` from intent to report without leaving the UI,
override one decision at gate 2 and see it disappear from "Next context", and export the LCO and token ledger.

## 14. Open questions for the owner

*Answers used for the implementation (October 2026):* (1) Gemini, OpenAI, Anthropic – as stated by the owner at
the start of the project; the offline `fake` provider appears in addition when the server runs the demo. *(December 2026, D-057:* the fake
provider is always offered as "Replay (fake)" with named replay sets, switched on by "Replay mode" in the settings.)
(2) A new `frontend/` folder next to the backend in this repository; `MAL-LLM Frontend/` stays untouched as
reference and its look and feel is reused. (3) "Remember keys on this device" is on by default (keeps today's
behaviour, D-029); session-only is one click away and explained in the dialog. (4) The results view is built
on the current WP5 metrics; it will follow if D-010 changes.

1. **Which three models?** The current frontend only supports Gemini. Assumed: Gemini, OpenAI, Anthropic (one
   main + one light model each). Confirm, or name the three.
2. **Frontend codebase:** continue in the existing Lovable project, or a new repo next to the backend?
3. **Keys in `localStorage` by default** (current behaviour) or session-only by default?
4. Stage 3 details depend on D-010 (simulation engine) — the results view may change after WP5 M1.

## Implementation status (October 2026)

| Milestone | Where |
|---|---|
| UI-M0 | `src/mal_copilot/api/{app.py,llm_access.py}`, `lco/protocol.py` (`gate_conditions`), `tests/unit/test_ui_api.py` |
| UI-M1 | `frontend/src/App.tsx`, `components/layout/`, `pages/` (runs, workspace, LCO, classic) |
| UI-M2 | `components/layout/SettingsDialog.tsx`, `hooks/useSettings.tsx`, `lib/settings.ts`, `lib/api.ts` |
| UI-M3 | `components/stage/` (Copilot, Artifact with versions/diff/edit, Validation, Decisions) |
| UI-M4 | `components/gate/GatePanel.tsx` |
| UI-M5 | `components/lco/LcoPanel.tsx`, `components/common/Chips.tsx` |
| UI-M6 | `components/instance/` (tables, Cytoscape graph, gap report, coverage) |
| UI-M7 | `components/simulation/` (config form, metrics, CDF chart, attack paths, report) |
| UI-M8 | error mapping (`lib/api.ts`), empty states, safe Markdown, `< 1024 px` layout, `frontend/e2e/demo.spec.ts` |
| UI-M9 | `index.css`, `tailwind.config.ts`, `lib/theme.ts`, `components/layout/AppHeader.tsx` (`AppShell`, `PageHeader`), `components/lco/ContextSummary.tsx`, `components/gate/GatePanel.tsx`, `components/ui/` |
| UI-M10 | `lib/language.ts`, `components/language/` (graph, `AssetSteps`), `components/instance/InstanceViews.tsx` (coverage and gaps), `components/simulation/AttackerView.tsx`, `lib/attackers.ts`, `stages/stage3_sim/engine.py` (`trace`) |
| UI-M11 | `src/mal_copilot/api/docs_routes.py`, `frontend/src/pages/DocsPage.tsx`, `lib/docs.ts`, `Dockerfile` (docs stage) |

Acceptance (§13) is automated in `frontend/e2e/demo.spec.ts`: the demo case is completed from intent to report in
the UI, one decision is overridden at gate 2 and is shown to be absent from "Next context", and the LCO export and
token ledger CSV are downloaded. Not implemented (not in the milestones): research instrumentation of §12
(`no_lco` condition). Gate-decision timing was added for study E5 from LCO timestamps (D-054, WP7 M22) and server-reported progress steps (WP6).
