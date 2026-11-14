# Architecture

This document describes the software architecture of MAL Copilot: its building blocks, how a
lifecycle run flows through them, and why the main design choices were made. The formal
specification of the Lifecycle Context Object and the Validated Handoff Protocol is in
[protocol.md](protocol.md); design decisions are recorded in [plan/DECISIONS.md](plan/DECISIONS.md).

## 1. Layers

```mermaid
flowchart TB
    subgraph Entry["Entry points"]
        API[FastAPI app<br/>api/app.py]
        CLI[CLI<br/>cli.py]
        EVAL[evaluation scripts<br/>eval/]
    end
    subgraph Stages["Stage copilots (stages/)"]
        S1[Stage1Service<br/>DSL]
        S2[Stage2Service<br/>instance model]
        S3[Stage3Service<br/>simulation + report]
        COMMON[common: RepairLoop · rationale · glossary · LanguageView]
    end
    subgraph Core["LCO core (lco/)"]
        PROT[protocol.py<br/>gate state machine]
        ASM[assembler.py<br/>Tier 0/1 context]
        DIG[digest.py]
        MOD[models.py · ids.py · caps.py]
    end
    subgraph Infra["Infrastructure"]
        LLM[llm/: LLMClient<br/>Gemini · Claude · OpenAI · Fake<br/>+ Ledger + Recorder]
        VAL[validators/: MAL compiler ·<br/>conformance · sim config]
        STO[storage/: LCORepository<br/>DocumentStore · BlobStore]
        MT[(mal-toolbox)]
    end
    API --> Stages
    CLI --> Stages
    EVAL --> Stages
    Stages --> Core
    Stages --> LLM
    Stages --> VAL
    Core --> STO
    VAL --> MT
```

* **Entry points** are thin: they parse input, call one service method and serialise the result.
* **Stage services** implement the copilot workflows. They share a base class
  ([`stages/common/base.py`](../src/mal_copilot/stages/common/base.py)) for storing artifact versions,
  recording validation results and performing gate operations.
* **LCO core** is stage-agnostic. Stage-specific knowledge enters only through a small
  `StageAdapter` per stage (which artifact kind is primary, which elements it contains, how it is
  rendered in prompts).
* **Infrastructure** is hidden behind protocols (`LLMClient`, `DocumentStore`, `BlobStore`), each with
  an offline implementation for tests.

## 2. A lifecycle run

```mermaid
sequenceDiagram
    actor H as Analyst
    participant C1 as Stage-1 copilot
    participant C2 as Stage-2 copilot
    participant C3 as Stage-3 copilot
    participant V as Validators
    participant L as LCO
    H->>C1: CTI text (+ files)
    C1->>L: create run (user intent, verbatim)
    loop until valid or retries exhausted
        C1->>C1: LLM -> MAL JSON -> .mal
        C1->>V: compile
        C1->>L: artifact version + ValidationResult
    end
    C1->>L: design decisions, open questions (cheap model)
    H->>L: approve gate 1  (glossary + digest written)
    H->>C2: system description
    C2->>L: assemble context (language, digest, decisions, questions, glossary)
    C2->>C2: inventory -> instance proposal (types restricted to the language)
    C2->>V: conformance + coverage
    C2->>L: instance model, gap report, mapping decisions, gap questions
    H->>L: approve gate 2
    H->>C3: analysis question
    C3->>V: config validation
    H->>L: approve gate 3 (configuration, before execution)
    C3->>C3: Monte Carlo simulation (seeded) -> metrics (code)
    C3->>C3: link paths to decisions (code)
    C3->>V: report validation (placeholders, citations)
    C3->>L: results, metrics, report
    H-->>L: optional override of decisions -> later stages become stale
    H-->>C1: optional send back of stage-2 gaps -> change request, stage 1 reopened (in place or as a branch run)
```

Going back to an earlier gate (override, reopen, send back) makes every later stage that has started
`stale` and supersedes its active decisions and open questions (ADR D-039). Instead of changing the run,
the supervisor can branch it: a new run copies the stages up to the reopened one, the original run stays
untouched (ADR D-041). Details: [protocol.md](protocol.md) §3.

## 3. Stage workflows

### 3.1 Stage 1 – DSL copilot

* **Representation.** The LLM produces a JSON object of the `MALModel` schema
  ([`mal_schema.py`](../src/mal_copilot/stages/stage1_dsl/mal_schema.py)): categories, assets (abstract,
  inheritance), attack steps (OR/AND/defense, TTC distribution, reaches) and associations.
  Constrained decoding guarantees the shape; a deterministic transpiler
  ([`transpile.py`](../src/mal_copilot/stages/stage1_dsl/transpile.py)) produces `.mal` text.
* **Validation.** [`validators/malc.py`](../src/mal_copilot/validators/malc.py): tree-sitter syntax check,
  mal-toolbox compiler/analyser, language-graph construction, optional reference `malc` (ADR D-017).
* **Repair.** [`RepairLoop`](../src/mal_copilot/stages/common/retry.py): the model answers with
  JSON-Patch operations against the failing attempt (or regenerates fully, ADR D-008). Every attempt
  is stored as an artifact version with its validation result.
