"""Existing MAL languages as the base of stage 1 (D-039).

A user can name an existing MAL language by its GitHub link - e.g. ``https://github.com/mal-lang/coreLang``
or ``https://github.com/mal-lang/CadsLang`` - when creating a run. The stage-1 copilot then does not
generate a language from scratch but an **extension** of that base: new assets that ``extends`` base
assets, re-declared inherited steps (``+>``) and new associations. Base elements are never
redefined.

Import (once per run, deterministic, no LLM)::

    GitHub link ─▶ resolve ref + commit ─▶ find entry file (main.mal) ─▶ follow ``include``s
        ─▶ flatten (includes inlined, defines removed) ─▶ compile (stage-1 compiler)
        ─▶ blobs: every fetched file + the flattened base ─▶ ``UserIntent.base_language``

Every generated language is one self-contained file: the extension first, then the base after
:data:`~mal_copilot.validators.malc.BASE_MARKER`. Stage 2 and 3, the handoff package and the
reference ``malc`` therefore need no include resolution.

Fetching uses ``raw.githubusercontent.com`` (file content) and, best-effort, the GitHub REST API
(default branch, commit SHA, file tree). Without the API the import still works for the
conventional layout (``main.mal`` or ``src/main/mal/main.mal``) and records the branch instead of a
commit. Only GitHub hosts are contacted. The HTTP getter is injectable, so unit tests are offline.
"""

from __future__ import annotations

import json
import posixpath
import re
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import cached_property
from typing import Any

from mal_copilot.config import Settings
from mal_copilot.errors import MalCopilotError
from mal_copilot.lco import ids
from mal_copilot.lco.models import BaseLanguageFile, BaseLanguageRef, GlossaryKind, utcnow
from mal_copilot.storage.base import BlobStore
from mal_copilot.validators.malc import compile_mal
from mal_copilot.validators.maltoolbox_env import maltoolbox_modules

#: ``get(url, headers) -> body``, ``None`` for HTTP 404; other failures raise ``BaseLanguageError``.
HttpGet = Callable[[str, dict[str, str]], bytes | None]

_OWNER_REPO = re.compile(r"^[A-Za-z0-9_.-]+$")
_DEFINE = re.compile(rb'#\s*([A-Za-z_][A-Za-z0-9_]*)\s*:\s*"([^"]*)"')
_INCLUDE = re.compile(rb'include\s+"([^"]+)"')
_SHA = re.compile(r"^[0-9a-f]{40}$")
_GITHUB_HOSTS = ("github.com", "www.github.com", "raw.githubusercontent.com")


class BaseLanguageError(MalCopilotError):
    """The base language could not be imported (link, network, layout or compile error)."""

    code = "BASE_LANGUAGE"


# ---- GitHub links --------------------------------------------------------------------------------


@dataclass(frozen=True)
class GitHubLocation:
    owner: str
    repo: str
    ref: str | None = None  # branch, tag or commit; None = default branch
    path: str | None = None  # file (``.mal``) or directory inside the repository

    @property
    def repository(self) -> str:
        return f"{self.owner}/{self.repo}"


def parse_github_url(url: str) -> GitHubLocation:
    """Parse a GitHub link to a repository, a directory (``/tree/``) or a file (``/blob/``, raw).

    Accepted: ``https://github.com/o/r``, ``…/r.git``, ``…/tree/<ref>/<dir>``, ``…/blob/<ref>/<file>.mal``,
    ``https://raw.githubusercontent.com/o/r/<ref>/<file>.mal``. A ref containing ``/`` is not
    supported in links (use a tag or commit).
    """
    parsed = urllib.parse.urlparse(url.strip())
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in ("https", "http") or host not in _GITHUB_HOSTS:
        raise BaseLanguageError(f"not a GitHub link: {url!r} (expected https://github.com/<owner>/<repo>)")
    parts = [urllib.parse.unquote(p) for p in parsed.path.split("/") if p]
    if len(parts) < 2:
        raise BaseLanguageError(f"the link names no repository: {url!r}")
    owner, repo = parts[0], parts[1].removesuffix(".git")
    if not (_OWNER_REPO.match(owner) and _OWNER_REPO.match(repo)):
        raise BaseLanguageError(f"invalid repository name in {url!r}")
    rest = parts[2:]
    if host == "raw.githubusercontent.com":
        if len(rest) < 2:
            raise BaseLanguageError(f"a raw link must name a ref and a file: {url!r}")
        return GitHubLocation(owner, repo, rest[0], "/".join(rest[1:]))
    if not rest:
        return GitHubLocation(owner, repo)
    if rest[0] in ("tree", "blob") and len(rest) >= 2:
        return GitHubLocation(owner, repo, rest[1], "/".join(rest[2:]) or None)
    raise BaseLanguageError(f"unsupported GitHub link {url!r}: link the repository, a folder or a .mal file")


