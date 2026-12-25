"""Compile scoring and filter templates into one ordered survey plan."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from typing import Any, Mapping

from .template_registry import ImportedTemplate
from .conditions import Conditions, normalized
from .grade_predicates import lower_grade_predicates
from .scoring_systems import runtime_fields
from .score_bounds import compile_bounds


_SCORE_OUTPUTS = frozenset({"score", "raw_score", "score_with_grass", "grade"})

# These values mirror the scanner framework's relative cost/selectivity model.
# They order independent gates only; they never change a template's result.
_FIELD_ESTIMATES: dict[str, tuple[float, float]] = {
    "category": (0.35, 0.08),
    "grass_colour_family": (0.35, 0.22),
    "leaf_colour_family": (0.30, 0.30),
    "sand_colour_family": (0.30, 0.30),
    "biome_subtype": (0.10, 0.10),
    "planet_size": (0.05, 0.70),
    "weather_index": (0.15, 0.45),
    "terrain_setting_index": (0.15, 0.45),
    "has_sandworms": (0.20, 0.08),
    "has_rings": (0.05, 0.20),
    "water_active": (0.05, 0.75),
    "lush_hqtree_numbers": (1.25, 0.35),
}
_DEFAULT_FLAG_ESTIMATE = (1.10, 0.72)
_DEFAULT_FIELD_ESTIMATE = (1.50, 0.75)
_LUSH_CATEGORY_SUBTYPES = {
    "标A": 1, "标B": 2, "遗迹": 3, "泡泡": 7, "浮岛": 13,
    "浮花": 14, "巨树": 15, "海花": 19, "稀蘑": 20, "繁蘑": 21,
    "石头": 22, "故障": 23, "寄生": 24, "沼泽": 25, "丛林": 27,
}


@dataclass(frozen=True, slots=True)
class FilterGate:
    rule: dict[str, Any]
    fields: tuple[str, ...]
    estimated_cost: float
    historical_pass_rate: float
    depends_on_score: bool

    def accepts(self, context: dict[str, Any]) -> bool:
        return Conditions(context).check(self.rule)[0] is True

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule": self.rule,
            "fields": list(self.fields),
            "estimated_cost": self.estimated_cost,
            "historical_pass_rate": self.historical_pass_rate,
            "depends_on_score": self.depends_on_score,
        }


@dataclass(frozen=True, slots=True)
class IntersectionPlan:
    scoring_profile_id: str
    filter_id: str
    scoring_fields: tuple[str, ...]
    filter_fields: tuple[str, ...]
    pre_score_gates: tuple[FilterGate, ...]
    post_score_gates: tuple[FilterGate, ...]
    sha256: str
    score_bounds: tuple[int, ...] = ()
    excluded_subtypes: tuple[int, ...] = ()

    def accepts_before_score(self, context: dict[str, Any]) -> bool:
        return Conditions(context).require_gates(self.pre_score_gates)

    def accepts_after_score(self, context: dict[str, Any]) -> bool:
        return Conditions(context).require_gates(self.post_score_gates)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": "stellarry-gnat-survey-intersection-v1",
            "scoring_profile_id": self.scoring_profile_id,
            "filter_id": self.filter_id,
            "scoring_fields": list(self.scoring_fields),
            "filter_fields": list(self.filter_fields),
            "pre_score_gates": [gate.to_dict() for gate in self.pre_score_gates],
            "post_score_gates": [gate.to_dict() for gate in self.post_score_gates],
            "sha256": self.sha256,
        }

    def runtime_request(
        self, selected_categories: tuple[str, ...] | list[str] | None = None,
    ) -> dict[str, Any]:
        """Return the bounded plan sent to the current-game Runtime bridge."""
        request = {
            "schema": "stellarry-gnat-runtime-stage-plan-v1",
            "sha256": self.sha256,
            "required_fields": runtime_fields(set(self.scoring_fields) | set(self.filter_fields)),
            "pre_score_gates": [gate.to_dict() for gate in self.pre_score_gates],
            "post_score_gates": [gate.to_dict() for gate in self.post_score_gates],
        }
        native_category_subtypes = _native_category_gate(self.pre_score_gates)
        if self.score_bounds:
            request["survey_bounds_v1"] = list(self.score_bounds)
        if selected_categories is not None:
            selected_subtypes = {
                _LUSH_CATEGORY_SUBTYPES[category]
                for category in selected_categories
                if category in _LUSH_CATEGORY_SUBTYPES
            }
            native_category_subtypes = sorted(
                selected_subtypes
                if native_category_subtypes is None
                else selected_subtypes.intersection(native_category_subtypes)
            )
        if native_category_subtypes is not None:
            request["native_category_subtypes"] = [
                s for s in native_category_subtypes if s not in self.excluded_subtypes
            ]
        return request


def _native_category_gate(gates: tuple[FilterGate, ...]) -> list[int] | None:
    """Compile only category gates that safely reject every unknown category."""
    category_gates = [gate for gate in gates if gate.fields == ("category",)]
    if not category_gates:
        return None
    unknown = {"category": "__OTHER_NATIVE_CATEGORY__"}
    if all(gate.accepts(unknown) for gate in category_gates):
        return None
    return sorted(
        subtype
        for category, subtype in _LUSH_CATEGORY_SUBTYPES.items()
        if all(gate.accepts({"category": category}) for gate in category_gates)
    )


def _fields(node: Mapping[str, Any]) -> set[str]:
    if node.get("always") is True:
        return set()
    for operator in ("all", "any"):
        if operator in node:
            return set().union(*(_fields(child) for child in node[operator]))
    if "not" in node:
        return _fields(node["not"])
    return {str(node["field"])}


def _estimate(fields: set[str]) -> tuple[float, float]:
    if not fields:
        return 0.0, 1.0
    estimates = []
    for field in fields:
        if field in _FIELD_ESTIMATES:
            estimates.append(_FIELD_ESTIMATES[field])
        elif field.startswith("flags."):
            estimates.append(_DEFAULT_FLAG_ESTIMATE)
        else:
            estimates.append(_DEFAULT_FIELD_ESTIMATE)
    return sum(item[0] for item in estimates), min(item[1] for item in estimates)


def _root_gates(rule: Mapping[str, Any]) -> list[dict[str, Any]]:
    # Root-ALL children are independently rejectable. ANY and NOT must stay
    # atomic so expressions such as white OR (yellow grass AND yellow leaves)
    # cannot be split into an invalid sequence of mandatory conditions.
    if "all" in rule:
        return [dict(child) for child in rule["all"]]
    return [dict(rule)]


def compile_intersection_plan(
    scoring_template: ImportedTemplate,
    filter_template: ImportedTemplate,
    grades=None,
    minimum_score=None,
) -> IntersectionPlan:
    if not filter_template.supports_scoring_profile(scoring_template.id):
        raise ValueError("筛选器与评分版本不匹配，无法建立交集执行计划")

    gates: list[FilterGate] = []
    bands = grades or scoring_template.data.get("grades", [])
    predicate = normalized(lower_grade_predicates(filter_template.data["rule"], bands))
    bounds, excluded = compile_bounds(
        scoring_template.data, predicate,
        int(minimum_score) if minimum_score is not None else -(2**60),
        _LUSH_CATEGORY_SUBTYPES,
    )
    for rule in _root_gates(predicate):
        fields = _fields(rule)
        cost, pass_rate = _estimate(fields)
        gates.append(FilterGate(
            rule=rule,
            fields=tuple(sorted(fields)),
            estimated_cost=cost,
            historical_pass_rate=pass_rate,
            depends_on_score=bool(fields & _SCORE_OUTPUTS),
        ))

    def merit(gate: FilterGate) -> tuple[float, float, tuple[str, ...]]:
        reject_rate = max(1e-6, 1.0 - gate.historical_pass_rate)
        score_penalty = 1_000_000.0 if gate.depends_on_score else 0.0
        return score_penalty + gate.estimated_cost / reject_rate, gate.estimated_cost, gate.fields

    ordered = sorted(gates, key=merit)
    pre = tuple(gate for gate in ordered if not gate.depends_on_score)
    post = tuple(gate for gate in ordered if gate.depends_on_score)
    scoring_fields = tuple(sorted(map(str, scoring_template.data.get("required_fields", ()))))
    filter_fields = tuple(sorted(_fields(predicate)))
    canonical = json.dumps({
        "template": scoring_template.data, "grades": bands,
        "minimum_score": minimum_score, "bounds_v1": bounds, "excluded": excluded,
        "scoring_profile_id": scoring_template.id,
        "filter_id": filter_template.id,
        "scoring_fields": scoring_fields,
        "filter_fields": filter_fields,
        "pre": [gate.to_dict() for gate in pre],
        "post": [gate.to_dict() for gate in post],
    }, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return IntersectionPlan(
        score_bounds=bounds, excluded_subtypes=excluded,
        scoring_profile_id=scoring_template.id,
        filter_id=filter_template.id,
        scoring_fields=scoring_fields,
        filter_fields=filter_fields,
        pre_score_gates=pre,
        post_score_gates=post,
        sha256=hashlib.sha256(canonical).hexdigest().upper(),
    )


__all__ = ["FilterGate", "IntersectionPlan", "compile_intersection_plan"]
