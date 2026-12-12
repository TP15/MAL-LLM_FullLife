"""Time from "ready for gate" to the gate decision (UI spec §12, D-054)."""

from __future__ import annotations

from datetime import timedelta

import pytest

from mal_copilot.lco.models import StageId
from mal_copilot.lco.timing import gate_timings, gate_timings_csv
from tests.unit.helpers import approve, make_ready


@pytest.mark.usefixtures("dummy_adapters")
def test_time_is_measured_from_the_last_passing_validation(repo, blobs, settings, run_id) -> None:
    make_ready(repo, blobs, run_id, StageId.DSL, ["A"])
    make_ready(repo, blobs, run_id, StageId.DSL, ["A", "B"])  # an edit restarts the clock
    approve(repo, blobs, settings, run_id, StageId.DSL)
    lco = repo.get_run(run_id)
    passed = max(lco.artifacts, key=lambda a: a.version)
    assert passed.validation is not None
    event = lco.gate_events[0].model_copy(
        update={"timestamp": passed.validation.checked_at + timedelta(seconds=95)}
    )
    lco = lco.model_copy(update={"gate_events": [event]})

    [row] = gate_timings(lco)
    assert (row.stage, row.action, row.seconds) == (StageId.DSL, "approve", 95.0)
    assert row.ready_at == passed.validation.checked_at
    assert gate_timings_csv(lco).splitlines()[1].endswith(",95.0")


@pytest.mark.usefixtures("dummy_adapters")
def test_no_duration_without_a_passing_artifact_before_the_event(repo, blobs, settings, run_id) -> None:
    make_ready(repo, blobs, run_id, StageId.DSL, ["A"])
    approve(repo, blobs, settings, run_id, StageId.DSL)
    lco = repo.get_run(run_id)
    passed = lco.artifacts[0].validation
    assert passed is not None
    early = lco.gate_events[0].model_copy(update={"timestamp": passed.checked_at - timedelta(seconds=1)})
    [row] = gate_timings(lco.model_copy(update={"gate_events": [early]}))
    assert row.ready_at is None and row.seconds is None
