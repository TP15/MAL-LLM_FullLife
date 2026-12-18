# How the evaluation works (process view)

This document describes the evaluation module (WP7) as a process: what happens, in which order, who or what
decides, and what you see in the UI at each point. The reference for every detail is the spec
`docs/plan/WP7_evaluation_module.md`; the decisions are D-043 to D-049 in `docs/plan/DECISIONS.md`.

One sentence: **an evaluation is a batch of ordinary runs plus scoring jobs.** The runs use the same copilots,
validators and Lifecycle Context Object (LCO) as a run you start by hand. Only the configuration (provider,
context mode, repair budget, retrieval) and the gate approval differ: in an evaluation a gate is approved
automatically, and only after the independent validator passed.

## 1. The process at a glance

```
 cases (eval/cases)          experiment template (eval/experiments/Q*.yaml)
        \                            /
         \                          /
          v                        v
   1. create experiment  ->  units planned: case x condition x repetition
          |                  project "eval-<id>" created for its runs
          v
   2. dry run            ->  runs, model calls, tokens, cost per provider (no model call)
          |
          v
   3. pilot (optional)   ->  one case, one repetition, all judges; the real ledger feeds the next dry run
          |
          v
   4. full batch         ->  phase "generating": every unit is one run through the copilots
          |                    stage -> validator -> gate (eval-auto, only if passed) -> next stage
          v
   5. scoring            ->  phase "scoring": deterministic scorers + three LLM judges per judged score
          |
          v
   6. results            ->  tables A-C (CSV, Markdown, LaTeX), judge agreement, export zip
```

A person makes three decisions: which template and settings to use, whether the dry-run estimate is
acceptable (Start), and whether to pause, cancel or resume. Everything between Start and the tables is
automatic and recorded.

## 2. Inputs: cases and experiment templates

### Cases

A case is a folder `eval/cases/<id>/` with a `case.yaml`, input documents and reference artefacts. Cases are
read-only for the tool; they change only through the repository. **Evaluation › Reference cases** shows for every case what it
tests (`purpose`), the documents it is based on (`sources`, with links), and every file with a one-line
explanation. Every file, every folder (as zip) and the whole case (zip with a README) can be downloaded.
The fake-provider fixtures are not part of the download; they are recorded test answers, not documents.

| Case | Kind | What it tests | Based on |
|---|---|---|---|
| R | stage 1, requirements | Incident report IR-2025-0427 to a language; scored against 20 requirements | ER 2025 material (report, catalogue, MAL-LLM and Base-LLM outputs) |
| T1–T5 | stage 1, reference | MITRE ATT&CK page to a language; scored with ExPerT against enterpriseLang | ATT&CK pages, enterpriseLang, ER 2025 outputs and ExPerT results |
| L1–L3 | lifecycle | Language, instance model, simulation and report for one story; probes check that decisions carry over | Demo case (L1); fictitious cases written for the paper and reviewed by the owner (L2, L3; D-047) |

Lifecycle cases also have **probes** (`probes.yaml`): checks that a downstream stage follows a specific
upstream design decision (for example "the VPN gateway is modelled as an asset with MFA as a defense"). The
probes of L1–L3 are frozen since December 2026; changing them would change the meaning of the results.

### Experiment templates

A template `eval/experiments/<id>.yaml` names the question, the cases, the conditions (factor levels such as
provider, pipeline, repair budget, retrieval, context mode), the repetitions, the scorers, the judges and, where
fixed beforehand, the hypotheses and the pilot. Since D-079 the predefined set is the six use cases of the paper
(protocol: `docs/evaluation_protocol.md`):

| ID | Question | Cases |
|---|---|---|
| A-SYN | New stage 1 vs. historical MAL-LLM: fewer syntax and semantic errors? | R |
| A-ROLE | How much of the syntax advantage does the role error of the old representation explain alone? | R |
| A-SEM | Is stage-1 semantics at least as good as that of the historical prompt (pinned Gemini, per judge)? | T1–T5 |
| A-CAL | How do the current judges score the original ER 2025 outputs? (no generation) | R, T1–T5 |
| B-ADH | Do stages 2 and 3 follow the decisions better with the full LCO context? (reference stage 1) | L1–L3 |
| B-OVR | Does a decision overridden at gate 1 still act after stages 2–3 are regenerated? | L1–L3 |

