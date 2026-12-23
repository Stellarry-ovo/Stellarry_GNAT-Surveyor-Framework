"""Lossless shared-condition representation for version-owned scoring systems."""
from __future__ import annotations

from copy import deepcopy

from .template_registry import TemplateValidationError


def opposite_condition(condition):
    inverses = {"truthy": "falsy", "falsy": "truthy", "eq": "ne", "ne": "eq"}
    if "field" in condition and condition.get("op") in inverses:
        return {**condition, "op": inverses[condition["op"]]}
    return None


def expand_scoring_items(data):
    """Normalize both schemas to the same authoritative legacy execution form."""
    if "scoring_items" not in data:
        return data
    if data.get("scoring_items_schema", "stellarry-shared-scoring-items-v1") != "stellarry-shared-scoring-items-v1":
        raise TemplateValidationError("不支持的共享评分项版本")
    from .scoring_systems import system_rules
    source = deepcopy(data)
    items, systems = source.get("scoring_items"), source.get("scoring_systems")
    if not isinstance(items, list) or not items or not isinstance(systems, list) or not systems:
        raise TemplateValidationError("共享评分项必须提供 scoring_items 和 scoring_systems")
    system_ids = [s.get("id") for s in systems if isinstance(s, dict)]
    if (len(system_ids) != len(systems)
            or any(not isinstance(s, str) or not s for s in system_ids)
            or len(set(system_ids)) != len(systems)):
        raise TemplateValidationError("共享评分体系 id 必须唯一")
    indexed = {}
    for item in items:
        if not isinstance(item, dict):
            raise TemplateValidationError("共享评分项必须是对象")
        identifier = item.get("id")
        if not isinstance(identifier, str) or not identifier or identifier in indexed:
            raise TemplateValidationError("共享评分项 id 必须非空且唯一")
        points = item.get("points_by_system")
        otherwise = item.get("otherwise_points_by_system", {})
        names = item.get("names_by_system", {})
        if (not isinstance(points, dict) or not points
                or set(points) - set(system_ids) or any(type(v) is not int for v in points.values())
                or not isinstance(otherwise, dict) or set(otherwise) - set(system_ids)
                or any(type(v) is not int for v in otherwise.values())
                or set(points).intersection(otherwise)
                or not isinstance(names, dict) or set(names) - (set(points) | set(otherwise))
                or any(not isinstance(v, str) or not v.strip() for v in names.values())
                or not isinstance(item.get("name"), str) or not item["name"].strip()
                or not isinstance(item.get("when"), dict)):
            raise TemplateValidationError("共享评分项的条件、名称或体系分值无效")
        if otherwise and opposite_condition(item["when"]) is None:
            raise TemplateValidationError("otherwise_points_by_system 需要可取反的标量条件")
        indexed[identifier] = item
    used = set()
    for system in systems:
        references = system.get("rule_items")
        if (not isinstance(references, list) or not references
                or any(not isinstance(r, str) for r in references)
                or len(set(references)) != len(references)):
            raise TemplateValidationError("rule_items 必须是非空且不重复的评分项 id 列表")
        rules = []
        for reference in references:
            item = indexed.get(reference)
            if item is None:
                raise TemplateValidationError("评分项引用不存在或没有当前体系的分值")
            otherwise = item.get("otherwise_points_by_system", {})
            if system["id"] in item["points_by_system"]:
                points, condition = item["points_by_system"][system["id"]], item["when"]
            elif system["id"] in otherwise:
                points, condition = otherwise[system["id"]], opposite_condition(item["when"])
            else:
                raise TemplateValidationError("评分项引用不存在或没有当前体系的分值")
            used.add((reference, system["id"]))
            rules.append({"name": item.get("names_by_system", {}).get(system["id"], item["name"]),
                          "points": points, "when": condition})
        if "rules" in system and system["rules"] != rules:
            raise TemplateValidationError("共享评分项与已展开的体系规则不一致")
        system["rules"] = rules
    expected = {(item["id"], s) for item in items
                for s in set(item["points_by_system"]) | set(item.get("otherwise_points_by_system", {}))}
    if used != expected:
        raise TemplateValidationError("共享评分项存在未引用的体系分值")
    rules = system_rules(source)
    if "rules" in source and source["rules"] != rules:
        raise TemplateValidationError("共享评分项与扫描评分规则不一致")
    source["rules"] = rules
    return source
