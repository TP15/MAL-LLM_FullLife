"""Time from "ready for gate" to the gate decision (UI_spec §12, user study E5). Pure code, no LLM.

For every gate event the stage it was decided at is the event's ``source_stage`` (send-back from a later
stage, D-040) or else its ``stage``. That stage became *ready for gate* when the last artifact of the stage
passed its validator before the event (``ValidationResult.checked_at``). A human edit or a regeneration
produces a new validated artifact and therefore restarts the clock: the measure is the time the supervisor
spent on the version that was finally decided on. Events without a passing artifact before them (e.g. a
reopen of a stage that never validated) have no ready time and no duration.

All values come from timestamps the LCO records anyway, so the measure needs no client instrumentation and
can be recomputed from any exported run.
"""

from __future__ import annotations

import csv
import io
from datetime import datetime

from pydantic import BaseModel

from mal_copilot.lco.models import LifecycleContext, StageId


class GateTiming(BaseModel):
    event_id: str
    stage: StageId  # the stage whose gate made the decision
    action: str
    actor: str
    ready_at: datetime | None
    decided_at: datetime
    seconds: float | None


def gate_timings(lco: LifecycleContext) -> list[GateTiming]:
    rows: list[GateTiming] = []
    for event in lco.gate_events:
        stage = event.source_stage or event.stage
        ready = [
            a.validation.checked_at
            for a in lco.artifacts
            if a.stage == stage
            and a.validation is not None
            and a.validation.passed
            and a.validation.checked_at <= event.timestamp
        ]
        ready_at = max(ready) if ready else None
        rows.append(
            GateTiming(
                event_id=event.event_id,
                stage=stage,
                action=event.action.value,
                actor=event.actor,
                ready_at=ready_at,
                decided_at=event.timestamp,
                seconds=round((event.timestamp - ready_at).total_seconds(), 1) if ready_at else None,
            )
        )
    return rows


def gate_timings_csv(lco: LifecycleContext) -> str:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["event_id", "stage", "action", "actor", "ready_at", "decided_at", "seconds"])
    for t in gate_timings(lco):
        writer.writerow(
            [
                t.event_id,
                t.stage.value,
                t.action,
                t.actor,
                t.ready_at.isoformat() if t.ready_at else "",
                t.decided_at.isoformat(),
                "" if t.seconds is None else t.seconds,
            ]
        )
    return out.getvalue()
