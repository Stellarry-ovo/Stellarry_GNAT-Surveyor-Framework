"""Post-survey filters bound to a scoring version and primary template."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .template_registry import FILTER_FIELDS, TemplateValidationError, _validate_rule, _parse_filter_txt, score_flag_mask
from .conditions import Conditions
from .scoring_systems import project_fields


@dataclass(frozen=True)
class SecondaryFilter:
    id: str
    label: str
    description: str
    scoring_profile: str
    primary_filter: str
    rule: dict[str, Any]
    path: Path

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "label": self.label, "description": self.description,
                "scoringProfile": self.scoring_profile, "primaryFilter": self.primary_filter}


def load_secondary_filter(path: Path, *, scoring_profile: str, primary_filter: str) -> SecondaryFilter:
    path = Path(path)
    if path.stat().st_size > 256 * 1024:
        raise TemplateValidationError("二次筛选器文件不能超过 256KB")
    try:
        if path.suffix.casefold() == ".txt":
            text = path.read_text(encoding="utf-8-sig")
            if re.search(r"(?m)^\s*(规则|条件)\s*[:：]\s*$", text):
                from .chinese_templates import parse_chinese_template
                data = parse_chinese_template(path, "secondary-filter")
            else:
                data = _parse_filter_txt(text.replace("二次筛选器", "筛选器"))
                match = re.search(r"(?m)^一次筛选器\s*[:=：]\s*(.+)$", text)
                data.update(schema="stellarry-gnat-secondary-filter-v1",
                            primary_filter=match.group(1).strip() if match else "")
        else:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as error:
        raise TemplateValidationError(f"无法读取二次筛选器：{error}") from error
    if not isinstance(data, dict) or data.get("schema") != "stellarry-gnat-secondary-filter-v1":
        raise TemplateValidationError("二次筛选器 schema 不受支持")
    if data.get("scoring_profile") != scoring_profile or data.get("primary_filter") != primary_filter:
        raise TemplateValidationError("二次筛选器与当前评分版本或一次筛选器不匹配")
    identifier, label = data.get("id"), data.get("label")
    if not isinstance(identifier, str) or not re.fullmatch(r"[a-z0-9][a-z0-9._-]{1,63}", identifier):
        raise TemplateValidationError("二次筛选器 ID 无效")
    if not isinstance(label, str) or not 1 <= len(label.strip()) <= 32:
        raise TemplateValidationError("二次筛选器名称必须为 1–32 个字符")
    used: set[str] = set()
    _validate_rule(data.get("rule"), FILTER_FIELDS, used)
    return SecondaryFilter(identifier, label.strip(), str(data.get("description", "")),
                           scoring_profile, primary_filter, data["rule"], path)


def import_secondary_filter(source: Path, directory: Path, **identity: str) -> SecondaryFilter:
    item = load_secondary_filter(source, **identity)
    destination = directory / f"{item.id}.json"
    if destination.exists():
        raise TemplateValidationError(f"二次筛选器 ID 已存在：{item.id}")
    directory.mkdir(parents=True, exist_ok=True)
    data = {"schema": "stellarry-gnat-secondary-filter-v1", "id": item.id,
            "label": item.label, "description": item.description,
            "scoring_profile": item.scoring_profile, "primary_filter": item.primary_filter,
            "rule": item.rule}
    temporary = destination.with_suffix(".json.importing")
    try:
        temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        load_secondary_filter(temporary, **identity)
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)
    return load_secondary_filter(destination, **identity)


def rule_fields(node: dict) -> set[str]:
    used: set[str] = set()
    _validate_rule(node, FILTER_FIELDS, used)
    return used


def unresolved_fields(rule: dict, context: dict) -> set[str]:
    return set(Conditions(context).check(rule)[1])


def stored_decision(node: dict, context: dict) -> bool | None:
    """Scanner's three-state short circuit: false facts never request more data."""
    return Conditions(context).check(node)[0]


def supplement(context, facts, missing):
    facts = dict(facts)
    project_fields(facts)
    for field in missing - {"score", "grade", "raw_score", "score_with_grass"}:
        if facts.get(field) is not None:
            context[field] = facts[field]
    mask = score_flag_mask(missing)
    if mask and facts.get("score_flags") is not None:
        mask &= int(facts.get("score_flags_known_mask", 0))
        context["score_flags"] = (int(context.get("score_flags") or 0) & ~mask) | (int(facts["score_flags"]) & mask)
        context["score_flags_known_mask"] = int(context.get("score_flags_known_mask") or 0) | mask