# ---- fetching ------------------------------------------------------------------------------------


def urllib_get(timeout_s: int) -> HttpGet:
    """Default HTTP getter (standard library; honours ``HTTPS_PROXY``)."""

    def get(url: str, headers: dict[str, str]) -> bytes | None:
        request = urllib.request.Request(url, headers={"User-Agent": "mal-copilot", **headers})
        try:
            with urllib.request.urlopen(request, timeout=timeout_s) as response:  # noqa: S310 - https only
                body: bytes = response.read()
                return body
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return None
            raise BaseLanguageError(f"GitHub answered HTTP {exc.code} for {url}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise BaseLanguageError(f"GitHub could not be reached ({url}): {exc}") from exc

    return get


@dataclass
class FetchedLanguage:
    location: GitHubLocation
    ref: str
    commit_sha: str | None
    entry_path: str
    files: dict[str, bytes] = field(default_factory=dict)  # path -> content, in include order


class _GitHub:
    def __init__(self, location: GitHubLocation, get: HttpGet, settings: Settings) -> None:
        self.loc = location
        self.get = get
        self.settings = settings
        token = settings.github_token.get_secret_value() if settings.github_token else ""
        self.auth = {"Authorization": f"Bearer {token}"} if token else {}
        self.fetched_bytes = 0

    def api(self, path: str, accept: str = "application/vnd.github+json") -> bytes | None:
        """GitHub REST API call; ``None`` if unavailable (404, rate limit, blocked network)."""
        url = f"https://api.github.com/repos/{self.loc.repository}{path}"
        try:
            return self.get(url, {"Accept": accept, **self.auth})
        except BaseLanguageError:
            return None

    def default_branch(self) -> str | None:
        body = self.api("")
        try:
            return str(json.loads(body)["default_branch"]) if body else None
        except (ValueError, KeyError, TypeError):
            return None

    def commit_sha(self, ref: str) -> str | None:
        body = self.api(f"/commits/{urllib.parse.quote(ref, safe='')}", "application/vnd.github.sha")
        sha = body.decode("ascii", "replace").strip() if body else ""
        return sha if _SHA.match(sha) else None

    def tree(self, ref: str) -> list[str]:
        body = self.api(f"/git/trees/{urllib.parse.quote(ref, safe='')}?recursive=1")
        try:
            entries = json.loads(body)["tree"] if body else []
            return [str(e["path"]) for e in entries if e.get("type") == "blob"]
        except (ValueError, KeyError, TypeError):
            return []

    def raw(self, ref: str, path: str) -> bytes | None:
        url = (
            f"https://raw.githubusercontent.com/{self.loc.repository}/"
            f"{urllib.parse.quote(ref, safe='')}/{urllib.parse.quote(path)}"
        )
        data = self.get(url, self.auth)
        if data is not None:
            self.fetched_bytes += len(data)
            if self.fetched_bytes > self.settings.base_language_max_bytes:
                raise BaseLanguageError(
                    "the base language exceeds MALC_BASE_LANGUAGE_MAX_BYTES "
                    f"({self.settings.base_language_max_bytes})"
                )
        return data


def _entry_candidates(path: str | None) -> list[str]:
    folder = (path or "").strip("/")
    if folder.endswith(".mal"):
        return [folder]
    names = ["main.mal", "src/main/mal/main.mal"] if folder else ["src/main/mal/main.mal", "main.mal"]
    return [posixpath.join(folder, n) if folder else n for n in names]


def _find_entry(gh: _GitHub, ref: str) -> tuple[str, bytes] | None:
    for candidate in _entry_candidates(gh.loc.path):
        data = gh.raw(ref, candidate)
        if data is not None:
            return candidate, data
    if gh.loc.path and gh.loc.path.endswith(".mal"):
        return None
    folder = (gh.loc.path or "").strip("/")
    files = [p for p in gh.tree(ref) if p.endswith(".mal") and (not folder or p.startswith(folder + "/"))]
    mains = [p for p in files if posixpath.basename(p) == "main.mal"]
    choice = mains if mains else files
    if len(choice) == 1:
        data = gh.raw(ref, choice[0])
        return (choice[0], data) if data is not None else None
    if len(choice) > 1:
        raise BaseLanguageError(
            "several possible entry files, link the one to use (…/blob/<ref>/<file>.mal): "
            + ", ".join(sorted(choice)[:10])
        )
    return None


def include_paths(data: bytes) -> list[str]:
    """``include`` targets of one ``.mal`` file, in order (comments are ignored by the parser)."""
    tree = maltoolbox_modules().PARSER.parse(data)
    found = []
    for node in tree.root_node.children:
        for child in node.children:
            if child.type == "include_declaration":
                match = _INCLUDE.search(data[child.start_byte : child.end_byte])
                if match:
                    found.append(match.group(1).decode("utf-8"))
    return found


def _resolve(including: str, target: str) -> str:
    resolved = posixpath.normpath(posixpath.join(posixpath.dirname(including), target))
    if resolved.startswith("../") or resolved == ".." or resolved.startswith("/"):
        raise BaseLanguageError(f"include {target!r} in {including} points outside the repository")
    return resolved


def fetch_github(url: str, settings: Settings, get: HttpGet | None = None) -> FetchedLanguage:
    """Fetch the entry file of the language at ``url`` and every file it includes."""
    location = parse_github_url(url)
    gh = _GitHub(location, get or urllib_get(settings.base_language_timeout_s), settings)
    ref = location.ref or gh.default_branch()
    commit = gh.commit_sha(ref or "HEAD")
    attempts = [commit] if commit else ([ref] if ref else ["main", "master"])
    entry = None
    used_ref = attempts[0]
    for candidate in attempts:
        entry = _find_entry(gh, candidate)
        if entry is not None:
            used_ref = candidate
            break
    if entry is None:
        raise BaseLanguageError(
            f"no MAL entry file found in {location.repository}"
            + (f" at {location.path}" if location.path else "")
            + " (looked for main.mal and src/main/mal/main.mal); link the .mal file directly"
        )
    entry_path, data = entry
    fetched = FetchedLanguage(
        location=location,
        ref=location.ref or ref or used_ref,
        commit_sha=commit,
        entry_path=entry_path,
        files={entry_path: data},
    )
    queue = [entry_path]
    while queue:
        current = queue.pop(0)
        for target in include_paths(fetched.files[current]):
            path = _resolve(current, target)
            if path in fetched.files:
                continue
            if len(fetched.files) >= settings.base_language_max_files:
                raise BaseLanguageError(
                    f"the base language includes more than MALC_BASE_LANGUAGE_MAX_FILES "
                    f"({settings.base_language_max_files}) files"
                )
            content = gh.raw(used_ref, path)
            if content is None:
                raise BaseLanguageError(f"{current} includes {target!r}, but {path} does not exist")
            fetched.files[path] = content
            queue.append(path)
    return fetched


# ---- flattening ----------------------------------------------------------------------------------


def flatten(files: dict[str, bytes], entry: str) -> tuple[str, dict[str, str]]:
    """Inline every ``include`` (each file once) and remove the defines.

    Returns ``(flattened source, defines)``; the defines of the first file that sets a key win
    (the entry file is read first). Each inlined file starts with a ``// --- file: <path> ---``
    comment, so the provenance of every line stays visible.
    """
    defines: dict[str, str] = {}
    seen: set[str] = set()

    def emit(path: str) -> bytes:
        seen.add(path)
        data = files[path]
        tree = maltoolbox_modules().PARSER.parse(data)
        if tree.root_node.has_error:
            raise BaseLanguageError(f"{path} has syntax errors")
        out = bytearray(f"// --- file: {path} ---\n".encode())
        cursor = 0
        for node in tree.root_node.children:
            kinds = {c.type for c in node.children}
            if "define_declaration" not in kinds and "include_declaration" not in kinds:
                continue
            out += data[cursor : node.start_byte]
            cursor = node.end_byte
            text = data[node.start_byte : node.end_byte]
            if "define_declaration" in kinds:
                match = _DEFINE.search(text)
                if match:
                    defines.setdefault(match.group(1).decode(), match.group(2).decode())
                continue
            include = _INCLUDE.search(text)
            target = _resolve(path, include.group(1).decode()) if include else None
            if target is None or target in seen:
                continue
            if target not in files:
                raise BaseLanguageError(f"{path} includes {target}, which was not fetched")
            out += b"\n" + emit(target).rstrip(b"\n") + b"\n"
        out += data[cursor:]
        return bytes(out)

    text = emit(entry).decode("utf-8", errors="replace")
    text = re.sub(r"\n{3,}", "\n\n", text).strip("\n") + "\n"
    return text, defines


def compile_base(flattened: str, defines: dict[str, str]) -> dict[str, Any]:
    """Compile the flattened base with its own defines; raise ``BaseLanguageError`` if it fails."""
    head = f'#id: "{defines.get("id", "base")}"\n#version: "{defines.get("version", "0.0.0")}"\n'
    spec, diagnostics = compile_mal(head + flattened)
    if spec is None:
        detail = "; ".join(d.render() for d in diagnostics[:3])
        raise BaseLanguageError(f"the base language does not compile: {detail}")
    return spec


# ---- import into a run ---------------------------------------------------------------------------


def import_base_language(
    url: str, settings: Settings, blobs: BlobStore, run_id: str, get: HttpGet | None = None
) -> BaseLanguageRef:
    """Fetch, flatten and compile the language at ``url``; store its files as blobs of ``run_id``."""
    fetched = fetch_github(url, settings, get)
    flattened, defines = flatten(fetched.files, fetched.entry_path)
    spec = compile_base(flattened, defines)
    files = []
    for path, data in fetched.files.items():
        ref = blobs.put(run_id, None, data, "text/x-mal", "mal")
        files.append(
            BaseLanguageFile(path=path, blob_uri=ref.uri, sha256=ref.sha256, size_bytes=ref.size_bytes)
        )
    flat_ref = blobs.put(run_id, None, flattened.encode("utf-8"), "text/x-mal", "mal")
    return BaseLanguageRef(
        source_url=url.strip(),
        repository=fetched.location.repository,
        ref=fetched.ref,
        commit_sha=fetched.commit_sha,
        entry_path=fetched.entry_path,
        language_id=defines.get("id", fetched.location.repository),
        version=defines.get("version", "0.0.0"),
        files=files,
        flattened_blob_uri=flat_ref.uri,
        flattened_sha256=flat_ref.sha256,
        asset_count=len(spec["assets"]),
        association_count=len(spec["associations"]),
        imported_at=utcnow(),
    )


# ---- the base language of a run ------------------------------------------------------------------


@dataclass
class BaseLanguage:
    """A loaded base language: reference, flattened source and its compiled specification."""

    ref: BaseLanguageRef
    flattened: str

    @classmethod
    def load(cls, ref: BaseLanguageRef, blobs: BlobStore) -> BaseLanguage:
        return cls(ref, blobs.get(ref.flattened_blob_uri, ref.flattened_sha256).decode("utf-8"))

    @property
    def label(self) -> str:
        at = self.ref.commit_sha[:12] if self.ref.commit_sha else self.ref.ref
        return f"{self.ref.language_id} {self.ref.version} from github.com/{self.ref.repository}@{at}"

    @cached_property
    def spec(self) -> dict[str, Any]:
        return compile_base(self.flattened, {"id": self.ref.language_id, "version": self.ref.version})

    def elements(self) -> set[str]:
        """Qualified element names declared by the base (WP2 §5.3)."""
        result: set[str] = set()
        for asset in self.spec["assets"]:
            result.add(ids.asset_type(asset["name"]))
            for step in asset["attackSteps"]:
                make = ids.defense if step["type"] == "defense" else ids.attack_step
                result.add(make(asset["name"], step["name"]))
        result.update(ids.association(a["name"]) for a in self.spec["associations"])
        return result

    def glossary_elements(self) -> dict[str, tuple[GlossaryKind, str | None]]:
        """Base asset types that carry a description (D-039: the base is not re-described)."""
        return {
            ids.asset_type(a["name"]): ("asset_type", (a.get("meta") or {}).get("user"))
            for a in self.spec["assets"]
            if (a.get("meta") or {}).get("user")
        }

    def summary(self, max_chars: int) -> str:
        """Compact, deterministic description of what the base declares (for the stage-1 prompt)."""
        fields: dict[str, list[str]] = {}
        for a in self.spec["associations"]:
            fields.setdefault(a["leftAsset"], []).append(f"{a['rightField']}->{a['rightAsset']}")
            fields.setdefault(a["rightAsset"], []).append(f"{a['leftField']}->{a['leftAsset']}")
        lines = [
            f"{self.label}: {len(self.spec['assets'])} assets, "
            f"{len(self.spec['associations'])} associations.",
            "Per asset: the steps and defenses it DECLARES and the association fields it DECLARES; "
            "children inherit everything of their parents.",
        ]
        for asset in sorted(self.spec["assets"], key=lambda a: (a.get("category") or "", a["name"])):
            head = f"- {'abstract ' if asset.get('isAbstract') else ''}asset {asset['name']}"
            if asset.get("superAsset"):
                head += f" extends {asset['superAsset']}"
            head += f"  [category {asset.get('category')}]"
            lines.append(head)
            info = " ".join(str((asset.get("meta") or {}).get("user") or "").split())
            if info:
                lines.append(f"    about: {info[:160]}{'…' if len(info) > 160 else ''}")
            steps = [s for s in asset["attackSteps"] if s["type"] != "defense"]
            defenses = [s["name"] for s in asset["attackSteps"] if s["type"] == "defense"]
            symbol = {"or": "|", "and": "&", "exist": "E", "notExist": "!E"}
            if steps:
                rendered = (f"{symbol.get(s['type'], '?')}{s['name']}" for s in steps)
                lines.append("    steps: " + ", ".join(rendered))
            if defenses:
                lines.append("    defenses: " + ", ".join(defenses))
            if fields.get(asset["name"]):
                lines.append("    fields: " + ", ".join(sorted(fields[asset["name"]])))
        text = "\n".join(lines)
        if len(text) > max_chars:
            text = text[:max_chars].rsplit("\n", 1)[0] + (
                "\n[... summary cut at MALC_BASE_LANGUAGE_PROMPT_MAX_CHARS; further base assets exist ...]"
            )
        return text


def preview_base_language(url: str, settings: Settings, get: HttpGet | None = None) -> dict[str, Any]:
    """Fetch and compile the language at ``url`` without storing anything (UI check of a link)."""
    fetched = fetch_github(url, settings, get)
    flattened, defines = flatten(fetched.files, fetched.entry_path)
    spec = compile_base(flattened, defines)
    return {
        "repository": fetched.location.repository,
        "ref": fetched.ref,
        "commit_sha": fetched.commit_sha,
        "entry_path": fetched.entry_path,
        "files": list(fetched.files),
        "language_id": defines.get("id", fetched.location.repository),
        "version": defines.get("version", "0.0.0"),
        "assets": sorted(a["name"] for a in spec["assets"]),
        "association_count": len(spec["associations"]),
    }