The engine still runs the former kinds (repair and retrieval ablation, derived analyses, replay) through
overrides; they have no template of their own.

## 3. Step by step

### Step 1: create the experiment

In **Experiments**, pick a template and optionally an id. The form below is prefilled from the template:
repetitions, cases, generator models, pipeline, repair loop, retrieval, context mode and judges (models without
an API key are marked "no key"). "Offline test (no cost)" switches to the fake generator, the fake judges and one
repetition; "As in the template" resets. The form shows the number of units and sends only what differs from the
template (visible as JSON under "Changes to the template"). Then create. The tool

1. writes a **manifest**: commit, model per role, temperatures, retrieval and repair settings, caps, prompt
   hashes. The manifest hash identifies "the same experiment"; a unit counts as done only for the manifest hash
   it was run with;
2. plans the **units**: one unit per case × condition × repetition (A-CAL and derived analyses plan one unit
   per stored output or source run);
3. creates the project `eval-<experiment id>` (kind *evaluation*). All runs of the experiment and their branches
   land there, apart from your own projects (D-049).

Status: `created`.

### Step 2: dry run

Before anything costs money, the dry run computes the number of runs, the number of model calls (generation,
repairs, judges; ExPerT counted with the configured alignment mode, D-066), tokens and cost per provider. Without a pilot it uses
default estimates; after a pilot it uses the real token ledger of the pilot. No model is called.

### Step 3: pilot (recommended)

The pilot runs one case and one repetition of every condition, then scores them with all judges. It shows
whether keys, models and prompts work, and gives real numbers for the dry run. After the pilot the status is
`created` again, and the pilot units are kept apart from the full batch: the tables show them only with
"Pilot results" ticked in the Results tab (on by default after a pilot), marked as a smoke test in the footer.

### Step 4: full batch (phase "generating")

Start runs every unit that is not yet done for the current manifest. Units run in a queue with a concurrency
per provider (`MALC_EVAL_CONCURRENCY`). An optional budget (tokens or currency) is checked before each unit;
when it is reached, the remaining units become `not_run_budget`.

One **stage-1 unit** (R, T1–T5) is one run:

```
create run (eval tag, evaluation project)
  -> stage-1 copilot or historical MAL-LLM baseline generates the language
  -> stage-1 validator (tree-sitter + mal-toolbox compiler, optionally malc), repair loop on failure
  -> outcome: passed / failed validation
```

One **lifecycle unit** (L1–L3) runs all three stages, each behind its gate:

```
stage 1: copilot generates the language          (B-ADH, B-OVR: the case's reference language with its reference
                                                  decisions, opened once, then branched)
  -> validator passed?  yes -> gate 1 approved by eval-auto   no -> unit stops (failed_validation)
stage 2: copilot builds the instance model
  -> conformance check passed?  yes -> gate 2 approved by eval-auto   no -> unit stops
stage 3: copilot writes the simulation config
  -> sim-config validator passed?  yes -> gate 3 approved by eval-auto   no -> unit stops
  -> Monte Carlo simulation (deterministic code, seeded)
  -> copilot writes the analyst report; report check (citations, numbers from code)
B-OVR only: override the designated reference decision at gate 1 (it becomes invalidated), record the
  counter-convention as a human-directed decision, regenerate stages 2-3
```

The automatic approval follows the design rule of the project: an artefact crosses a gate only with a passing
`ValidationResult` from an independent validator. The copilot's own claim of correctness never counts.

Every model answer of a unit is recorded as a blob, so the unit can be replayed offline and the scores
recomputed without new model calls.

### Step 5: scoring (phase "scoring")

After generation, every done unit is scored by the scorers of the template:

| Scorer | How | Model involved |
|---|---|---|
| compiler, validity | validators on the stored artefacts | no |
| jaccard, reference, probes, context membership, report citations, context size, cost | deterministic code on the LCO and artefacts | no |
| requirements (R) | one judge call per requirement | 3 judges |
| ExPerT (T1–T5) | aspect extraction, matching and scoring prompts of ER 2025, verbatim | 3 judges |

