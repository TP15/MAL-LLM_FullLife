# The Lifecycle Context Object and the Validated Handoff Protocol

*Specification D2.3 – reference implementation in [`src/mal_copilot/lco/`](../src/mal_copilot/lco).*

## 1. Purpose

LLM copilots that support different stages of the MAL lifecycle (language engineering, system
modelling, attack simulation) run in separate sessions. Two failure modes follow:

* **context loss** – a later copilot does not know the intent and the design decisions behind an
  earlier artifact, so it cannot respect or knowingly revise them;
* **error propagation** – an invalid artifact silently becomes the input of the next stage.

The **Lifecycle Context Object (LCO)** is the single, structured memory of a lifecycle run. The
**Validated Handoff Protocol** is a state machine on top of the LCO that governs when an artifact
may cross a stage boundary and what context downstream copilots receive. Together they answer the
research question of how context can be carried across LLM-supported lifecycle stages without
propagating unvalidated content (RQ2 of the project plan); the evaluation E2 measures whether stale
or invalidated context leaks into later stages.

## 2. Structure of the LCO

```mermaid
classDiagram
    class LifecycleContext {
        schema_version
        run_id
        user_intent : UserIntent
        stage_status : map StageId -> StageStatus
    }
    class UserIntent { text (verbatim, frozen); attachments }
    class StageArtifact {
        artifact_id; stage; kind; version
        blob_uri; sha256; created_by; supersedes
        validation : ValidationResult
    }
    class ValidationResult { validator; validator_version; passed; diagnostics; checked_artifact_sha256 }
    class DesignDecision {
        decision_id (D-001); stage; summary; rationale; assumptions
        affected_elements (computed in code); origin
        status : active | invalidated | superseded; invalidated_by_event; superseded_by
    }
    class OpenQuestion { question_id (Q-001); raised_in_stage; target_stage; text; about; status : open | resolved | superseded | dismissed; proposed_resolution }
    class GlossaryEntry { stage; element; kind; definition }
    class StageDigest { stage; seq; intent_summary; key_decision_ids; open_question_ids; based_on_artifact_sha256 }
    class GateEvent { event_id (G-001); stage; action; actor; invalidated_decision_ids; stale_stages; superseded_decision_ids; superseded_question_ids; source_stage }
    class TokenLedgerEntry { stage; purpose; provider; model; tokens; latency_ms; attempt; succeeded }
    LifecycleContext *-- UserIntent
    LifecycleContext *-- "*" StageArtifact
    StageArtifact o-- "0..1" ValidationResult
    LifecycleContext *-- "*" DesignDecision
    LifecycleContext *-- "*" OpenQuestion
    LifecycleContext *-- "*" GlossaryEntry
    LifecycleContext *-- "*" StageDigest
    LifecycleContext *-- "*" GateEvent
    LifecycleContext *-- "*" TokenLedgerEntry
```

Key properties:

* **Content by reference.** Artifact content lives in content-addressed blob storage; the LCO keeps
  URI and sha256. Every read is verified against the hash.
