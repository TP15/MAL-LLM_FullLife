"""Export of an experiment as a zip archive (FR-28): the archive for the paper."""

from __future__ import annotations

import csv
import io
import json
import zipfile
from typing import IO, TYPE_CHECKING

from mal_copilot.evaluation.judges import agreement
from mal_copilot.evaluation.scoring import current_records, judge_status
from mal_copilot.lco.export import export_run

if TYPE_CHECKING:
    from mal_copilot.evaluation.experiments import ExperimentEngine
    from mal_copilot.evaluation.tables import TableId

FIXED_DATE = (2026, 1, 1, 0, 0, 0)  # zip entries get a fixed timestamp: same content -> same bytes


def scorer_csv(records: list, scorer: str) -> str:
    rows = [r for r in records if r.scorer == scorer]
    keys = sorted({k for r in rows for k in r.values})
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(["unit_id", "case_id", "condition_id", "repetition", "artefact", "judge", "error", *keys])
    for r in sorted(rows, key=lambda r: (r.unit_id, r.judge or "")):
        writer.writerow(
            [
                r.unit_id,
                r.case_id,
                r.condition_id,
                r.repetition,
                r.artefact,
                r.judge or "",
                r.error or "",
                *(("" if r.values.get(k) is None else r.values.get(k)) for k in keys),
            ]
        )
    return buf.getvalue()


def tables_for(cases: list[str], perturbation: str | None = None) -> list[TableId]:
    """Paper tables an experiment contributes to: A (case R), B (cases T1-T5), C and P (cases L1-L3), D (cases
    L1-L3 with a gate override, B-OVR)."""
    out: list[TableId] = []
    if "R" in cases:
        out.append("A")
    if any(c.startswith("T") for c in cases):
        out.append("B")
    if any(c.startswith("L") for c in cases):
        out += ["D"] if perturbation else ["C", "P"]
    return out


def export_experiment(engine: ExperimentEngine, experiment_id: str) -> bytes:
    buf = io.BytesIO()
    write_experiment_zip(engine, experiment_id, buf)
    return buf.getvalue()


def write_experiment_zip(engine: ExperimentEngine, experiment_id: str, out: IO[bytes]) -> None:
    """Write the export archive to ``out`` (a file, so a large archive is not held in memory, D-083)."""
    doc = engine.get(experiment_id)
    records = current_records(engine, experiment_id)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:

        def put(name: str, data: str | bytes) -> None:
            z.writestr(zipfile.ZipInfo(f"{experiment_id}/{name}", FIXED_DATE), data)

        put("experiment.json", doc.model_dump_json(indent=1))
        put("manifest.json", doc.manifest.model_dump_json(indent=1))
        for r in records:
            put(f"scores/{r.record_id}.json", r.model_dump_json(indent=1))
        for scorer in sorted({r.scorer for r in records}):
            put(f"csv/{scorer}.csv", scorer_csv(records, scorer))
        put("agreement.json", json.dumps(agreement(records), indent=1, sort_keys=True))
        status = judge_status(records, doc.manifest.spec.judges)
        put("judge_status.json", json.dumps(status, indent=1, sort_keys=True))
        # Paper tables with the ER 2025 reference rows (FR-5, FR-30, D-067) and the reference itself.
        from mal_copilot.evaluation.tables import build_table

        for table in tables_for(doc.manifest.spec.cases, doc.manifest.spec.perturbation):
            t = build_table(engine, table, experiment_id)
            for fmt in ("csv", "md", "tex"):
                put(f"tables/{table}.{fmt}", t.render(fmt))
        if any(c == "R" or c.startswith("T") for c in doc.manifest.spec.cases):
            put("er2025_reference.json", json.dumps(engine.cases.er2025(), indent=1, sort_keys=True))
        for u in doc.units:
            safe = u.unit_id.replace("|", "__").replace("/", "_").replace(":", "_")
            if u.run_id and not u.source_run_id:
                put(
                    f"runs/{safe}.json",
                    json.dumps(export_run(engine.repo, engine.blobs, u.run_id), sort_keys=True),
                )
            if u.recording_uri and u.recording_sha256:
                put(f"recordings/{safe}.json", engine.blobs.get(u.recording_uri, u.recording_sha256))
        answers = {a["sha256"]: a["uri"] for r in records for a in r.raw_answers}
        for sha, uri in sorted(answers.items()):
            put(f"judge_answers/{sha}.json", engine.blobs.get(uri, sha))