Judged scores come from three judges, one per provider family. The headline is the mean of the judges from
the other families than the generator; agreement is Krippendorff's alpha (D-043). Metrics (precision, recall,
F1, shares, medians) are computed by code from the judge answers, never written by a model. Score records are
keyed by experiment, unit, artefact, scorer, judge and model, so scoring again only fills gaps
(`eval score <exp> --offline --force` recomputes from the stored judge answers).

### Step 6: results and export

- **Results**: tables A (case R: new stage 1 and historical MAL-LLM vs. ER 2025), B (T1–T5: ExPerT vs.
  enterpriseLang) and C (L1–L3: probes held, stages passed, type agreement, tokens). Cells are
  `median [min–max]` over repetitions; the footer names experiment, manifest hash and commit.
- **Judges**: agreement per scorer and judge.
- **Export** (menu in the header of the experiment): a zip with manifest, LCO exports, recorded model answers, judge answers, score records and one
  CSV per scorer.

## 4. States

### Experiment

```
             create
               |
               v
  +------> created ------------- Start / pilot -------------+
  |            ^                                            |
  |            | pilot finished                             v
  |            +---------------------------------------- running ---- all units done, scored ----> finished
  |                                                       |   |  \
  |                         Pause / error in the worker   |   |   \ worker gone (restart, shutdown,
  |                                                       v   |    \ no heartbeat for MALC_EVAL_STALE_AFTER_S)
  +--- Start (resumes) ---------------------------------- paused   v
  +--- Start (resumes) ------------------------------------------- interrupted
                                                          |
                              Cancel (from any state but finished)
                                                          v
                                                      cancelled
```

| Status | Meaning | What you can do |
|---|---|---|
| `created` | planned, or a pilot finished | dry run, pilot, Start |
| `running` | a worker generates (phase `generating`) or scores (phase `scoring`) | watch, Pause, Cancel |
| `paused` | stopped by you, or by an error in the worker (message and log say why) | Start resumes |
| `interrupted` | the worker disappeared, e.g. the server restarted; running units were reset to `pending`, finished units are kept | Start resumes |
| `cancelled` | stopped for good; remaining units `cancelled` | export what exists |
| `finished` | all units run and scored | results, judges, export |

Every experiment that is not `running` can be deleted (header **Delete…**, the trash icon in the list, or
`mal-copilot eval delete <id>`): its runs, recordings, judge answers and scores go with it (D-077). Export it
first if you may need the results again. An experiment whose runs another experiment analyses (derived analysis, replay) is
deleted only after that one.

Why `interrupted` exists (D-048): the experiment runs in a worker thread of the API server, after the Start
request has returned. If that thread dies (a new deployment, the instance is shut down, CPU throttled away on
Cloud Run), nothing can update the status any more. Before the fix the status stayed `running` forever and the
UI kept waiting. Now a running experiment records which worker owns it and a heartbeat; whenever the
experiment is read and its worker is gone, it becomes `interrupted`. Units are idempotent, so resuming only
runs what is missing.

### Unit

```
pending -> running -> done                (validator passed; scored)
                   -> failed_validation   (validator still failing after all repairs; scored as a failure)
                   -> error               (exception, e.g. provider error; reason in the outcome)
pending -> not_run_budget                 (budget reached before the unit started)
pending -> cancelled                      (experiment cancelled)
running -> pending                        (experiment interrupted; runs again on resume)
```

`done` and `failed_validation` both count as "ran" and are scored; a failed validation is a result, not an
error. `error` units are listed under failures with their reason and can be re-run by starting again.

## 5. Watching an experiment: the Run tab

The **project switcher** at the top of every page (D-053) scopes the evaluation: with a project chosen, the page
lists only its experiments and a new experiment puts all its runs into that project; with "All projects" every
experiment is listed and a new one gets its own project `eval-<id>` as before.