* **Append-only.** The repository offers no operation to modify artifacts, decision content, gate
  events or ledger entries. Only the status of decisions (`active → invalidated | superseded`) and of
  open questions (`open → resolved`, once, with the supervisor's answer, D-034; `open | resolved →
  superseded`, D-039; `open ⇄ dismissed`, the supervisor marks a question as not relevant or restores it,
  D-078) and a copilot's proposed answer (D-040) can change.
* **Qualified element names** link decisions to model elements: `Host`, `Host.compromise`,
  `Host.#patched`, `assoc:NetworkAccess`, `inst:web01`, `inst:web01.compromise`. Two names match if
  they are equal or one is a prefix of the other at a `.` boundary.
* **Configurable caps** bound the length of every text field; they are checked when writing, not
  when reading, so historic runs stay loadable after a cap changes.

## 3. State machine

```mermaid
stateDiagram-v2
    [*] --> not_started
    not_started --> in_progress: start_stage\n(previous stage approved + current digest)
    stale --> in_progress: start_stage
    in_progress --> in_progress: register_artifact
    in_progress --> ready_for_gate: record_validation(passed, latest primary)
    ready_for_gate --> in_progress: register_artifact(primary)
    ready_for_gate --> approved: approve (human) + digest
    approved --> approved: register_artifact(derived)\n[simulation only]
    approved --> in_progress: reopen
    approved --> in_progress: send_back(findings of a later stage)
    approved --> in_progress: override(decisions)
    ready_for_gate --> in_progress: override(decisions)
    note right of approved
        reopen / send_back / override set every later
        stage that has started to "stale" and supersede
        its active decisions and open questions (D-039)
    end note
```

Operations (all executed under a per-run lock, errors carry stable codes):

| Operation | Allowed in | Effect / preconditions |
|---|---|---|
| `start_stage` | `not_started`, `stale` | previous stage `approved` **and** its current digest is based on its latest primary artifact (`PREV_STAGE_NOT_APPROVED`, `DIGEST_MISSING`, `DIGEST_OUTDATED`) |
| `register_artifact` | `in_progress`, `ready_for_gate` | new version (auto-numbered, `supersedes` same stage and kind); a new *primary* version voids readiness; in `approved` only derived kinds (`STAGE_LOCKED`) |
| `record_validation` | any | stored for audit; a *passing* result for the *latest primary* artifact moves `in_progress → ready_for_gate`; hash must match (`SHA_MISMATCH`) |
| `approve` | `ready_for_gate` | latest primary artifact validated and passed (`NOT_VALIDATED`, `VALIDATION_FAILED`); writes a gate event; then the digest writer runs |
| `override` | `ready_for_gate`, `approved` | named decisions must exist, belong to the stage and be active; they become `invalidated`; later stages become `stale` |
| `reopen` | `approved` | later stages become `stale` |
| `send_back` | target `approved` (reopened) or `in_progress`/`ready_for_gate` | findings of a *later* stage (`SEND_BACK_DIRECTION`) are stored as a `change_request` artifact of the target stage and referenced by a `send_back` event; the copilot of the target stage then works on them, and the target gate must be approved again (D-040) |

**Going back retires later work (D-039).** `override`, `reopen` and `send_back` set every later stage
that has started to `stale`, set its active decisions and open questions to `superseded` (listed in
the event: `superseded_decision_ids`, `superseded_question_ids`) and clear its glossary. Artifacts,
digests, gate events and the supervisor's answers stay. Earlier stages and the reopened stage itself
are untouched (except the decisions an override names). The gate status lists what going back would
retire (`superseded_on_override_or_reopen`).

**Branch runs (D-041).** Instead of going back in place, a run can be branched: a new run copies the
reopened stage and all earlier stages (artifacts with their blobs, decisions, questions, glossary,
digests, image descriptions and gate events, with their IDs) and starts the later stages as
`not_started`. The parent run is only read; the branch records `forked_from`. The operation is then
the same `reopen`/`send_back`, applied in the branch.

If writing the digest fails after an approval, the stage remains `approved` without digest and the
next stage cannot start until `regenerate_digest` succeeds.

## 4. Invariants

The following invariants are checked by a property-based test that applies random operation
sequences ([`tests/unit/test_protocol_properties.py`](../tests/unit/test_protocol_properties.py)):

1. A stage is `approved` only if its latest primary artifact has a passing validation and an
   `approve` event exists after that artifact's creation.
2. A stage after `dsl` is `in_progress`, `ready_for_gate` or `approved` only if all earlier stages
   are `approved`.
3. An invalidated or superseded decision never becomes active again.
4. Every invalidation is referenced by exactly one `override` event.
5. Every superseded decision is referenced by exactly one gate event (D-039).

## 5. Context tiers

Downstream copilots receive upstream knowledge exclusively through the deterministic
[context assembler](../src/mal_copilot/lco/assembler.py):

| Tier | Content | Source |
|---|---|---|
| 0 | the validated primary artifacts of approved upstream stages, verbatim | blob store (hash-verified) |
| 1 | user intent (verbatim), stage digests, **active** decisions, open questions for the target stage and the supervisor's answers to them (D-034), glossary | LCO |
| task | the instruction of the current call | stage service |

Rules: fixed section order (stable prefixes, cache friendly); all lists sorted; no timestamps;
invalidated and superseded decisions and superseded questions never included; optional focus
filtering by element names (prefix rule).
Example (abridged, from the demo case study, context of stage 2):

```
=== artifact:dsl ===
#id: "org.mal-lang.webshoplang"
...
=== user_intent ===
Incident report (fictitious, for demonstration): credential phishing at an online shop ...
=== digest:dsl ===
The language models credential phishing against employees, credential reuse and caching ...
 Open: The time-to-compromise values are rough estimates ... (Q-001)
=== decisions ===
D-002 [dsl] A login requires both a network connection and usable credentials. — ... {elements: Credentials.use, Machine.authenticate, Machine.login}
D-003 [dsl] Credentials cached on a machine are a separate association. — ... {elements: Machine.compromise, assoc:CredentialCache}
D-001 [dsl] Machine is an abstract parent of Workstation, Server and DatabaseServer. — ...
=== glossary ===
Credentials (asset_type): A username/password pair that grants access to machines.
...
=== task ===
SYSTEM DESCRIPTION: ...
```

Use `mal-copilot context <run_id> --stage instance` to print the context of any run.

## 6. Invalidation semantics

An analyst who disagrees with a design decision at a gate *overrides* it. The protocol

1. records an `override` gate event naming the decisions and the reason,
2. sets exactly these decisions to `invalidated` – **no cascade** to dependent decisions (ADR D-002),
3. marks all later stages that have started as `stale` and returns the stage to `in_progress`.

From then on the decisions are excluded from every assembled context, can no longer be selected as
key decisions of a digest, and can no longer be cited in an analyst report (the report validator
rejects them). Whether non-cascading invalidation suffices is an empirical question addressed by
evaluation E2 (does stale context leak into later stages?).

## 7. Gates in the three stages

| Stage | Primary artifact | Validator | Gate meaning |
|---|---|---|---|
| dsl | `.mal` source | MAL compiler (syntax, semantics, language graph) | the language is accepted as type system for modelling |
| instance | mal-toolbox model JSON | conformance checker + inventory coverage | the model is an accepted representation of the system |
| simulation | simulation configuration | configuration validator (+ reachability warnings) | the experiment is accepted **before** it runs |

## 8. Mapping to the evaluation

* **E2 (context carry-over):** compare downstream outputs with full LCO context vs. reduced context
  (e.g. Tier 0 only) and count references to invalidated decisions; the assembler's deterministic
  output makes the conditions exactly reproducible.
* **Cost:** the token ledger attributes every token to stage, purpose and attempt.
* **Audit:** an exported run contains all versions, validation results and gate events, allowing
  post-hoc analysis of how often gates rejected or overrode copilot proposals.
