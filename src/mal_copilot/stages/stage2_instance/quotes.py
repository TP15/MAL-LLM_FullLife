"""Locate an LLM-proposed source quote in the system description (D-035).

The inventory's ``source_quote`` anchors each component in the user's text. Models rarely copy
character by character: they change typographic quotes and dashes, drop Markdown markup, change the
case, shorten with an ellipsis or alter a word. Rejecting all of that made stage 2 fail on real
descriptions. :func:`locate_quote` therefore searches deterministically, in this order:

1. after normalisation (Unicode NFKC, quotes/dashes unified, Markdown markup removed, whitespace
   collapsed, case folded) the quote is a substring of the description;
2. a quote shortened with ``...``: every fragment occurs, in order;
3. a near-verbatim quote: the most similar window of the description reaches
   ``Settings.inventory_quote_min_similarity``.

On success it returns the matching span **of the description itself**, which replaces the model's
quote. A stored quote therefore always occurs verbatim (up to whitespace) in the user's text; the
model's own wording is never trusted. ``None`` means the quote was not found and the inventory is
rejected as before.
"""

from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher

_TRANSLATE = str.maketrans(
    {
        "‘": "'",
        "’": "'",
        "‚": "'",
        "‛": "'",
        "′": "'",
        "“": '"',
        "”": '"',
        "„": '"',
        "‟": '"',
        "«": '"',
        "»": '"',
        "″": '"',
        "‐": "-",
        "‑": "-",
        "‒": "-",
        "–": "-",
        "—": "-",
        "―": "-",
        "−": "-",
        "­": "",  # soft hyphen
    }
)
_MARKUP = set("*_`#>|")
_ELLIPSIS = re.compile(r"\s*(?:\.\.\.|\[\.\.\.\]|\(\.\.\.\))\s*")
_MIN_FRAGMENT = 4  # shorter ellipsis fragments match almost anywhere
_MAX_ANCHORS = 10  # longest common blocks tried as anchors for the near-verbatim search


def normalise(text: str) -> tuple[str, list[int]]:
    """Normalised text plus, for each of its characters, the index of the source character."""
    chars: list[str] = []
    origin: list[int] = []
    for index, raw in enumerate(text):
        for ch in unicodedata.normalize("NFKC", raw.translate(_TRANSLATE)).casefold():
            if ch in _MARKUP:
                continue
            if ch.isspace():
                if not chars or chars[-1] == " ":
                    continue
                ch = " "
            chars.append(ch)
            origin.append(index)
    while chars and chars[-1] == " ":
        chars.pop()
        origin.pop()
    return "".join(chars), origin


def _span(text: str, origin: list[int], start: int, end: int) -> str:
    """Source text of the normalised range ``[start, end)``, widened to whole words."""
    first, last = origin[start], origin[end - 1] + 1
    while first > 0 and text[first - 1].isalnum() and text[first].isalnum():
        first -= 1
    while last < len(text) and text[last].isalnum() and text[last - 1].isalnum():
        last += 1
    return " ".join(text[first:last].split())  # verbatim up to whitespace, as before


def locate_quote(quote: str, description: str, min_similarity: float, max_length: int) -> str | None:
    """The span of ``description`` that ``quote`` refers to, or ``None`` (see module docstring)."""
    target, origin = normalise(description)
    wanted, _ = normalise(quote)
    if not wanted or not target:
        return None

    # 1. verbatim up to normalisation
    position = target.find(wanted)
    if position >= 0:
        return _span(description, origin, position, position + len(wanted))

    # 2. shortened with an ellipsis: all fragments in order
    if "..." in wanted:
        fragments = [f for f in _ELLIPSIS.split(wanted) if f.strip()]
        if fragments and all(len(f) >= _MIN_FRAGMENT for f in fragments):
            found: list[tuple[int, int]] = []
            cursor = 0
            for fragment in fragments:
                hit = target.find(fragment, cursor)
                if hit < 0:
                    break
                found.append((hit, hit + len(fragment)))
                cursor = hit + len(fragment)
            else:
                whole = _span(description, origin, found[0][0], found[-1][1])
                if len(whole) <= max_length:
                    return whole
                start, end = max(found, key=lambda r: r[1] - r[0])
                return _span(description, origin, start, end)

    # 3. near-verbatim: compare windows of the quote's length around the longest common block
    matcher = SequenceMatcher(None, wanted, target, autojunk=False)
    best_ratio, best = 0.0, (0, 0)
    blocks = sorted(
        (b for b in matcher.get_matching_blocks() if b.size >= _MIN_FRAGMENT), key=lambda b: -b.size
    )
    for block in blocks[:_MAX_ANCHORS]:
        anchor = block.b - block.a
        for shift in (-8, -4, 0, 4, 8):
            start = max(0, anchor + shift)
            end = min(len(target), start + len(wanted))
            ratio = SequenceMatcher(None, wanted, target[start:end], autojunk=False).ratio()
            if ratio > best_ratio:
                best_ratio, best = ratio, (start, end)
    if best_ratio >= min_similarity and best[1] > best[0]:
        return _span(description, origin, *best)
    return None
