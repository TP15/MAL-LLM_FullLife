# WP4 — Stage-2 copilot: instance model generation

> Depends on WP2 and WP3 (consumes the approved stage-1 handoff). Decisions: D-001, D-007, D-008, D-009.

## Goal
Translate a description of a concrete system into an instance model that conforms to the approved stage-1
language. The language is the type system of this stage: the copilot may map real components to existing asset
types, but must report a gap instead of inventing anything.

## Inputs / outputs
- **In:** approved `mal_source` (Tier 0), stage-1 digest (Tier 1), system description (prose; optional uploaded
  files), analyst focus if given.
- **Out:** `instance_model` artifact (mal-toolbox format, D-007), `gap_report` artifact, `ValidationResult` from
  the conformance checker, mapping decisions in the LCO.

## Target layout
```
src/mal_copilot/stages/stage2_instance/
  language_view.py     # read-only view of the compiled language (types, inheritance, associations, defenses, steps)
  dynamic_schema.py    # runtime Pydantic models derived from the language
  inventory.py         # component inventory extraction
  convert.py           # proposal → mal-toolbox Model → file
  service.py           # Stage2Service
src/mal_copilot/validators/conformance.py
docs/notes/maltoolbox_format.md
```

## Milestones
- [x] **M1 Investigate mal-toolbox and pin it.** Install the latest mal-toolbox, pin the exact version. Find out
  (by reading the installed source, not by guessing): how to load a `.mal` file into a language graph, how to
  create a `Model`, add assets / associations / defense settings, save and load it, and generate an attack graph.
  Write `docs/notes/maltoolbox_format.md` with a minimal, real example file produced by the library.
  *Verify:* a script loads the WP3 handoff fixture language, builds a 3-asset model programmatically, saves it,
  reloads it and generates an attack graph.
- [x] **M2 `LanguageView`.** From the language graph: concrete (non-abstract) asset types; inheritance resolved;
  per type its attack steps and defenses (incl. inherited); associations with field/role names, endpoint types
  and multiplicities. Pure data, no LLM. *Tests:* against the fixture language incl. inheritance cases.
- [x] **M3 Dynamic schema derivation.** `build_instance_schema(view) -> type[BaseModel]` via `create_model`:
  - `Asset{id (slug pattern), name, type: Literal[<concrete types>], source_component: str, defenses: list[{name: Literal[<all defense names>], enabled: bool}]}`
  - `Link{association: Literal[<association names>], left_id, right_id}` (field/role names per what M1 shows the
    format needs)
  - `Gap{component, reason, closest_type: Literal[<types>] | None}`
  - wrapper `InstanceProposal{assets, links, gaps, mapping_notes: list[{asset_id, note}]}`
  Convert with the shared Gemini schema helpers. If a language exceeds Gemini's enum/schema limits, document the
  limit and fall back to `str` + checker (keep the fallback explicit in code and notes).
  **Paper honesty note:** this makes types conformant by construction; endpoint compatibility and multiplicities
  cannot be expressed in the schema and are enforced by the checker (M4). Write this in `docs/notes/`.
  *Tests:* literals equal the language's sets exactly; two different languages produce different schemas.
- [x] **M4 `ConformanceChecker` (stage-2 validator).** Independent, deterministic. Diagnostics with stable codes:
  duplicate IDs · unknown or abstract type · unknown association · endpoint types incompatible (respecting
  inheritance) · multiplicity upper bound exceeded · lower bound not met (error) · defense not defined for the
  asset's type · link to unknown asset · final check that the converted model loads in mal-toolbox and an attack
  graph can be generated. Warnings: assets without links. *Tests:* one invalid fixture per diagnostic code, plus
  a valid model with zero diagnostics.
- [x] **M5 Inventory & coverage.** Two-step copilot: (1) extract a component inventory from the description
  (structured list with stable IDs and a source quote ≤ 200 chars); (2) map. Coverage rule, checked
  deterministically and added to the validation result: every inventory item is mapped to ≥1 asset
  (`source_component`) or appears in `gaps`. *Tests:* missing coverage produces a `COVERAGE_UNMAPPED` error.
- [x] **M6 Stage2Service.** `start_stage(instance)` (protocol enforces stage 1 approved); context via the
  assembler (Tier 0 = `.mal` source, Tier 1 = stage-1 digest; focus elements = types named in the inventory
  mapping when available); generation with the dynamic schema; retry loop from `stages/common/retry.py` with
  checker diagnostics; store `instance_model` + `gap_report`. Mapping decisions (D-009): one `DesignDecision`
  per non-trivial mapping note, `affected_elements = [inst:<id>, <Type>]`, computed in code.
  `refine(...)` and `submit_human_edit(...)` as in WP3, reusing the same machinery.
  *Tests:* offline E2E with fake fixtures on `cases/demo` (system description with 4–6 components, one of which
  has no matching type → must land in `gaps`).
- [x] **M7 Gate view & export.** CLI `show-instance --run <id>` prints an asset table and a link table, writes a
  mermaid graph file and the gap report as Markdown. Approve/override through the protocol; digest on approve.
  `export-handoff --stage instance` extends the WP3 package.
- [x] **M8 API.** `/v1/runs/{id}/instance/generate|refine|edit`, gates for `instance`. Thin, synchronous.
- [x] **M9 Case-study models (D4.3).** For `cases/demo` (and the owner's case study once provided) produce
  validated instance models; commit them with their gap reports as fixtures for WP5.

## Optional (stretch, do not start without asking)
Ingestion adapters for machine-readable inventories (Terraform state, nmap XML, CMDB export) that feed M5's
inventory instead of prose.

## Definition of done
M1–M8 ticked; conformance checker has a test per diagnostic code; offline E2E reaches an approved stage 2;
`docs/notes/maltoolbox_format.md` and the schema-honesty note exist.

## Stop and ask the owner if
- The pinned mal-toolbox cannot load languages produced by stage 1 (stage-1 output may need adjusting).
- Multiplicity lower bounds turn out to be impractical as errors for realistic descriptions.
- Gemini schema limits force the `str` fallback for the demo language.

---

## Implementation status (October 2026)

| Milestone | Status | Where |
|---|---|---|
| M1 | done – mal-toolbox 2.11.0 pinned, findings documented | `docs/notes/maltoolbox_format.md` |
| M2 | done (shared by all stages) | `stages/common/language.py` |
| M3 | done; links are field-based (D-021); honesty note | `stages/stage2_instance/dynamic_schema.py`, `docs/notes/schema_honesty.md` |
| M4 | done – one test per diagnostic code | `validators/conformance.py`, `tests/unit/test_stage2.py` |
| M5 | done – verbatim quotes checked, `COVERAGE_UNMAPPED` | `stages/stage2_instance/inventory.py` |
| M6 | done – incl. gap → open question (D-023) | `stages/stage2_instance/service.py` |
| M7 | done – `mal-copilot instance show` (tables, mermaid, gap report) | `cli.py` |
| M8 | done | `api/app.py` |
| M9 | done for `cases/demo`; owner case study still to be provided | `cases/demo/expected/` |

Note: the focus-element filter of the assembler is not applied during the initial generation (the mapping is not
known before the call); the full Tier 1 context is used.