* **Rationale.** A second, cheaper call extracts design decisions and open questions (ADR D-009);
  element names it mentions are accepted only if they exist in the language.
* **Refinement / human edits.** `refine` (copilot-proposed patch) and `submit_human_edit`
  (human-directed) produce new versions; `affected_elements` are the element diff between the two
  versions, computed in code.

### 3.2 Stage 2 – instance copilot

* **Language as type system.** [`dynamic_schema.py`](../src/mal_copilot/stages/stage2_instance/dynamic_schema.py)
  derives, at runtime, a schema whose enumerations contain exactly the concrete asset types,
  association fields and defenses of the approved language. Type conformance therefore holds by
  construction; everything a JSON schema cannot express is checked by the
  [conformance checker](../src/mal_copilot/validators/conformance.py) (see
  [notes/schema_honesty.md](notes/schema_honesty.md)).
* **Inventory and coverage.** The description is first turned into a component inventory with
  verbatim quotes; every component must be mapped to an asset or reported as a *gap*. Gaps become
  open questions for the simulation stage (one per open gap, retired when a version closes it, ADR
  D-039), so that the report can state what is not covered.
* **Send back.** Gaps (and validator errors) can be sent to gate 1 as a deterministic change request;
  the stage-1 copilot extends the language, which must pass its validator and gate 1 again (ADR D-040).
* **Output format.** The instance model is stored in the mal-toolbox model format (ADR D-007), so the
  attack graph can be generated without conversion ([notes/maltoolbox_format.md](notes/maltoolbox_format.md)).

* **mal-toolbox analysis (WP4b).** Independently of the gate, the instance model can be analysed
  with mal-toolbox: reachability under MAL semantics, defenses that cut off the attacker, what-if
  association cuts and graph paths ([notes/analysis.md](notes/analysis.md)). The analysis is
  advisory (ADR D-026): it is shown to the human and written to the e2e outputs, but it is not a
  gate condition and not part of the assembled context. Model files that do not come from the
  copilot are validated first by `ToolboxModelChecker` (ADR D-028).

### 3.3 Stage 3 – simulation copilot

* **Configuration.** Entry points, targets, defense states, TTC overrides, defense variants and Monte
  Carlo parameters; the schema is narrowed to the approved instance and language; the validator
  checks combinations and reachability.
* **Gate before execution.** The human approves the configuration; results, metrics and the
  report are derived artifacts of the approved configuration (ADR D-020).
* **Engine.** Earliest-compromise propagation over the mal-toolbox attack graph with sampled TTCs,
  seeded and with common random numbers across variants (ADR D-010, D-011,
  [notes/simulation_engine.md](notes/simulation_engine.md)).
* **Metrics and linking.** Probabilities, TTC statistics and frequent critical paths are computed in
  code ([`metrics.py`](../src/mal_copilot/stages/stage3_sim/metrics.py)); paths are linked to active
  design decisions through the elements they touch ([`linking.py`](../src/mal_copilot/stages/stage3_sim/linking.py)).
* **Report.** The model writes prose with `{{metric:<key>}}` placeholders and cites decision IDs. The
  [report validator](../src/mal_copilot/stages/stage3_sim/report.py) rejects digits in prose, unknown
  metrics and citations of decisions that are invalidated or not linked to the explained finding.

## 4. Cross-cutting concerns

| Concern | Realisation |
|---|---|
| Provider independence | one `LLMClient` interface; providers implement a single `_call` method ([llm_providers.md](llm_providers.md)) |
| Reproducibility | content-addressed blobs, run export/import, fixture recording/replay, seeded simulation |
| Cost transparency | token ledger per call (provider, model, purpose, attempt, tokens, latency) |
| Existing languages as base | a GitHub link imports e.g. coreLang once (pinned, flattened, compiled); stage 1 generates only an extension that inherits from it (D-042) |
| Images as input | described once as text by a vision model, reviewed and correctable by the supervisor; copilots see only the text (D-037) |
| Auditability | append-only repository API, every artifact version with validation result, gate events |
| Configurability | all limits, models and strategies are settings (no hard-coded model IDs) |
| Security | credentials only server-side (service account, Secret Manager); no API keys in requests |

## 5. Why these choices?

* **JSON intermediate representation instead of raw `.mal`:** constrained decoding eliminates a
  whole class of syntax errors; the transpiler is deterministic and testable (MAL-LLM finding).
* **Deterministic validators as gate keepers:** the evaluation of MAL-LLM showed that unconstrained
  LLMs produce many syntax errors; compilers and checkers provide objective, reproducible evidence.
* **Separate rationale call:** keeps the generation prompt focused and makes decision capture an
  independent, ablatable component.
* **One JSON document per run (D-015):** for a research prototype with low write concurrency this
  is the simplest persistence that still provides atomic, versioned, auditable state on Cloud
  Storage; the repository interface allows a database later without changing the stages.
* **Own simulation engine (D-010):** the semantics fit on one page, are fully deterministic under a
  seed, support common random numbers, and can be described precisely in the paper.
