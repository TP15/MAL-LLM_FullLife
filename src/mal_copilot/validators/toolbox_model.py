"""Validator for instance models in mal-toolbox format (WP4b M1, D-028).

The stage-2 conformance checker validates the copilot's own :class:`InstanceSpec`. This module
validates *any* mal-toolbox model file (JSON or YAML) against a MAL language - hand-written models,
models exported by other MAL tools, or models of earlier runs - so that they can be analysed with
:mod:`mal_copilot.analysis`.

Why a check before mal-toolbox loads the file? mal-toolbox 2.11.0 accepts several faults without a
message and aborts at the first of the others with a bare ``KeyError`` (see
``docs/notes/maltoolbox_api.md``). The checker inspects the raw file first, reports *all* faults
with stable codes, and only then builds the toolbox ``Model`` and ``AttackGraph``:

=============================== ==================================================================
``TBX_LANGUAGE``                the language file cannot be loaded (compiler diagnostics for ``.mal``)
``TBX_PARSE``                   file is not JSON/YAML or not a mapping
``TBX_FORMAT``                  required keys missing or of the wrong kind (``metadata.name``,
                                ``assets``, per asset a non-empty ``name``, ``type``,
                                ``associated_assets``), asset key not an integer or repeated
``TBX_DUPLICATE_NAME``          two assets share a name (mal-toolbox would silently rename one,
                                which changes attack-graph full names)
``TBX_UNKNOWN_TYPE``            asset type does not exist in the language
``TBX_ABSTRACT_TYPE``           asset type is abstract (mal-toolbox does not check this)
``TBX_UNKNOWN_DEFENSE``         defense not defined for the asset's type (mal-toolbox ignores it)
``TBX_DEFENSE_VALUE``           defense value is not a probability in [0, 1]
``TBX_UNKNOWN_FIELD``           association field not defined for the asset's type
``TBX_UNKNOWN_ASSET``           association refers to an asset id that does not exist
``TBX_INCOMPATIBLE_ENDPOINT``   linked asset's type is not (a subtype of) the field's type
``TBX_MULTIPLICITY_MAX``        more linked assets than the field's upper bound
``TBX_MULTIPLICITY_MIN``        fewer linked assets than the field's lower bound (not checked by
                                mal-toolbox)
``TBX_TOOLBOX``                 mal-toolbox cannot build the model or the attack graph
=============================== ==================================================================

Warnings: ``TBX_LANGUAGE_MISMATCH`` (``metadata.langID``/``langVersion`` differ from the language),
``TBX_ISOLATED_ASSET`` (asset without associations), ``TBX_DEPRECATED_ATTACKERS`` (``attackers``
section, ignored by mal-toolbox 2.x). Locations use the qualified form ``inst:<asset name>``.

Associations are symmetric: listing ``a.field -> b`` also puts ``a`` into ``b``'s opposite field, so
multiplicities are counted over both directions (as in the conformance checker, D-021).
"""

from __future__ import annotations

import json
import tempfile
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from mal_copilot.lco.models import Diagnostic, Severity, ValidationResult
from mal_copilot.storage.base import sha256_hex
from mal_copilot.validators.malc import compile_mal
from mal_copilot.validators.maltoolbox_env import maltoolbox_modules

VERSION = "1.0"
LANGUAGE_SUFFIXES = (".mal", ".mar", ".json", ".yml", ".yaml")


def _d(
    code: str, message: str, location: str | None = None, severity: Severity = Severity.ERROR
) -> Diagnostic:
    return Diagnostic(severity=severity, code=code, message=message, location=location)


# ---- inputs ------------------------------------------------------------------------------------


