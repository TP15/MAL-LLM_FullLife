"""D-042: an existing MAL language (GitHub link) as the base of stage 1 - offline tests.

GitHub is replaced by an in-memory getter serving ``tests/unit/fixtures/base_language`` (the layout
of mal-lang/coreLang: ``src/main/mal/main.mal`` with nested includes).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mal_copilot.lco.export import export_run, import_run
from mal_copilot.lco.models import Severity, StageId, StageStatus
from mal_copilot.stages.stage1_dsl import base_language as bl
from mal_copilot.stages.stage1_dsl.adapter import DslAdapter
from mal_copilot.stages.stage1_dsl.base_language import (
    BaseLanguageError,
    fetch_github,
    flatten,
    parse_github_url,
)
from mal_copilot.stages.stage1_dsl.service import Stage1Service
from mal_copilot.storage.local import LocalBlobStore, MemoryDocumentStore
from mal_copilot.storage.repository import LCORepository
from mal_copilot.validators.malc import BASE_MARKER, MalcValidator, split_base

FIXTURE = Path(__file__).parent / "fixtures" / "base_language"
SHA = "0123456789abcdef0123456789abcdef01234567"
URL = "https://github.com/example/minilang"


class FakeGitHub:
    """Serves the fixture repository at ``refs``; the REST API can be switched off."""

    def __init__(self, api: bool = True, refs: tuple[str, ...] = ("master", SHA)) -> None:
        self.api, self.refs, self.requested = api, refs, []

    def __call__(self, url: str, headers: dict[str, str]) -> bytes | None:
        self.requested.append(url)
        if url.startswith("https://api.github.com/"):
            if not self.api:
                raise BaseLanguageError("HTTP 403")
            if url.endswith("/repos/example/minilang"):
                return json.dumps({"default_branch": "master"}).encode()
            if "/commits/" in url:
                return SHA.encode()
            if "/git/trees/" in url:
                paths = [str(p.relative_to(FIXTURE)) for p in FIXTURE.rglob("*.mal")]
                return json.dumps({"tree": [{"path": p, "type": "blob"} for p in paths]}).encode()
            return None
        prefix = "https://raw.githubusercontent.com/example/minilang/"
        assert url.startswith(prefix), url
        ref, path = url[len(prefix) :].split("/", 1)
        file = FIXTURE / path
        return file.read_bytes() if ref in self.refs and file.is_file() else None


# ---- links ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://github.com/mal-lang/coreLang", ("mal-lang", "coreLang", None, None)),
        ("https://github.com/mal-lang/CadsLang.git", ("mal-lang", "CadsLang", None, None)),
        (
            "https://github.com/mal-lang/coreLang/tree/v1.0.0/src/main/mal",
            ("mal-lang", "coreLang", "v1.0.0", "src/main/mal"),
        ),
        ("https://github.com/o/r/blob/main/lang/main.mal", ("o", "r", "main", "lang/main.mal")),
        ("https://raw.githubusercontent.com/o/r/abc/x.mal", ("o", "r", "abc", "x.mal")),
    ],
)
def test_github_links_are_parsed(url: str, expected: tuple) -> None:
    loc = parse_github_url(url)
    assert (loc.owner, loc.repo, loc.ref, loc.path) == expected


@pytest.mark.parametrize(
    "url",
    [
        "https://gitlab.com/o/r",
        "file:///etc/passwd",
        "https://github.com/mal-lang",
        "https://github.com/o/r/issues",
    ],
)
def test_other_links_are_rejected(url: str) -> None:
    with pytest.raises(BaseLanguageError):
        parse_github_url(url)


# ---- fetching and flattening ---------------------------------------------------------------------


def test_fetch_pins_the_commit_and_follows_includes(settings) -> None:
    github = FakeGitHub()
    fetched = fetch_github(URL, settings, github)
    assert (fetched.ref, fetched.commit_sha, fetched.entry_path) == ("master", SHA, "src/main/mal/main.mal")
    assert list(fetched.files) == [
        "src/main/mal/main.mal",
        "src/main/mal/minilang.mal",
        "src/main/mal/System.mal",
        "src/main/mal/parts/Network.mal",
    ]  # the commented-out include is not followed, ../System.mal is fetched once
    raw = [u for u in github.requested if "raw.githubusercontent" in u]
    assert raw and all(f"/{SHA}/" in u for u in raw)


def test_fetch_without_the_api_tries_main_then_master(settings) -> None:
    fetched = fetch_github(URL, settings, FakeGitHub(api=False, refs=("master",)))
    assert fetched.ref == "master" and fetched.commit_sha is None and len(fetched.files) == 4


def test_fetch_reports_a_missing_entry_file(settings) -> None:
    with pytest.raises(BaseLanguageError, match="no MAL entry file"):
        fetch_github(URL + "/tree/master/docs", settings, FakeGitHub(api=False))


def test_fetch_respects_the_file_limit(settings) -> None:
    with pytest.raises(BaseLanguageError, match="MAX_FILES"):
        fetch_github(URL, settings.model_copy(update={"base_language_max_files": 2}), FakeGitHub())


def test_flatten_inlines_each_file_once_and_drops_defines(settings) -> None:
    fetched = fetch_github(URL, settings, FakeGitHub())
    text, defines = flatten(fetched.files, fetched.entry_path)
    assert defines == {"id": "org.example.minilang", "version": "2.1.0"}
    assert not re.search(r"^\s*#(id|version)", text, re.MULTILINE)
    assert re.findall(r'include "[^"]+"', text) == ['include "Missing.mal"']  # only the commented one
    assert text.count("asset Machine") == 1 and "// --- file: src/main/mal/parts/Network.mal ---" in text
    spec = bl.compile_base(text, defines)
    assert {a["name"] for a in spec["assets"]} == {"Machine", "Host", "Network"}


def test_include_outside_the_repository_is_rejected() -> None:
    with pytest.raises(BaseLanguageError, match="outside the repository"):
        flatten({"main.mal": b'include "../secret.mal"\n'}, "main.mal")


def test_a_base_that_does_not_compile_is_rejected() -> None:
    files = {"main.mal": b'#id: "x"\n#version: "1.0.0"\ncategory C { asset A extends Missing { | a } }\n'}
    text, defines = flatten(files, "main.mal")
    with pytest.raises(BaseLanguageError, match="does not compile"):
        bl.compile_base(text, defines)


# ---- stage 1 on a base language ------------------------------------------------------------------

EXTENSION = {
    "language_id": "org.example.icslang",
    "version": "1.0.0",
    "categories": [
        {
            "name": "Ics",
            "description": "Industrial control systems.",
            "assets": [
                {
                    "name": "Plc",
                    "description": "A programmable logic controller.",
                    "is_abstract": False,
                    "extends": "Host",
                    "attack_steps": [
                        {
                            "name": "compromise",
                            "step_type": "or",
                            "description": "Compromise also allows to stop the process.",
                            "ttc": None,
                            "reaches": ["stopProcess"],
                            "append_reaches": True,
                        },
                        {
                            "name": "stopProcess",
                            "step_type": "or",
                            "description": "The physical process stops.",
                            "ttc": {"distribution": "HardAndUncertain", "parameters": []},
                            "reaches": [],
                        },
                    ],
                }
            ],
        }
    ],
    "associations": [
        {
            "name": "FieldBus",
            "description": "A PLC is wired to a network segment.",
            "left_asset": "Network",
            "left_field": "fieldNetworks",
            "left_multiplicity": "*",
            "right_asset": "Plc",
            "right_field": "plcs",
            "right_multiplicity": "*",
        }
    ],
}
RATIONALE = {
    "decisions": [
        {"summary": "PLC as a Host", "rationale": "r", "assumptions": [], "elements": ["Plc", "Machine"]}
    ],
    "open_questions": [],
}


def service_with_base(repo, blobs, fake, settings) -> tuple[Stage1Service, str]:
    service = Stage1Service(repo, blobs, fake, settings)
    run_id = service.create_run("PLC scenario", base_language_url=URL, http_get=FakeGitHub())
    return service, run_id


def test_run_records_the_base_language(repo, blobs, fake, settings) -> None:
    _, run_id = service_with_base(repo, blobs, fake, settings)
    base = repo.get_run(run_id).user_intent.base_language
    assert base is not None
    assert (base.repository, base.commit_sha, base.language_id, base.version) == (
        "example/minilang",
        SHA,
        "org.example.minilang",
        "2.1.0",
    )
    assert (base.asset_count, base.association_count, len(base.files)) == (3, 1, 4)
    assert blobs.get(base.files[0].blob_uri, base.files[0].sha256).startswith(b"// Small")


def test_generation_extends_the_base(repo, blobs, fake, settings) -> None:
    service, run_id = service_with_base(repo, blobs, fake, settings)
    fake.script = [EXTENSION, RATIONALE]
    result = service.generate("PLC scenario", run_id=run_id)
    assert result.passed, [d.render() for d in result.diagnostics]

    source = service.current_source(run_id) or ""
    extension, base = split_base(source)
    assert base is not None and base.startswith(BASE_MARKER) and "org.example.minilang 2.1.0" in base
    assert extension.startswith('#id: "org.example.icslang"') and "asset Plc extends Host" in extension
    assert "+> stopProcess" in extension and "asset Machine" not in extension

    system = fake.calls[0].system
    assert "BASE LANGUAGE SUMMARY" in system and "asset Host extends Machine" in system
    # decisions may reference base elements (Machine), they exist upstream
    assert repo.get_run(run_id).decision("D-001").affected_elements == ["Machine", "Plc"]


def test_base_warnings_are_not_the_extensions_warnings(repo, blobs, fake, settings) -> None:
    service, run_id = service_with_base(repo, blobs, fake, settings)
    fake.script = [EXTENSION, RATIONALE]
    service.generate("PLC scenario", run_id=run_id)
    result = MalcValidator().validate(service.current_source(run_id) or "")
    codes = [d.code for d in result.diagnostics]
    # Network.#segmented guards an OR step in the base: counted, not shown as a warning
    assert "MAL_DEFENSE_GUARDS_OR_STEP" not in codes
    info = [d for d in result.diagnostics if d.code == "BASE_LANGUAGE_WARNINGS"]
    assert info and info[0].severity == Severity.INFO


def test_redefining_a_base_asset_fails_validation(repo, blobs, fake, settings) -> None:
    service, run_id = service_with_base(repo, blobs, fake, settings)
    clash = json.loads(json.dumps(EXTENSION))
    clash["categories"][0]["assets"][0]["name"] = "Host"
    clash["associations"][0]["right_asset"] = "Host"
    fake.script = [clash] * 4 + [EXTENSION]
    result = service.generate("PLC scenario", run_id=run_id)
    assert not result.passed and any(d.severity == Severity.ERROR for d in result.diagnostics)


def test_approval_glossary_and_handoff_include_the_base(repo, blobs, fake, settings) -> None:
    service, run_id = service_with_base(repo, blobs, fake, settings)
    fake.script = [
        EXTENSION,
        RATIONALE,
        {
            "intent_summary": "ok",
            "key_decision_ids": ["D-001"],
            "open_question_ids": [],
            "glossary_elements": [],
        },
    ]
    service.generate("PLC scenario", run_id=run_id)
    service.approve(run_id, "analyst")
    lco = repo.get_run(run_id)
    assert lco.status(StageId.DSL) == StageStatus.APPROVED
    glossary = {g.element: g.definition for g in lco.glossary_for(StageId.DSL)}
    assert glossary["Machine"] == "A computer that runs software." and "Plc" in glossary
    assert "Machine.connect" not in glossary  # the base is not re-described

    source = (service.current_source(run_id) or "").encode()
    elements = DslAdapter().elements(source)
    assert {"Plc", "Host", "Network.access", "assoc:FieldBus", "assoc:NetworkAccess"} <= elements
    tier0 = DslAdapter().render_tier0(source)
    assert "asset Plc extends Host" in tier0 and "// asset Host extends Machine: |compromise" in tier0
    assert 'user info: "A physical server."' not in tier0  # base shown as a summary


def test_export_round_trip_keeps_the_base_language(repo, blobs, fake, settings, tmp_path) -> None:
    _, run_id = service_with_base(repo, blobs, fake, settings)
    data = export_run(repo, blobs, run_id)
    base = repo.get_run(run_id).user_intent.base_language
    assert base is not None and base.flattened_sha256 in data["blobs"]
    target_repo, target_blobs = LCORepository(MemoryDocumentStore()), LocalBlobStore(tmp_path / "other")
    import_run(target_repo, target_blobs, data)
    imported = target_repo.get_run(run_id).user_intent.base_language
    assert imported is not None
    assert target_blobs.get(imported.flattened_blob_uri, imported.flattened_sha256)
    again = export_run(target_repo, target_blobs, run_id)
    assert again["blobs"] == data["blobs"]
    assert again["lco"]["user_intent"]["base_language"]["files"][0]["sha256"] == base.files[0].sha256


def test_runs_without_a_base_are_unchanged(repo, blobs, fake, settings) -> None:
    service = Stage1Service(repo, blobs, fake, settings)
    run_id = service.create_run("x")
    assert repo.get_run(run_id).user_intent.base_language is None
    assert service.base_language(run_id) is None
    assert "BASE LANGUAGE" not in service.system_prompt(run_id)


# ---- API -----------------------------------------------------------------------------------------


def test_api_creates_a_run_on_a_base_and_previews_links(tmp_path, monkeypatch) -> None:
    from mal_copilot.api.app import create_app
    from mal_copilot.pipeline import build_copilots
    from tests.unit.test_e2e_and_api import demo_settings

    monkeypatch.setattr(bl, "urllib_get", lambda timeout_s: FakeGitHub())
    copilots = build_copilots(demo_settings(tmp_path))
    client = TestClient(create_app(lambda: copilots))

    preview = client.post("/v1/base-languages/preview", json={"url": URL}).json()
    assert preview["language_id"] == "org.example.minilang" and preview["assets"] == [
        "Host",
        "Machine",
        "Network",
    ]

    run_id = client.post("/v1/runs", data={"prompt": "PLC", "base_language_url": URL}).json()["run_id"]
    run = client.get(f"/v1/runs/{run_id}").json()
    assert run["user_intent"]["base_language"]["repository"] == "example/minilang"

    bad = client.post("/v1/runs", data={"prompt": "PLC", "base_language_url": "https://gitlab.com/o/r"})
    assert bad.status_code == 422 and bad.json()["code"] == "BASE_LANGUAGE"


def test_malc_errors_inside_the_base_only_skip_the_reference_compiler() -> None:
    from mal_copilot.lco.models import Diagnostic
    from mal_copilot.validators.malc import _malc_on_base

    source = "a\nb\n" + BASE_MARKER + " x =====\nc\n"
    in_base = Diagnostic(severity=Severity.ERROR, code="MALC_BINARY", message="parser: x", location="line 4")
    in_extension = in_base.model_copy(update={"location": "line 2"})
    assert [d.code for d in _malc_on_base(source, [in_base])] == ["MALC_BINARY_BASE_UNSUPPORTED"]
    assert _malc_on_base(source, [in_base, in_extension]) == [in_base, in_extension]
    assert _malc_on_base("a\n", [in_base]) == [in_base]


def test_a_branch_keeps_the_base_language(repo, blobs, fake, settings) -> None:
    from mal_copilot.lco.branch import branch_run

    service, run_id = service_with_base(repo, blobs, fake, settings)
    fake.script = [EXTENSION, RATIONALE]
    service.generate("PLC scenario", run_id=run_id)
    branch = branch_run(repo, blobs, run_id, StageId.DSL, "analyst", "try another extension")
    base = repo.get_run(branch).user_intent.base_language
    assert (
        base is not None
        and base.flattened_sha256 == repo.get_run(run_id).user_intent.base_language.flattened_sha256
    )
    assert service.base_language(branch) is not None and BASE_MARKER in service.render(
        branch, service.current_model(branch)
    )
