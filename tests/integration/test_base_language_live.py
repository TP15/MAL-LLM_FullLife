"""D-042 against the real mal-lang repositories (network: github.com / raw.githubusercontent.com).

Imports coreLang and CadsLang through their GitHub links, checks that the flattened base compiles,
and that an extension using inheritance (``extends`` + ``+>``) passes the stage-1 validator with
mal-toolbox and, if available, the reference compiler malc.
Run with ``uv run pytest -m integration tests/integration/test_base_language_live.py``.
"""

from __future__ import annotations

import os
import shutil
import stat

import pytest

from mal_copilot.config import Settings
from mal_copilot.stages.common.language import LanguageView
from mal_copilot.stages.stage1_dsl.base_language import BaseLanguage, import_base_language
from mal_copilot.stages.stage1_dsl.mal_schema import MALModel
from mal_copilot.stages.stage1_dsl.transpile import json_to_mal
from mal_copilot.storage.local import LocalBlobStore
from mal_copilot.validators.malc import MalcValidator
from tests.conftest import ROOT

pytestmark = pytest.mark.integration
BUNDLED = ROOT / "MAL-LLM Backend" / "deployment_folder" / "malc"

# An application/host type of each base and a step it declares, to extend.
CASES = {
    "https://github.com/mal-lang/coreLang": ("org.mal-lang.coreLang", "Application", "fullAccess", 19),
    "https://github.com/mal-lang/CadsLang": ("org.mal-lang.crateLang", "Application", "fullAccess", 9),
}


@pytest.fixture(scope="module")
def malc(tmp_path_factory: pytest.TempPathFactory) -> str | None:
    path = os.environ.get("MALC_MALC_PATH")
    if path:
        return path
    if not BUNDLED.exists():
        return None
    copy = tmp_path_factory.mktemp("malc") / "malc"
    shutil.copy(BUNDLED, copy)
    copy.chmod(copy.stat().st_mode | stat.S_IEXEC)
    return str(copy)


def extension(parent: str, step: str) -> MALModel:
    return MALModel.model_validate(
        {
            "language_id": "org.example.icslang",
            "version": "1.0.0",
            "categories": [
                {
                    "name": "Ics",
                    "description": "Industrial control.",
                    "assets": [
                        {
                            "name": "Plc",
                            "description": "A programmable logic controller.",
                            "extends": parent,
                            "attack_steps": [
                                {
                                    "name": step,
                                    "step_type": "or",
                                    "description": "Full access also allows to stop the process.",
                                    "reaches": ["stopProcess"],
                                    "append_reaches": True,
                                },
                                {
                                    "name": "stopProcess",
                                    "step_type": "and",
                                    "description": "The physical process stops.",
                                },
                                {
                                    "name": "safetyInterlock",
                                    "step_type": "defense",
                                    "description": "A hard-wired interlock prevents a stop.",
                                    "ttc": {"distribution": "Disabled", "parameters": []},
                                    "reaches": ["stopProcess"],
                                },
                            ],
                        }
                    ],
                }
            ],
            "associations": [],
        }
    )


@pytest.mark.parametrize("url", list(CASES))
def test_real_base_language_is_imported_and_extended(url, tmp_path, malc) -> None:
    language_id, parent, step, assets = CASES[url]
    blobs = LocalBlobStore(tmp_path)
    ref = import_base_language(url, Settings(_env_file=None), blobs, "run")  # type: ignore[call-arg]
    assert ref.language_id == language_id and ref.asset_count == assets and len(ref.files) > 2
    base = BaseLanguage.load(ref, blobs)
    source = json_to_mal(extension(parent, step), (base.label, base.flattened))
    for validator in [MalcValidator()] + ([MalcValidator(malc)] if malc else []):
        result = validator.validate(source)
        assert result.passed, [d.render() for d in result.diagnostics if d.severity == "error"]
        assert not [d for d in result.diagnostics if d.severity == "warning" and "Plc" not in d.message]
    if malc and url.endswith("CadsLang"):  # newer MAL syntax: malc 0.2.0 cannot parse the base
        codes = {d.code for d in MalcValidator(malc).validate(source).diagnostics}
        assert "MALC_BINARY_BASE_UNSUPPORTED" in codes
    view = LanguageView.from_source(source)
    assert view.is_subtype("Plc", parent) and "stopProcess" in view.types["Plc"].steps
    assert len(base.summary(60_000)) < 60_000
