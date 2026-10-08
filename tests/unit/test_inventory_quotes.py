"""D-035: inventory quotes are located tolerantly and replaced by the description's own text."""

from __future__ import annotations

import pytest

from mal_copilot.stages.stage2_instance.quotes import locate_quote

DESCRIPTION = """# Wasserwerk Nord

Das **Büro-LAN** (10.0.1.0/24) verbindet den Finanz-PC und den PC der Betriebsleitung.
Die Engineering-Workstation „EWS-01“ ist über die Firewall FW-ITOT mit dem
Anlagennetz verbunden – dort laufen die HMIs HMI-01 und HMI-02 sowie der Historian.
Die Dosier-SPS (PLC-Dosing) steuert die Chlordosierung; eine Datendiode (Diode-01)
überträgt Messwerte in das Büro-LAN.
"""


def find(quote: str, similarity: float = 0.85) -> str | None:
    return locate_quote(quote, DESCRIPTION, similarity, 200)


@pytest.mark.parametrize(
    ("quote", "expected"),
    [
        # Markdown markup dropped, whitespace and case differ
        ("Das Büro-LAN (10.0.1.0/24) verbindet", "Das **Büro-LAN** (10.0.1.0/24) verbindet"),
        ("die engineering-workstation", "Die Engineering-Workstation"),
        # straight instead of typographic quotes, a line break inside the span
        (
            'Workstation "EWS-01" ist über die Firewall FW-ITOT mit dem Anlagennetz',
            "Workstation „EWS-01“ ist über die Firewall FW-ITOT mit dem Anlagennetz",
        ),
        # hyphen instead of an en dash
        ("verbunden - dort laufen die HMIs", "verbunden – dort laufen die HMIs"),
    ],
)
def test_normalised_matches_return_the_description_span(quote: str, expected: str) -> None:
    span = find(quote)
    assert span == expected and span in " ".join(DESCRIPTION.split())


def test_ellipsis_fragments_in_order() -> None:
    span = find("Die Dosier-SPS (PLC-Dosing) ... Chlordosierung")
    assert span == "Die Dosier-SPS (PLC-Dosing) steuert die Chlordosierung"


def test_near_verbatim_quote_is_snapped_to_the_text() -> None:
    span = find("eine Datendiode (Diode-01) überträgt die Messwerte in das Büro-LAN")
    assert span is not None and span in " ".join(DESCRIPTION.split()) and "Diode-01" in span


@pytest.mark.parametrize(
    "quote",
    [
        "A data diode transfers measurements into the office LAN",  # translated
        "Das Wasserwerk hat einen Internetzugang über LTE",  # invented
        "PC ... LAN",  # fragments too short to be meaningful
    ],
)
def test_quotes_not_in_the_description_are_rejected(quote: str) -> None:
    assert find(quote) is None


def test_similarity_one_accepts_only_normalised_matches() -> None:
    assert find("eine Datendiode (Diode-01) überträgt die Messwerte in das Büro-LAN", 1.0) is None
    assert find("eine datendiode (diode-01)", 1.0) == "eine Datendiode (Diode-01)"


def test_spans_are_widened_to_whole_words() -> None:
    assert find("diode (Diode-01)") == "Datendiode (Diode-01)"