**Run paper evaluation** (above the list, D-080) runs the use cases of the paper in one go, one after the other
in the order of the protocol (A-CAL, A-SYN, A-ROLE, A-SEM, B-ADH, B-OVR). The dialog selects the use cases
(all by default), **Pilots only** and **Offline** (fake generators and judges). Each use case uses the
experiment with its own ID: missing ones are created from the template, finished ones are skipped, others are
resumed. A banner above the list shows the progress per use case and a **Stop** button (pauses the current
experiment). The suite stops at the first experiment that does not finish; start it again to continue. The
protocol's checks after each pilot are not automated: read them before starting the full batch.

**Evaluation** lists the experiments with status and progress; a row opens the experiment's own page
(`/eval/<id>?tab=<tab>&unit=<unit>`), so a bookmark, a reload or the way back from a run keeps it (D-075). Its
header shows status, cases, conditions and judges, a link to all its runs, the progress (finished units out of
all units, phase, tokens, time of the last activity) and the action that fits the status: **Pause** while it
runs, **Resume** when it is paused or the worker is gone, **Cancel…** (with confirmation), and the **Export**
menu. A finished experiment opens on **Results**, every other one on **Run**.

The **Run** tab shows

- on the right: **Start** (pilot, budget, **Dry run**, then **Start**; not shown while the experiment runs) and
  the **Setup** (question, conditions, judges, scorers, budget, manifest hash, commit and models);
- a banner if the experiment is paused, interrupted or cancelled;
- **Now running**: one card per running unit with its current step (for example "gate 2: approved by eval-auto
  (conformance check passed)") and the elapsed time;
- the **unit table**: unit (case, condition, repetition), status, duration, outcome, tokens and a link to the run;
  clicking a unit filters the log to it; with several cases a **Case** filter narrows table and log;
- the **activity log** below the table, full width (newest first, last 1000 lines shown, `MALC_EVAL_LOG_MAX`
  = 5000 kept and downloadable with **Download full log**): the steps of every
  unit, one line before and after every model call (purpose, attempt, tokens, latency; never prompts,
  answers or keys) and the scoring progress per unit and scorer.

The runs of a unit are ordinary runs: the link opens the workspace with the LCO, artefacts, decisions and
gates (its banner links back to the experiment with the unit selected), and the experiment's project on the
Runs page lists all of them with their branches.

## 6. Using the reference models

The reference models are the gold standard: the scorers compare every generated artefact with them
automatically (R: requirement catalogue; T1–T5: enterpriseLang via ExPerT; L1–L3: language, instance model and
metrics). You do not select them. To look at them, open a case under **Evaluation › Reference cases** (read, download single files
or the case as a zip). For L1–L3, **Open as run** creates an ordinary run from the reference in the project
"Reference models": language, instance model and simulation config, each checked by its gate validator and
approved in your name, then simulated (D-051). Use it to explore the reference in the workspace (graph,
simulation results, report) and to compare it with a copilot run or branch from it.

## 7. Seeing the prompts

Every model call of a unit is an ordinary run call: open the unit's run, then context panel → Tokens → View
shows system prompt, prompt, schema and answer. Judge calls are listed at the bottom of the **Judges** tab. The
**Prompts** page lists all templates (copilots, shared steps, MAL-LLM baseline, judges) (D-050).

## 8. Running it

UI: **Evaluation** in the header. CLI (same engine):

```bash
uv run mal-copilot eval list                                   # templates, cases, experiments
uv run mal-copilot eval dry-run A-ROLE                         # estimate
uv run mal-copilot eval run A-ROLE --pilot                     # pilot
uv run mal-copilot eval run A-ROLE --budget-tokens 2000000     # full batch with a cap
uv run mal-copilot eval table A-SYN --table A --also A-ROLE --rescored A-CAL --format tex   # table
uv run mal-copilot eval export A-SYN                           # zip
uv run mal-copilot eval run B-ADH --fake                       # offline with the recorded fixtures
uv run mal-copilot eval suite --pilot                          # pilots of all six use cases, protocol order
uv run mal-copilot eval suite                                  # the paper's evaluation, finished ones skipped
```

Deployment note: on Cloud Run the service must run with `--no-cpu-throttling` (set in `deploy/deploy.sh`),
otherwise the worker thread gets no CPU between requests. Even then, a new revision ends running workers;
the experiment then shows `interrupted` and is resumed with Start.
