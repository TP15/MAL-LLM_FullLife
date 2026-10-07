"""MAL Copilot: LLM copilots across the Meta Attack Language (MAL) lifecycle.

The package extends MAL-LLM (unstructured text -> compilable ``.mal`` language) to the full
threat-modelling lifecycle of the MAL framework:

* **Stage 1 (dsl)** - a domain-specific MAL language is generated from CTI / domain text.
* **Stage 2 (instance)** - a concrete system description is mapped onto an instance model that
  conforms to the approved language.
* **Stage 3 (simulation)** - an analyst's question is turned into a validated simulation
  configuration, a reproducible Monte Carlo simulation and a report whose numbers come from code.

The stages are connected by the **Lifecycle Context Object (LCO)**, the structured memory of a run,
and the **Validated Handoff Protocol**, which only lets an artifact cross a stage boundary (a *gate*)
if an independent deterministic validator accepted it *and* a human approved it.

Sub-packages
------------
``lco``         schemas, gate protocol, context assembler, digest writer, export/import
``storage``     persistence of LCO documents and artifact blobs (memory, local disk, Cloud Storage)
``llm``         provider-neutral LLM layer (Gemini, Claude, OpenAI, offline fake) + token ledger
``validators``  deterministic validators, one per stage
``stages``      the three stage copilots and their shared retry loop
``api``         FastAPI application (deployed on Google Cloud Run)
"""

__version__ = "0.1.0"
