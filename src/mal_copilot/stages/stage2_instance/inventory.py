"""Step 1 of the stage-2 copilot: extract a component inventory from the system description.

Separating *what exists* (inventory) from *how it maps onto the language* (instance proposal) makes
coverage checkable: every inventory item must end up as an asset or as a reported gap
(``COVERAGE_UNMAPPED`` otherwise). The inventory is validated deterministically (unique slug IDs,
quotes of at most 200 characters that occur in the description, located tolerantly and replaced by
the description's own text, D-035); one retry on violations.
"""

from __future__ import annotations

import re

from mal_copilot.config import Settings
from mal_copilot.errors import LLMOutputError
from mal_copilot.lco.models import StageId
from mal_copilot.llm.base import CallContext, LLMClient
from mal_copilot.stages.stage2_instance.models import SLUG, ComponentInventory
from mal_copilot.stages.stage2_instance.quotes import locate_quote

QUOTE_MAX = 200  # characters; the schema description promises the model this length

SYSTEM_PROMPT = """You extract a component inventory from a system description for threat modelling.
List every concrete, security-relevant component: networks, machines, applications, data stores,
people/roles, accounts and credentials, external services. One entry per real-world component.
component_id: lower-case slug, unique (e.g. 'c-db-server'). source_quote: a verbatim excerpt
(<= 200 characters) of the description that mentions the component - copied character by character
in the description's own language: never translate, paraphrase, shorten with '...' or add markup."""


def _problems(inventory: ComponentInventory, description: str, settings: Settings) -> list[str]:
    """Deterministic checks; a quote that is found is replaced by the description's own span (D-035)."""
    problems, seen = [], set()
    for c in inventory.components:
        if c.component_id in seen:
            problems.append(f"duplicate component_id {c.component_id}")
        seen.add(c.component_id)
        if not re.match(SLUG, c.component_id):
            problems.append(f"component_id {c.component_id} is not a lower-case slug")
        if len(c.source_quote) > QUOTE_MAX:
            problems.append(f"source_quote of {c.component_id} is longer than {QUOTE_MAX} characters")
            continue
        span = locate_quote(c.source_quote, description, settings.inventory_quote_min_similarity, QUOTE_MAX)
        if span is None:
            problems.append(
                f"source_quote of {c.component_id} does not occur verbatim in the description "
                f"(copy it character by character, in the description's language): {c.source_quote!r}"
            )
        else:
            c.source_quote = span
    return problems


def extract_inventory(
    llm: LLMClient, settings: Settings, *, run_id: str, description: str
) -> ComponentInventory:
    prompt = f"SYSTEM DESCRIPTION:\n{description}"
    for attempt in (1, 2):
        result = llm.generate_structured(
            system=SYSTEM_PROMPT,
            prompt=prompt,
            schema=ComponentInventory,
            ctx=CallContext(run_id, StageId.INSTANCE, "inventory", attempt),
            model=settings.cheap_model(),
        )
        problems = _problems(result.value, description, settings)
        if not problems:
            return result.value
        prompt += "\n\nYOUR PREVIOUS ANSWER WAS REJECTED:\n- " + "\n- ".join(problems)
    raise LLMOutputError(result.raw_text, "; ".join(problems))
