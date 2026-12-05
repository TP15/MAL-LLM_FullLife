"""Historical MAL-LLM (ER 2025): schema and transpiler, copied verbatim (D-044).

Source of the Pydantic models: ``TP15/MAL-LLM`` ``MAL-LLM/MAL_LLM.ipynb``, cell 12 ("MAL + RAG");
the commit is recorded in ``eval/baselines/mal_llm_2025/SOURCE.json`` together with the verbatim cell.
System prompt and models are identical in the deployed backend (``MAL-LLM Backend/deployment_folder/
main.py``); ``json_to_mal`` is the notebook version with the association line of that backend (the notebook
writes the role names on the wrong side); this combination reproduces the ER 2025 output exactly. the Gemini SDK call and the RAG code are replaced by the baseline
runner (:mod:`mal_copilot.evaluation.baseline`), which sends the same system prompt and schema
through :class:`~mal_copilot.llm.base.LLMClient`. Do not edit the copied code: it is the baseline.
"""

# ruff: noqa
# mypy: ignore-errors
from __future__ import annotations

from collections import defaultdict
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, model_validator


# --- Pydantic Models ---
class Meta(BaseModel):
    language_version: str = Field(
        description="The version identifier of the MAL DSL, useful for validating compatibility of instance models and tools."
    )
    language_name: str = Field(
        description="The unique name assigned to the specific MAL-based DSL being defined."
    )
    description: Optional[str] = Field(
        description="A brief human-readable summary describing the purpose and domain of the language."
    )


class TTCType(str, Enum):
    BERNOULLI = "Bernoulli"
    BINOMIAL = "Binomial"
    EXPONENTIAL = "Exponential"
    GAMMA = "Gamma"
    LOGNORMAL = "LogNormal"
    PARETO = "Pareto"
    TRUNCATED_NORMAL = "TruncatedNormal"
    UNIFORM = "Uniform"


class TTCDistribution(BaseModel):
    type: TTCType = Field(
        description="The type of Time-to-Compromise (TTC) distribution used. Allowed: Bernoulli(p), Binomial(n, p), Exponential(λ), Gamma(k, θ), LogNormal(μ, σ), Pareto(x, α), TruncatedNormal(μ, σ²), Uniform(a, b)."
    )

    # Generic parameters
    p: Optional[float] = Field(description="Probability (p) for Bernoulli and Binomial.")
    n: Optional[int] = Field(description="Number of trials (n) for Binomial.")
    lambda_: Optional[float] = Field(alias="λ", description="Rate (λ) for Exponential.")
    k: Optional[float] = Field(description="Shape parameter (k) for Gamma.")
    theta: Optional[float] = Field(description="Scale parameter (θ) for Gamma.")
    mu: Optional[float] = Field(alias="μ", description="Mean (μ) for LogNormal and TruncatedNormal.")
    sigma: Optional[float] = Field(
        alias="σ", description="Standard deviation (σ) for LogNormal and TruncatedNormal."
    )
    x: Optional[float] = Field(description="Minimum value (x) for Pareto.")
    alpha: Optional[float] = Field(description="Shape parameter (α) for Pareto.")
    variance: Optional[float] = Field(alias="σ²", description="Variance (σ²) for TruncatedNormal.")
    a: Optional[float] = Field(description="Lower bound (a) for Uniform.")
    b: Optional[float] = Field(description="Upper bound (b) for Uniform.")

    @model_validator(mode="after")
    def check_required_fields(self) -> "TTCDistribution":
        dist_type = self.type

        required_fields = {
            TTCType.BERNOULLI: ["p"],
            TTCType.BINOMIAL: ["n", "p"],
            TTCType.EXPONENTIAL: ["lambda_"],
            TTCType.GAMMA: ["k", "theta"],
            TTCType.LOGNORMAL: ["mu", "sigma"],
            TTCType.PARETO: ["x", "alpha"],
            TTCType.TRUNCATED_NORMAL: ["mu", "variance"],
            TTCType.UNIFORM: ["a", "b"],
        }

        missing = []
        for field in required_fields.get(dist_type, []):
            if getattr(self, field) is None:
                missing.append(field)

        if missing:
            raise ValueError(
                f"Missing required fields for {dist_type.value} distribution: {', '.join(missing)}"
            )

        return self


