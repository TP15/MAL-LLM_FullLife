# What the dynamic schema guarantees – and what it does not

Stage 2 constrains the LLM with a schema derived from the approved language
([`dynamic_schema.py`](../../src/mal_copilot/stages/stage2_instance/dynamic_schema.py)). For the paper
it is important to state precisely which properties hold *by construction* and which are enforced
*afterwards* by the independent conformance checker.

| Property | Enforced by |
|---|---|
| asset `type` is a concrete type of the language | schema enumeration (by construction) |
| link `field` is *some* association field of the language | schema enumeration |
| defense name is *some* defense of the language | schema enumeration |
| field is valid for the **source asset's** type (incl. inheritance) | conformance checker (`CONF_UNKNOWN_FIELD`) |
| target type compatible with the field (subtypes allowed) | conformance checker (`CONF_INCOMPATIBLE_ENDPOINT`) |
| multiplicity bounds | conformance checker (`CONF_MULTIPLICITY_MIN/MAX`) |
| defense valid for the asset's type | conformance checker (`CONF_UNKNOWN_DEFENSE`) |
| unique, well-formed IDs; links to existing assets | conformance checker |
| every inventory component mapped or reported as gap | conformance checker (`COVERAGE_UNMAPPED`) |
| model loads in mal-toolbox and yields an attack graph | conformance checker (`CONF_TOOLBOX`) |

Because the schema is also re-validated with Pydantic after the call, a provider that ignores the
schema cannot introduce an unknown type either. If a language has more than 500 values in one
enumeration, the field falls back to a plain string (`schema_fallbacks()` reports it); the checker
still rejects invalid values. Analogous narrowing is used for the stage-3 configuration (asset IDs
of the instance, step and defense names of the language).