def load_language(content: bytes, filename: str) -> tuple[Any | None, list[Diagnostic]]:
    """Load a MAL language as mal-toolbox ``LanguageGraph``.

    ``.mal`` sources are compiled with the stage-1 compiler wrapper (syntax check first, see
    ``docs/notes/mal_validator.md``); ``.mar`` archives and serialised language graphs
    (``.json``/``.yml``) are loaded by mal-toolbox. Returns ``(graph | None, diagnostics)``.
    """
    suffix = Path(filename).suffix.lower()
    if suffix not in LANGUAGE_SUFFIXES:
        return None, [_d("TBX_LANGUAGE", f"unsupported language file '{filename}' ({LANGUAGE_SUFFIXES})")]
    mt = maltoolbox_modules()
    if suffix == ".mal":
        spec, diagnostics = compile_mal(content.decode("utf-8"))
        return (mt.LanguageGraph(spec), []) if spec is not None else (None, diagnostics)
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / f"language{suffix}"
        path.write_bytes(content)
        try:
            return mt.LanguageGraph.load_from_file(str(path)), []
        except Exception as exc:
            return None, [_d("TBX_LANGUAGE", f"{type(exc).__name__}: {exc}")]


def parse_model(content: bytes) -> tuple[dict[str, Any] | None, list[Diagnostic]]:
    """Parse a model file. YAML is a superset of JSON, so one parser serves both formats."""
    try:
        data = yaml.safe_load(content.decode("utf-8"))
    except (UnicodeDecodeError, yaml.YAMLError) as exc:
        return None, [_d("TBX_PARSE", f"not a JSON/YAML document: {exc}")]
    if not isinstance(data, dict):
        return None, [_d("TBX_PARSE", "the model file must contain a mapping")]
    return data, []


def _asset_id(key: Any) -> int | None:
    """Asset ids are integers; JSON gives them as digit strings (``bool`` and ``1.5`` are rejected)."""
    if isinstance(key, int) and not isinstance(key, bool):
        return key
    if isinstance(key, str) and key.strip().isdigit():
        return int(key)
    return None


# ---- result ------------------------------------------------------------------------------------


@dataclass
class ToolboxModelCheck:
    """Outcome of :meth:`ToolboxModelChecker.check`: diagnostics plus the built toolbox objects."""

    diagnostics: list[Diagnostic]
    model: Any | None = None
    attack_graph: Any | None = None
    asset_names: dict[int, str] = field(default_factory=dict)

    @property
    def passed(self) -> bool:
        return not any(d.severity == Severity.ERROR for d in self.diagnostics)


# ---- checker -----------------------------------------------------------------------------------