class ReachesTarget(BaseModel):
    target_attack_step_name: str = Field(
        description="The name of the attack step on the target asset that becomes reachable from this step."
    )
    target_asset_role: Optional[str] = Field(
        description="The role name of the target asset through which the target asset is connected (the rolename is defined in the association, Check that you are using the correct role name!); required if the target asset is not local to the same asset. If within the same asset, leave this empty."
    )


class AttackStep(BaseModel):
    attackstep_name: str = Field(
        description="The unique identifier of the attack step (e.g., 'compromise', 'connect')."
    )
    attackstep_type: str = Field(
        description="Logical type of the step: 'AND' if all parent steps must be fulfilled, 'OR' if any one suffices."
    )
    ttc_distribution: Optional[TTCDistribution] = Field(
        description="Optional Time-to-Compromise distribution indicating how long it takes (probabilistically) for the attacker to perform this step."
    )
    reaches: Optional[List[ReachesTarget]] = Field(
        description="A list of steps that this attack step can enable or lead to, either on the same or a related asset."
    )


class Defense(BaseModel):
    defense_name: str = Field(
        description="Name of the defense mechanism (e.g., 'patched', 'encrypted'). It represents a conditional guard for an attack step."
    )
    reaches_if_false: Optional[List[ReachesTarget]] = Field(
        description="Attack steps that become reachable if this defense is *not* implemented (i.e., has value 'false' in the model instance)."
    )


class CategoryDefinition(BaseModel):
    category_name: str = Field(
        description="The unique name of the category grouping related assets (e.g., 'Hardware', 'Software')."
    )
    description: Optional[str] = Field(
        description="Optional human-readable description of what kinds of assets belong to this category."
    )


class AssetDefinition(BaseModel):
    asset_name: str = Field(
        description="The name of the asset type being defined (e.g., 'Machine', 'Software'). Assets correspond to classifiers in MAL."
    )
    is_abstract: bool = Field(
        description="Boolean indicating whether the asset is abstract (cannot be instantiated directly)."
    )
    extends: Optional[str] = Field(
        description="The name of a parent asset this asset inherits from, if any. Inherits all attack steps and associations of the parent."
    )
    category: str = Field(
        description="The name of the category this asset belongs to (must match a CategoryDefinition)."
    )
    attack_steps: Optional[List[AttackStep]] = Field(
        description="List of attack steps that can be initiated from this asset, forming the nodes of the attack graph."
    )
    defenses: Optional[List[Defense]] = Field(
        description="List of defense mechanisms defined on this asset that can mitigate attack steps."
    )


class AssociationDefinition(BaseModel):
    association_name: str = Field(
        description="The name identifying the type of relationship (e.g., 'Execution', 'Communication'). It can not be the same as an already used Name."
    )
    end1_asset_type: str = Field(
        description="The name of the asset type at the first end of the association."
    )
    end1_role_name: str = Field(
        description="The role name used to navigate from the first asset to the second (e.g., 'executor'). It can not be the same as an already used Name."
    )
    end1_multiplicity: str = Field(
        description="The multiplicity constraint (e.g., '1', '*', '0..1') for the first asset's side of the association."
    )
    end2_asset_type: str = Field(
        description="The name of the asset type at the second end of the association."
    )
    end2_role_name: str = Field(
        description="The role name used to navigate from the second asset to the first (e.g., 'executees'). It can not be the same as an already used Name."
    )
    end2_multiplicity: str = Field(
        description="The multiplicity constraint for the second asset's side of the association."
    )


class MALModel(BaseModel):
    meta: Meta = Field(description="Metadata about the language, including version, name, and description.")
    category_definitions: List[CategoryDefinition] = Field(
        description="List of all defined asset categories that group asset types."
    )
    asset_definitions: List[AssetDefinition] = Field(
        description="The list of all asset types defined in the DSL, including their attack steps, defenses, and inheritance."
    )
    association_definitions: List[AssociationDefinition] = Field(
        description="The set of associations that define navigable relationships between assets, using roles and multiplicities."
    )


