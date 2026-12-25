"""Version-owned scoring systems; scan rules and detail rules share one source."""
from __future__ import annotations

import re
import json
from .conditions import Conditions, MissingFacts

_ALIASES = {
    "native_space_sky_colour_set_raw": "space_sky_colour_set_raw",
    "native_space_sky_colour_index": "space_sky_colour_index",
    "native_system_sun_count": "system_sun_count", "conflict_level_raw": "conflict_level",
    "grass_primary_colour_family": "grass_colour_family", "leaf_primary_colour_family": "leaf_colour_family",
}


def runtime_fields(fields):
    required = set(fields)
    required.update(_ALIASES[key] for key in fields if key in _ALIASES)
    dependencies = {
        "water_style_index": ("water_colour_index",),
        "sentinel_difficulty_reference_enum": ("sentinel_standard_level",),
        "can_own_moons": ("planet_size",),
        "native_day_sky_family": ("biome", "biome_subtype", "day_colour_index"),
        "atmosphere_fog_primary_family": ("palettes",),
        "grass_primary_exact_colour_id": ("grass_colours",),
        "grass_alt_primary_exact_colour_id": ("grass_alt_colours",),
        "grass_alt_primary_colour_family": ("grass_alt_colours",),
        "grass_primary_colour_family": ("grass_colours", "grass_colour_indices", "biome_subtype"),
        "floral_tree_numbers": ("descriptor_calls", "external_object_groups"),
        "category_tree_numbers": ("descriptor_calls", "external_object_groups"),
        "category_static_resource_ids": ("descriptor_calls", "external_object_options"),
        "moon_count": ("planet_count", "prime_planet_count", "planet_size"),
        "is_moon": ("planet_count", "prime_planet_count", "planet_size"),
        "fauna_generated_butterfly": ("creature_roles", "array_10_hex"),
        "fauna_generated_butterflock": ("creature_roles", "array_10_hex"),
        "fauna_generated_large_butterfly": ("creature_roles", "array_10_hex"),
        "fauna_generated_weird_butterfly": ("creature_roles", "array_10_hex"),
        "fauna_generated_any_butterfly": ("creature_roles", "array_10_hex"),
    }
    for field in tuple(required):
        required.update(dependencies.get(field, ()))
    for field, sources in (
        ("leaf_secondary_colour_family", ("leaf_colours", "leaf_colour_indices")),
        ("underwater_decoration_index", ("underwater_decoration_display",)),
        ("water_active", ("sea_level",)),
        ("score_with_grass", ("flags.grass", "score")),
    ):
        if field in required:
            required.update(sources)
    return sorted(required)


def project_fields(item, *, catalogue_ready=False):
    from ..framework.runtime_scoring import _colour_family, _underwater_decoration
    from ..data.native_catalogue import project_runtime_catalogue_fields
    from .template_registry import _canonical_value
    if item.get("water_active") is None and item.get("sea_level") is not None:
        item["water_active"] = float(item["sea_level"]) > 0
    for target, key in _ALIASES.items():
        if item.get(target) is None and item.get(key) is not None:
            item[target] = item[key]
    leaves, indices = item.get("leaf_colours") or (), item.get("leaf_colour_indices") or ()
    if len(leaves) > 1 and not item.get("leaf_secondary_colour_family"):
        item["leaf_secondary_colour_family"] = _colour_family(leaves[1], indices[1] if len(indices)>1 else None)
    for key in ("grass_primary_colour_family", "leaf_primary_colour_family", "leaf_secondary_colour_family"):
        if isinstance(item.get(key), str):
            item[key] = _canonical_value(key, item[key])
    names = "GASBAGS CRYSTALS CUCUMBERLIGHTS CURVECORAL MONOLITHS FULL CREEPY TOWERS FOREST LEAFCORAL FLESHPETALS".split()
    decoration = str(_underwater_decoration(item) or item.get("underwater_decoration_display") or "").upper().removeprefix("UNDERWATER")
    if item.get("underwater_decoration_index") is None and decoration in names:
        item["underwater_decoration_index"] = names.index(decoration)
    if not catalogue_ready:
        project_runtime_catalogue_fields(item)
    if item.get("grass_primary_colour_family") is None and isinstance(item.get("grass_colour_family"), str):
        item["grass_primary_colour_family"] = _canonical_value(
            "grass_primary_colour_family", item["grass_colour_family"]
        )


