"""Simulation job: run a simulation from blob references (WP5 M4).

The same function runs in-process (stage-3 service, tests) and as a standalone container job
(``Dockerfile.simjob``; on Google Cloud as a Cloud Run Job). Inputs are content-addressed blob
references, so a job can be re-executed later and must produce byte-identical results::

    python -m mal_copilot.stages.stage3_sim.job \\
        --run-id <run> --language <uri>#<sha256> --instance <uri>#<sha256> --config <uri>#<sha256>

The job writes ``sim_results`` and ``metrics`` blobs and prints their references as JSON.
"""

from __future__ import annotations

import argparse
import json
import math
from typing import Any

from mal_copilot.lco.models import StageId
from mal_copilot.stages.common.language import LanguageView
from mal_copilot.stages.stage2_instance.convert import from_toolbox_dict
from mal_copilot.stages.stage3_sim.config_schema import SimulationConfig
from mal_copilot.stages.stage3_sim.engine import ENGINE_VERSION, run_all
from mal_copilot.stages.stage3_sim.metrics import aggregate
from mal_copilot.storage.base import BlobStore


def execute(language_src: str, instance_json: str, config_json: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """Run all variants; return ``(raw_results, metrics)`` as JSON-serialisable dicts."""
    view = LanguageView.from_source(language_src)
    spec = from_toolbox_dict(json.loads(instance_json), view)
    config = SimulationConfig.model_validate_json(config_json)
    results = run_all(view, spec, config)
    raw = {
        "engine": ENGINE_VERSION,
        "seed": config.monte_carlo.seed,
        "iterations": config.monte_carlo.iterations,
        "variants": {
            name: [
                {t: (None if math.isinf(v) else round(v, 6)) for t, v in it.times.items()}
                for it in res.iterations
            ]
            for name, res in results.items()
        },
    }
    metrics = aggregate(results, config.monte_carlo.time_horizon)
    metrics["engine"] = ENGINE_VERSION
    return raw, metrics


def _ref(value: str) -> tuple[str, str]:
    uri, sha = value.rsplit("#", 1)
    return uri, sha


def main(argv: list[str] | None = None, blobs: BlobStore | None = None) -> dict[str, Any]:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--run-id", required=True)
    for name in ("language", "instance", "config"):
        parser.add_argument(f"--{name}", required=True, help="<blob uri>#<sha256>")
    args = parser.parse_args(argv)
    if blobs is None:
        from mal_copilot.config import get_settings
        from mal_copilot.storage.factory import build_storage

        _, blobs = build_storage(get_settings())
    language = blobs.get(*_ref(args.language)).decode("utf-8")
    instance = blobs.get(*_ref(args.instance)).decode("utf-8")
    config = blobs.get(*_ref(args.config)).decode("utf-8")
    raw, metrics = execute(language, instance, config)
    out = {
        "sim_results": blobs.put(
            args.run_id,
            StageId.SIMULATION,
            json.dumps(raw, sort_keys=True).encode(),
            "application/json",
            "json",
        ).model_dump(),
        "metrics": blobs.put(
            args.run_id,
            StageId.SIMULATION,
            json.dumps(metrics, sort_keys=True).encode(),
            "application/json",
            "json",
        ).model_dump(),
    }
    print(json.dumps(out, indent=2))
    return out


if __name__ == "__main__":  # pragma: no cover
    main()