# json_to_mal of the notebook (cell 12) with ONE change, marked below: the association line of the
# deployed backend ("MAL-LLM Backend/deployment_folder/main.py"). Together they reproduce the ER 2025
# MAL-LLM output byte for byte (tests/unit/test_eval_baseline.py).
def json_to_mal(json_data):
    lines = []

    meta = json_data.get("meta", {})
    lines.append(f'#id: "{meta.get("language_name", "example.lang")}"')
    lines.append(f'#version: "{meta.get("language_version", "1.0.0")}"\n')

    # Group assets by category
    category_map = defaultdict(list)
    for asset in json_data.get("asset_definitions", []):
        category = asset.get("category", "Uncategorized")
        category_map[category].append(asset)

    # Write each category block
    for category_name, assets in category_map.items():
        lines.append(f"category {category_name} {{")
        for asset in assets:
            abstract_kw = "abstract " if asset.get("is_abstract") else ""
            extends_kw = f" extends {asset['extends']}" if asset.get("extends") else ""

            lines.append(f"  {abstract_kw}asset {asset['asset_name']}{extends_kw} {{")

            # Attack steps
            for step in asset.get("attack_steps", []):
                prefix = {"OR": "|", "|": "|", "AND": "&", "&": "&"}.get(step["attackstep_type"], "|")
                ttc = ""
                dist = step.get("ttc_distribution")
                if dist:
                    t_type = dist["type"]
                    if t_type == "Gamma":
                        ttc = f" [Gamma({dist.get('k')},{dist.get('theta')})]"
                    elif t_type == "Exponential":
                        ttc = f" [Exponential({dist.get('lambda_')})]"
                    elif t_type == "Bernoulli":
                        ttc = f" [Bernoulli({dist.get('p')})]"
                    elif t_type == "Binomial":
                        ttc = f" [Binomial({dist.get('n')},{dist.get('p')})]"
                    elif t_type == "LogNormal":
                        ttc = f" [LogNormal({dist.get('mu')},{dist.get('sigma')})]"
                    elif t_type == "Pareto":
                        ttc = f" [Pareto({dist.get('x')},{dist.get('alpha')})]"
                    elif t_type == "TruncatedNormal":
                        ttc = f" [TruncatedNormal({dist.get('mu')},{dist.get('variance')})]"
                    elif t_type == "Uniform":
                        ttc = f" [Uniform({dist.get('a')},{dist.get('b')})]"
                    else:
                        ttc = f" [{t_type}]"

                target_line = ""
                if step.get("reaches"):
                    targets = []
                    for target in step["reaches"]:
                        if target.get("target_asset_role"):
                            targets.append(
                                f"{target['target_asset_role']}.{target['target_attack_step_name']}"
                            )
                        else:
                            targets.append(f"{target['target_attack_step_name']}")
                    target_line = f" -> {', '.join(targets)}"

                lines.append(f"    {prefix} {step['attackstep_name']}{ttc}{target_line}")

            # Defense steps
            for defense in asset.get("defenses") or []:
                line = f"    # {defense['defense_name']}"
                if defense.get("reaches_if_false"):
                    targets = []
                    for target in defense["reaches_if_false"]:
                        if target.get("target_asset_role"):
                            targets.append(
                                f"{target['target_asset_role']}.{target['target_attack_step_name']}"
                            )
                        else:
                            targets.append(target["target_attack_step_name"])
                    line += f" -> {', '.join(targets)}"
                lines.append(line)

            lines.append("  }")
        lines.append("}\n")

    # Associations block
    lines.append("associations {")
    for assoc in json_data.get("association_definitions", []):
        lines.append(
            # ER 2025 / deployed backend: each role name next to its own end (the notebook swapped them)
            f"  {assoc['end1_asset_type']} [{assoc['end1_role_name']}] {assoc['end1_multiplicity']} <-- {assoc['association_name']} --> {assoc['end2_multiplicity']} [{assoc['end2_role_name']}] {assoc['end2_asset_type']}"
        )
    lines.append("}")

    return "\n".join(lines)