class ToolboxModelChecker:
    """Independent, deterministic validator of a mal-toolbox model file against a language."""

    name = "toolbox-model"

    def __init__(self, language_graph: Any) -> None:
        self.lg = language_graph

    def check(self, data: dict[str, Any]) -> ToolboxModelCheck:
        found = self._metadata(data)
        raw_assets = data.get("assets")
        if not isinstance(raw_assets, dict):
            return ToolboxModelCheck(found + [_d("TBX_FORMAT", "'assets' must be a mapping id -> asset")])

        names: dict[int, str] = {}
        entries: dict[int, dict[str, Any]] = {}
        types: dict[int, Any] = {}  # asset id -> LanguageGraphAsset (only for known types)
        seen_names: dict[str, int] = {}
        seen_ids: set[int] = set()
        for key, entry in raw_assets.items():
            asset_id = _asset_id(key)
            if asset_id is None:
                found.append(_d("TBX_FORMAT", f"asset key '{key}' is not an integer id", f"assets.{key}"))
                continue
            if asset_id in seen_ids:
                found.append(
                    _d("TBX_FORMAT", f"asset key '{key}' repeats the id {asset_id}", f"assets.{key}")
                )
                continue
            seen_ids.add(asset_id)
            if not isinstance(entry, dict):
                found.append(
                    _d(
                        "TBX_FORMAT",
                        "asset given as a bare type; mal-toolbox 2.11.0 needs a mapping with 'name', 'type' "
                        "and 'associated_assets'",
                        f"assets.{key}",
                    )
                )
                continue
            missing = [k for k in ("name", "type", "associated_assets") if k not in entry]
            if missing:
                found.append(_d("TBX_FORMAT", f"asset {key} lacks {missing}", f"assets.{key}"))
            name, type_name = entry.get("name"), entry.get("type")
            if not (isinstance(name, str) and name.strip()) or not isinstance(type_name, str):
                if "name" in entry and "type" in entry:
                    found.append(
                        _d(
                            "TBX_FORMAT",
                            "'name' must be a non-empty string, 'type' a string",
                            f"assets.{key}",
                        )
                    )
                continue
            names[asset_id], entries[asset_id] = name, entry
            loc = f"inst:{name}"
            if name in seen_names:
                found.append(
                    _d(
                        "TBX_DUPLICATE_NAME",
                        f"name '{name}' is also used by asset {seen_names[name]}; mal-toolbox would "
                        "rename it silently",
                        loc,
                    )
                )
            seen_names.setdefault(name, asset_id)
            lg_asset = self.lg.assets.get(type_name)
            if lg_asset is None:
                found.append(_d("TBX_UNKNOWN_TYPE", f"type '{type_name}' is not in the language", loc))
                continue
            types[asset_id] = lg_asset
            if lg_asset.is_abstract:
                found.append(_d("TBX_ABSTRACT_TYPE", f"type '{lg_asset.name}' is abstract", loc))
            found += self._defenses(entry.get("defenses", {}), lg_asset, loc)

        members, linked = self._links(entries, names, types, found)
        found += self._multiplicities(names, types, members, linked)
        if "attackers" in data:
            found.append(
                _d(
                    "TBX_DEPRECATED_ATTACKERS",
                    "the 'attackers' section is ignored by mal-toolbox 2.x (use a simulation config)",
                    severity=Severity.WARNING,
                )
            )

        result = ToolboxModelCheck(found, asset_names=names)
        if result.passed:
            self._build(data, result)
        return result

    def validate(self, content: bytes) -> tuple[ValidationResult, ToolboxModelCheck]:
        data, diagnostics = parse_model(content)
        check = self.check(data) if data is not None else ToolboxModelCheck(diagnostics)
        result = ValidationResult.from_diagnostics(self.name, VERSION, sha256_hex(content), check.diagnostics)
        return result, check

    # ---- parts -----------------------------------------------------------------------------

    def _metadata(self, data: dict[str, Any]) -> list[Diagnostic]:
        metadata = data.get("metadata")
        if not isinstance(metadata, dict) or "name" not in metadata:
            return [_d("TBX_FORMAT", "'metadata.name' is required", "metadata")]
        expected = self.lg.metadata or {}
        found = []
        for key, lang_key in (("langID", "id"), ("langVersion", "version")):
            if key in metadata and lang_key in expected and str(metadata[key]) != str(expected[lang_key]):
                found.append(
                    _d(
                        "TBX_LANGUAGE_MISMATCH",
                        f"model was written for {key} '{metadata[key]}', language has '{expected[lang_key]}'",
                        "metadata",
                        Severity.WARNING,
                    )
                )
        return found

    @staticmethod
    def _defenses(defenses: Any, lg_asset: Any, loc: str) -> list[Diagnostic]:
        if not isinstance(defenses, dict):
            return [_d("TBX_FORMAT", "'defenses' must be a mapping defense -> probability", loc)]
        found = []
        own = {n for n, s in lg_asset.attack_steps.items() if s.type == "defense"}
        for name, value in defenses.items():
            if name not in own:
                found.append(
                    _d(
                        "TBX_UNKNOWN_DEFENSE",
                        f"'{name}' is not a defense of {lg_asset.name} {sorted(own)}",
                        loc,
                    )
                )
            try:
                ok = 0.0 <= float(value) <= 1.0
            except (TypeError, ValueError):
                ok = False
            if not ok:
                found.append(
                    _d("TBX_DEFENSE_VALUE", f"'{name}': {value!r} is not a probability in [0, 1]", loc)
                )
        return found

    @staticmethod
    def _links(
        entries: dict[int, dict[str, Any]],
        names: dict[int, str],
        types: dict[int, Any],
        found: list[Diagnostic],
    ) -> tuple[dict[tuple[int, str], set[int]], set[int]]:
        members: dict[tuple[int, str], set[int]] = defaultdict(set)
        linked: set[int] = set()
        for asset_id, lg_asset in types.items():
            fields = entries[asset_id].get("associated_assets", {})
            loc = f"inst:{names[asset_id]}"
            if not isinstance(fields, dict):
                found.append(_d("TBX_FORMAT", "'associated_assets' must be a mapping field -> assets", loc))
                continue
            for fieldname, targets in fields.items():
                assoc = lg_asset.associations.get(fieldname)
                if assoc is None:
                    found.append(
                        _d(
                            "TBX_UNKNOWN_FIELD",
                            f"'{fieldname}' is not a field of {lg_asset.name} "
                            f"{sorted(lg_asset.associations)}",
                            loc,
                        )
                    )
                    continue
                target_type = assoc.get_field(fieldname).asset
                reverse = assoc.get_opposite_fieldname(fieldname)
                if not isinstance(targets, (dict, list)):
                    found.append(_d("TBX_FORMAT", f"'{fieldname}' must map asset ids to names", loc))
                    continue
                for key in targets:
                    target_id = _asset_id(key)
                    if target_id is None or target_id not in names:
                        found.append(
                            _d("TBX_UNKNOWN_ASSET", f"'{fieldname}' refers to unknown id {key}", loc)
                        )
                        continue
                    if target_id not in types:  # its type is unknown - already reported
                        continue
                    if not types[target_id].is_subasset_of(target_type):
                        found.append(
                            _d(
                                "TBX_INCOMPATIBLE_ENDPOINT",
                                f"{names[target_id]} ({types[target_id].name}) cannot be in "
                                f"{lg_asset.name}.{fieldname} (expects {target_type.name})",
                                loc,
                            )
                        )
                        continue
                    members[(asset_id, fieldname)].add(target_id)
                    members[(target_id, reverse)].add(asset_id)
                    linked.update((asset_id, target_id))
        return members, linked

    @staticmethod
    def _multiplicities(
        names: dict[int, str],
        types: dict[int, Any],
        members: dict[tuple[int, str], set[int]],
        linked: set[int],
    ) -> list[Diagnostic]:
        found = []
        for asset_id, lg_asset in sorted(types.items()):
            loc = f"inst:{names[asset_id]}"
            for fieldname, assoc in sorted(lg_asset.associations.items()):
                end = assoc.get_field(fieldname)
                count = len(members.get((asset_id, fieldname), set()))
                if end.maximum is not None and count > end.maximum:
                    found.append(
                        _d(
                            "TBX_MULTIPLICITY_MAX",
                            f"{count} assets in field '{fieldname}', at most {end.maximum} allowed",
                            loc,
                        )
                    )
                if count < (end.minimum or 0):
                    found.append(
                        _d(
                            "TBX_MULTIPLICITY_MIN",
                            f"{count} assets in field '{fieldname}', at least {end.minimum} required",
                            loc,
                        )
                    )
            if asset_id not in linked:
                found.append(_d("TBX_ISOLATED_ASSET", "asset has no associations", loc, Severity.WARNING))
        return found

    def _build(self, data: dict[str, Any], result: ToolboxModelCheck) -> None:
        mt = maltoolbox_modules()
        try:
            # Model.load_from_file only dispatches on the suffix and calls _from_dict; mal-toolbox
            # has no public constructor from a dict (2.11.0).
            result.model = mt.Model._from_dict(json.loads(json.dumps(data, default=str)), self.lg)
            result.attack_graph = mt.AttackGraph(self.lg, result.model)
        except Exception as exc:  # any toolbox failure after the checks is reported, never raised
            result.diagnostics.append(_d("TBX_TOOLBOX", f"{type(exc).__name__}: {exc}"))
            result.model = result.attack_graph = None
