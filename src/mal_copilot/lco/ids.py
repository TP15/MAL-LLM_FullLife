"""Identifiers and qualified element names (WP2 §5.3).

Run-scoped identifiers
----------------------
``run_id`` and ``artifact_id`` are UUID4 strings. Decisions (``D-001``), open questions (``Q-001``)
and gate events (``G-001``) are numbered sequentially per run by the repository while it holds the
run lock; the number is zero-padded to three digits and simply grows to four digits after 999.

Qualified element names
-----------------------
Every element that a design decision can be *about* has one canonical textual name. The names are
computed by code from the artifacts (never taken from the LLM) and are used to link decisions to
artifacts, to filter context, and to connect simulation findings back to decisions.

==================  ===========================  =========================
Element             Format                       Example
==================  ===========================  =========================
asset type          ``<Type>``                   ``Host``
attack step         ``<Type>.<step>``            ``Host.compromise``
defense             ``<Type>.#<defense>``        ``Host.#patched``
association         ``assoc:<Name>``             ``assoc:NetworkAccess``
instance asset      ``inst:<id>``                ``inst:web01``
instance step       ``inst:<id>.<step>``         ``inst:web01.compromise``
==================  ===========================  =========================

Two names *match* (:func:`matches`) if they are equal or one is a prefix of the other at a ``.``
boundary, so a decision about ``Host`` is relevant for ``Host.compromise`` but not for
``HostGroup``.
"""

from __future__ import annotations

import re
import uuid

_IDENT = r"[A-Za-z_][A-Za-z0-9_]*"
_INST_ID = r"[A-Za-z0-9][A-Za-z0-9_\-]*"
_ELEMENT_RE = re.compile(rf"^(?:{_IDENT}(?:\.#?{_IDENT})?|assoc:{_IDENT}|inst:{_INST_ID}(?:\.#?{_IDENT})?)$")


def new_uuid() -> str:
    return str(uuid.uuid4())


def sequential_id(prefix: str, number: int) -> str:
    """``sequential_id("D", 7)`` -> ``"D-007"``."""
    return f"{prefix}-{number:03d}"


def next_sequential_id(prefix: str, existing: list[str]) -> str:
    numbers = [int(e.split("-", 1)[1]) for e in existing if e.startswith(prefix + "-")]
    return sequential_id(prefix, max(numbers, default=0) + 1)


def is_valid_element_name(name: str) -> bool:
    return bool(_ELEMENT_RE.match(name))


def validate_element_name(name: str) -> str:
    """Return ``name`` unchanged or raise ``ValueError`` if it is not a qualified element name."""
    if not is_valid_element_name(name):
        raise ValueError(f"not a qualified element name: {name!r}")
    return name


def matches(a: str, b: str) -> bool:
    """True if ``a == b`` or one is a prefix of the other at a ``.`` boundary."""
    if a == b:
        return True
    shorter, longer = (a, b) if len(a) < len(b) else (b, a)
    return longer.startswith(shorter + ".")


def matches_any(name: str, others: set[str] | list[str]) -> bool:
    return any(matches(name, o) for o in others)


# Element-name constructors (used by the stage adapters) ------------------------------------------


def asset_type(name: str) -> str:
    return name


def attack_step(asset: str, step: str) -> str:
    return f"{asset}.{step}"


def defense(asset: str, name: str) -> str:
    return f"{asset}.#{name}"


def association(name: str) -> str:
    return f"assoc:{name}"


def instance_asset(asset_id: str) -> str:
    return f"inst:{asset_id}"


def instance_step(asset_id: str, step: str) -> str:
    return f"inst:{asset_id}.{step}"
