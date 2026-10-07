"""Deterministic analyses on the mal-toolbox attack graph of an instance model (WP4b).

The modules work on a :class:`~mal_copilot.analysis.semantics.StepGraph`, a plain snapshot of a
mal-toolbox ``AttackGraph`` keyed by full step names (``"<asset name>:<step>"``). No LLM is involved;
every number is computed here and can be cited in reports (CLAUDE.md design rules).
"""
