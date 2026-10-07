"""Stage-2 validator: conformance of an instance model to the approved language (WP4 M4).

Independent and deterministic. Error codes (stable, used in tests and in the paper):

======================== ==============================================================
``CONF_INVALID_ID``       asset ID is not a slug (``[a-z0-9][a-z0-9_-]*``)
``CONF_DUPLICATE_ID``     two assets share an ID
``CONF_UNKNOWN_TYPE``     asset type does not exist in the language
``CONF_ABSTRACT_TYPE``    asset type is abstract and cannot be instantiated
``CONF_UNKNOWN_DEFENSE``  defense not defined for the asset's type (incl. inherited)
``CONF_UNKNOWN_ASSET``    link refers to an asset ID that does not exist
``CONF_UNKNOWN_FIELD``    association field not defined for the source asset's type
``CONF_INCOMPATIBLE_ENDPOINT`` target asset's type is not (a subtype of) the field's type
``CONF_MULTIPLICITY_MAX`` more linked assets than the field's upper bound
``CONF_MULTIPLICITY_MIN`` fewer linked assets than the field's lower bound
``CONF_TOOLBOX``          the model cannot be built in mal-toolbox or no attack graph results
``COVERAGE_UNMAPPED``     an inventory component is neither mapped to an asset nor a gap
======================== ==============================================================

Warnings: ``CONF_ISOLATED_ASSET`` (asset without links), ``COVERAGE_UNKNOWN_COMPONENT`` (asset or gap
refers to a component that is not in the inventory).

Links are symmetric: ``a --hosts--> b`` also puts ``a`` into ``b``'s reverse field. Multiplicities
are therefore counted over both directions.
"""

from __future__ import annotations

import re
from collections import defaultdict

from mal_copilot.lco.models import Diagnostic, Severity, ValidationResult
from mal_copilot.stages.common.language import LanguageView
from mal_copilot.stages.stage2_instance.models import SLUG, GapReport, InstanceSpec
from mal_copilot.storage.base import sha256_hex

VERSION = "1.0"


def _d(
    code: str, message: str, location: str | None = None, severity: Severity = Severity.ERROR
) -> Diagnostic:
    return Diagnostic(severity=severity, code=code, message=message, location=location)


class ConformanceChecker:
    name = "conformance"

    def __init__(self, view: LanguageView) -> None:
        self.view = view

    def check(self, spec: InstanceSpec, gap_report: GapReport | None = None) -> list[Diagnostic]:
        view, found = self.view, []
        types: dict[str, str] = {}
        for i, asset in enumerate(spec.assets):
            loc = f"inst:{asset.id}"
            if not re.match(SLUG, asset.id):
                found.append(_d("CONF_INVALID_ID", f"'{asset.id}' is not a valid slug", f"assets[{i}].id"))
            if asset.id in types:
                found.append(_d("CONF_DUPLICATE_ID", f"duplicate asset id '{asset.id}'", loc))
                continue
            type_view = view.types.get(asset.type)
            if type_view is None:
                found.append(_d("CONF_UNKNOWN_TYPE", f"type '{asset.type}' is not in the language", loc))
                continue
            if type_view.is_abstract:
                found.append(_d("CONF_ABSTRACT_TYPE", f"type '{asset.type}' is abstract", loc))
            types[asset.id] = asset.type
            for defense in asset.defenses:
                if defense.name not in type_view.defenses:
                    found.append(
                        _d("CONF_UNKNOWN_DEFENSE", f"'{defense.name}' is not a defense of {asset.type}", loc)
                    )

        members: dict[tuple[str, str], set[str]] = defaultdict(set)
        linked: set[str] = set()
        for i, link in enumerate(spec.links):
            loc = f"links[{i}]"
            missing = [x for x in (link.source_id, link.target_id) if x not in types]
            if missing:
                found.append(_d("CONF_UNKNOWN_ASSET", f"link refers to unknown asset(s) {missing}", loc))
                continue
            source_type = view.types[types[link.source_id]]
            field = source_type.fields.get(link.field)
            if field is None:
                found.append(
                    _d("CONF_UNKNOWN_FIELD", f"'{link.field}' is not a field of {source_type.name}", loc)
                )
                continue
            if not view.is_subtype(types[link.target_id], field.target_type):
                found.append(
                    _d(
                        "CONF_INCOMPATIBLE_ENDPOINT",
                        f"{link.target_id} ({types[link.target_id]}) cannot be in "
                        f"{source_type.name}.{link.field} (expects {field.target_type})",
                        loc,
                    )
                )
                continue
            members[(link.source_id, link.field)].add(link.target_id)
            members[(link.target_id, field.reverse)].add(link.source_id)
            linked.update((link.source_id, link.target_id))

        for asset_id, type_name in sorted(types.items()):
            for field in view.types[type_name].fields.values():
                count = len(members.get((asset_id, field.name), set()))
                if field.maximum is not None and count > field.maximum:
                    found.append(
                        _d(
                            "CONF_MULTIPLICITY_MAX",
                            f"{count} assets in field '{field.name}', at most {field.maximum} allowed",
                            f"inst:{asset_id}",
                        )
                    )
                if count < field.minimum:
                    found.append(
                        _d(
                            "CONF_MULTIPLICITY_MIN",
                            f"{count} assets in field '{field.name}', at least {field.minimum} required",
                            f"inst:{asset_id}",
                        )
                    )
            if asset_id not in linked:
                found.append(
                    _d("CONF_ISOLATED_ASSET", "asset has no links", f"inst:{asset_id}", Severity.WARNING)
                )

        if gap_report is not None:
            found += self._coverage(spec, gap_report)

        if not any(d.severity == Severity.ERROR for d in found):
            found += self._toolbox(spec)
        return found

    def _coverage(self, spec: InstanceSpec, report: GapReport) -> list[Diagnostic]:
        found = []
        inventory = {c.component_id for c in report.inventory}
        mapped = {a.source_component for a in spec.assets} | {g.component for g in report.gaps}
        for component in sorted(inventory - mapped):
            found.append(
                _d(
                    "COVERAGE_UNMAPPED",
                    f"component '{component}' is neither mapped nor reported as gap",
                    component,
                )
            )
        for ref in sorted(mapped - inventory):
            found.append(
                _d("COVERAGE_UNKNOWN_COMPONENT", f"'{ref}' is not in the inventory", ref, Severity.WARNING)
            )
        return found

    def _toolbox(self, spec: InstanceSpec) -> list[Diagnostic]:
        from mal_copilot.stages.stage2_instance.convert import attack_graph

        try:
            graph = attack_graph(spec, self.view)
        except Exception as exc:  # any mal-toolbox failure is a conformance failure
            return [_d("CONF_TOOLBOX", f"{type(exc).__name__}: {exc}")]
        if spec.assets and not graph.nodes:
            return [_d("CONF_TOOLBOX", "the attack graph is empty")]
        return []

    def validate(
        self, spec: InstanceSpec, artifact_bytes: bytes, gap_report: GapReport | None = None
    ) -> ValidationResult:
        return ValidationResult.from_diagnostics(
            self.name, VERSION, sha256_hex(artifact_bytes), self.check(spec, gap_report)
        )