def score_system(data, item, bands, requested=None, *, projected=False):
    if not projected:
        project_fields(item)
    conditions = Conditions(item)
    system = select_system(data, conditions, requested)
    details, missing = [], set()
    if data.get("base_score"):
        details.append({"label":"起始分", "points":int(data["base_score"])})
    for rule in (system or data)["rules"]:
        match, pending = conditions.check(rule["when"])
        missing.update(pending)
        if match:
            details.append({"label":rule.get("name") or "未命名评分项", "points":rule["points"]})
    if missing:
        raise MissingFacts(missing)
    score = sum(d["points"] for d in details)
    return finish_score(data, item, bands, conditions, system, details, score)


def select_system(data, conditions, requested=None):
    systems = data.get("scoring_systems", ())
    system = None
    for candidate in systems:
        if requested is not None and candidate["id"] != requested:
            continue
        match, pending = conditions.check(candidate["applicable_when" if requested is not None else "scan_when"])
        if pending:
            raise MissingFacts(pending)
        if match:
            system = candidate
            break
    if system is None and (systems or requested is not None):
        raise ValueError("此星球不适用所选评分体系")
    return system


def finish_score(data, item, bands, conditions, system, details, score):
    systems = data.get("scoring_systems", ())
    grade = next((b["name"] for b in bands if score >= b["minimum"]), bands[-1]["name"])
    item.update(score=score, grade=grade, scoring_profile=data["id"], scoring_breakdown=details)
    if not system:
        return item
    tag = system.get("tag") or {}
    minimum = next((b["minimum"] for b in bands if b["name"] == tag.get("minimum_grade")), tag.get("minimum_score",0))
    marked = tag and score >= minimum
    item["available_scoring_systems"] = [
        {"id": s["id"], "label": s["label"]} for s in systems
        if s is system or conditions.check(s["applicable_when"])[0] is not False
    ]
    item.update(scoring_system=system["id"],
                scoring_system_label=system["label"], scoring_tag=tag["letter"] if marked else "",
                scoring_tag_color=tag.get("color","") if marked else "")
    return item


def system_rules(data):
    systems = data.get("scoring_systems", [])
    if not systems:
        return data["rules"]
    result = []
    shared = {}
    earlier = []
    for system in systems:
        gate = system["scan_when"]
        if earlier:
            gate = {"all": [gate, {"not": {"any": earlier.copy()}}]}
        for rule in system["rules"]:
            key = json.dumps(rule, ensure_ascii=False, sort_keys=True)
            if key not in shared:
                shared[key] = (rule, [])
            shared[key][1].append(gate)
        earlier.append(system["scan_when"])
    for rule, gates in shared.values():
        gate = gates[0] if len(gates) == 1 else {"any": gates}
        result.append({**rule, "when": {"all": [gate, rule["when"]]}})
    return result


def validate_systems(data, validate_rule, fields):
    systems = data.get("scoring_systems")
    if systems is None:
        return
    if not isinstance(systems, list) or not systems:
        raise ValueError("scoring_systems 必须是非空数组")
    ids = set()
    for system in systems:
        if not isinstance(system, dict):
            raise ValueError("评分体系必须是对象")
        identifier = system.get("id")
        if not isinstance(identifier, str) or not re.fullmatch(r"[a-z][a-z0-9_-]*", identifier) or identifier in ids:
            raise ValueError("评分体系 id 必须唯一")
        ids.add(identifier)
        if not isinstance(system.get("label"), str) or not system["label"].strip():
            raise ValueError("评分体系缺少 label")
        validate_rule(system.get("scan_when"), fields, set())
        validate_rule(system.get("applicable_when"), fields, set())
        rules = system.get("rules")
        if not isinstance(rules, list) or not rules:
            raise ValueError("评分体系缺少 rules")
        for rule in rules:
            if not isinstance(rule, dict) or type(rule.get("points")) is not int:
                raise ValueError("评分项 points 必须是整数")
            validate_rule(rule.get("when"), fields, set())
        tag = system.get("tag")
        if tag is not None:
            if (not isinstance(tag, dict)
                    or not re.fullmatch(r"[A-Z]", str(tag.get("letter", "")))
                    or not re.fullmatch(r"#[0-9a-fA-F]{6}", str(tag.get("color", "")))
                    or type(tag.get("minimum_score")) is not int):
                raise ValueError("标签必须配置大写字母、十六进制颜色及 minimum_score")
    if data.get("rules") != system_rules(data):
        raise ValueError("扫描评分规则与 scoring_systems 不一致，请重新生成规则")


