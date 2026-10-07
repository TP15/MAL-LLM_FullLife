"""The three stage copilots.

``stage1_dsl``       text -> MAL language (``.mal``)
``stage2_instance``  system description -> instance model conforming to the language
``stage3_sim``       analysis intent -> simulation config -> Monte Carlo results -> analyst report
``common``           shared machinery (repair loop, rationale capture, glossary, language view)
"""

from __future__ import annotations


def register_default_adapters() -> None:
    """Register the production stage adapters (keeps adapters registered by tests)."""
    from mal_copilot.lco.adapters import register_adapter
    from mal_copilot.stages.stage1_dsl.adapter import DslAdapter
    from mal_copilot.stages.stage2_instance.adapter import InstanceAdapter
    from mal_copilot.stages.stage3_sim.adapter import SimulationAdapter

    register_adapter(DslAdapter(), replace=False)
    register_adapter(InstanceAdapter(), replace=False)
    register_adapter(SimulationAdapter(), replace=False)
