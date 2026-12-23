"""Strict, data-only Chinese TXT shorthand for framework JSON templates."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any


FIELD_NAMES = {
    "category": "乐土类型", "score": "评分", "raw_score": "原始评分",
    "grade": "评级", "score_with_grass": "补草评分",
    "grass_colour_family": "草色族", "leaf_colour_family": "树叶色族",
    "lush_hqtree_numbers": "标B树号", "floral_tree_numbers": "浮花树号",
    "category_tree_numbers": "树号", "category_static_resource_ids": "类别静态资源号",
    "grass_primary_colour_family": "主草色", "grass_primary_exact_colour_id": "主草精确色号",
    "grass_alt_primary_colour_family": "副草色", "grass_alt_primary_exact_colour_id": "副草精确色号",
    "leaf_primary_colour_family": "主树色", "leaf_secondary_colour_family": "副树色",
    "native_day_sky_family": "白天天空色", "atmosphere_fog_primary_family": "主雾色",
    "sentinel_standard_level": "护卫原生等级",
    "sentinel_difficulty_reference_enum": "护卫难度引用枚举",
    "water_active": "有水", "water_style_index": "水体样式号",
    "underwater_decoration_index": "海底装饰号", "weather_index": "天气原生索引",
    "biome_subtype": "星球细分类型号", "planet_class": "星球生成上下文类别",
    "star_type": "恒星类型号", "planet_size": "星球体型号",
    "in_pirate_system": "海盗星系", "conflict_level_raw": "原生冲突等级",
    "in_empty_system": "空星系", "in_abandoned_system": "废弃星系",
    "is_moon": "是卫星", "can_own_moons": "可拥有卫星",
    "moon_count": "卫星数量", "has_rings": "有星环",
    "in_gas_giant_system": "气态巨星星系",
    "native_system_sun_count": "恒星数量",
    "native_space_sky_colour_set_raw": "宇宙背景色表",
    "native_space_sky_colour_index": "宇宙背景色表索引",
    "fauna_generated_butterfly": "普通蝶存在",
    "fauna_generated_butterflock": "蝶群存在",
    "fauna_generated_large_butterfly": "大型蝶存在",
    "fauna_generated_weird_butterfly": "怪异蝶存在",
    "fauna_generated_any_butterfly": "任一蝶形生物存在",
    "flags.base": "基础分标志", "flags.black_sand": "黑沙",
    "flags.bubble_climate": "泡泡气候", "flags.constant_rainbow": "常驻彩虹",
    "flags.day_fog_full": "天色雾色满分", "flags.day_fog_partial": "天色雾色部分分",
    "flags.filter_76": "滤镜76", "flags.filter_hell": "地狱滤镜",
    "flags.filter_minor": "轻微滤镜", "flags.filter_severe": "严重滤镜",
    "flags.flying_worm": "飞行蠕虫", "flags.foam_emission": "发光海岸",
    "flags.giant_compensation": "巨型补偿", "flags.grass": "草色评分标志",
    "flags.has_moon": "有卫星", "flags.light_sand": "浅色沙地",
    "flags.night_hazard": "夜间危害", "flags.no_evil_swarm": "无邪恶虫群",
    "flags.no_titan_worm": "无泰坦蠕虫", "flags.non_hostile_system": "非敌对星系",
    "flags.normal_fauna": "普通动物", "flags.rings": "星环",
    "flags.sea": "有海", "flags.sea_crystals": "海面水晶",
    "flags.sentinel_high": "普通警戒标志", "flags.sentinel_low": "低警戒标志",
    "flags.stormless": "无风暴", "flags.terrain_3": "地形三分",
    "flags.terrain_5": "地形五分", "flags.terrain_humid": "湿润地形",
    "flags.terrain_weather_10": "天气地形补分", "flags.tree_1": "树木一分",
    "flags.tree_2": "树木两分", "flags.treeless": "无树",
    "flags.true_moon": "真卫星", "flags.water_3": "水色三分",
    "flags.water_5": "水色五分", "flags.water_8": "水色八分",
}

_ALIASES = {name: field for field, name in FIELD_NAMES.items()}
_COLOURS = {
    "黑": "Black", "白": "White", "灰": "Grey", "红": "Red",
    "橙": "Orange", "黄": "Yellow", "绿": "Green", "青": "Cyan",
    "蓝": "Blue", "紫": "Purple", "粉": "Pink",
}
_SHORTHANDS = {
    **{f"{name}.草": ("grass_primary_colour_family", colour)
       for name, colour in _COLOURS.items()},
    **{f"{name}.树": ("leaf_primary_colour_family", colour)
       for name, colour in _COLOURS.items()},
    **{f"{name}.天": ("native_day_sky_family", colour)
       for name, colour in _COLOURS.items() if colour in {"Blue", "Cyan", "Green"}},
    "高.护卫": ("flags.sentinel_high", True),
    "低.护卫": ("flags.sentinel_low", True),
}
_OPS = {">=": "gte", "<=": "lte", "!=": "ne", ">": "gt", "<": "lt", "=": "eq"}
_ARRAY_FIELDS = frozenset({
    "lush_hqtree_numbers", "floral_tree_numbers", "category_tree_numbers",
    "category_static_resource_ids",
})


def _split_top(text: str, delimiters: str) -> list[str]:
    parts, start, depth = [], 0, 0
    for index, char in enumerate(text):
        if char in "(（": depth += 1
        elif char in ")）":
            depth -= 1
            if depth < 0: raise ValueError("括号不配对")
        elif depth == 0 and char in delimiters:
            part = text[start:index].strip()
            if not part: raise ValueError("条件中存在空项")
            parts.append(part); start = index + 1
    if depth: raise ValueError("括号不配对")
    tail = text[start:].strip()
    if not tail: raise ValueError("条件中存在空项")
    return parts + [tail]


def _scalar(field: str, raw: str) -> Any:
    value = raw.strip()
    if field.startswith("flags.") or field in {"water_active","has_rings","in_pirate_system",
        "in_empty_system","in_abandoned_system","in_gas_giant_system","is_moon",
        "can_own_moons","fauna_generated_butterfly","fauna_generated_butterflock",
        "fauna_generated_large_butterfly","fauna_generated_weird_butterfly",
        "fauna_generated_any_butterfly"}:
        if value in {"是", "真", "true", "1"}: return True
        if value in {"否", "假", "false", "0"}: return False
        raise ValueError(f"{field} 只能写是或否")
    if field in {"grass_colour_family", "leaf_colour_family",
                 "grass_primary_colour_family", "grass_alt_primary_colour_family",
                 "leaf_primary_colour_family", "leaf_secondary_colour_family",
                 "native_day_sky_family", "atmosphere_fog_primary_family"}:
        value = _COLOURS.get(value, value)
    if field in {"category", "grade", "grass_colour_family", "leaf_colour_family",
                 "grass_primary_colour_family", "grass_alt_primary_colour_family",
                 "leaf_primary_colour_family", "leaf_secondary_colour_family",
                 "native_day_sky_family", "atmosphere_fog_primary_family"}:
        return value
    try: return int(value, 10)
    except ValueError as error: raise ValueError(f"{field} 需要整数，实际为 {value}") from error


def _ranges(raw: str) -> list[int]:
    result: set[int] = set()
    for part in _split_top(raw, ",，"):
        match = re.fullmatch(r"(\d+)(?:\s*-\s*(\d+))?", part)
        if not match: raise ValueError(f"无效编号范围：{part}")
        first, last = int(match[1]), int(match[2] or match[1])
        if first > last or last > 127: raise ValueError("编号范围必须在 0–127 且从小到大")
        result.update(range(first, last + 1))
    return sorted(result)


def _condition(raw: str) -> dict[str, Any]:
    item = raw.strip()
    if item in _SHORTHANDS:
        field, value = _SHORTHANDS[item]
        return {"field": field, "op": "truthy"} if value is True else {
            "field": field, "op": "eq", "value": value,
        }
    match = re.fullmatch(r"(.+?)\s*[:：]\s*[\(（](.*)[\)）]", item)
    if match:
        name = match[1].strip()
        excluded = name.endswith("排除")
        field = _ALIASES.get(name[:-2] if excluded else name, name[:-2] if excluded else name)
        if field not in _ARRAY_FIELDS: raise ValueError(f"{field} 不是编号集合字段")
        return {"field": field, "op": "disjoint" if excluded else "subset", "value": _ranges(match[2])}
    match = re.fullmatch(r"(.+?)\s*(>=|<=|!=|=|>|<)\s*(.+)", item)
    if match:
        field = _ALIASES.get(match[1].strip(), match[1].strip())
        return {"field": field, "op": _OPS[match[2]], "value": _scalar(field, match[3])}
    field = _ALIASES.get(item, item)
    if field in FIELD_NAMES:
        return {"field": field, "op": "truthy"}
    raise ValueError(f"无法识别条件：{item}")


def _filter_rule(text: str) -> dict[str, Any]:
    groups = []
    for group in _split_top(text, ";；"):
        alternatives = [_condition(item) for item in _split_top(group, ",，")]
        groups.append(alternatives[0] if len(alternatives) == 1 else {"any": alternatives})
    return groups[0] if len(groups) == 1 else {"all": groups}


def parse_chinese_template(path: Path, kind: str) -> dict[str, Any]:
    rows = Path(path).read_text(encoding="utf-8-sig").splitlines()
    properties: dict[str, str] = {}
    body: list[str] = []
    in_body = False
    for line in rows:
        line = line.strip()
        if not line or line.startswith("#"): continue
        if line in {"规则:", "规则：", "条件:", "条件："}:
            in_body = True; continue
        if in_body:
            body.append(line); continue
        if ":" in line: key, value = line.split(":", 1)
        elif "：" in line: key, value = line.split("：", 1)
        else: raise ValueError(f"无效模板属性：{line}")
        if key.strip() in properties: raise ValueError(f"重复模板属性：{key}")
        properties[key.strip()] = value.strip()
    expected = {"scoring": "评分版本", "filter": "筛选器", "secondary-filter": "二次筛选器"}.get(kind)
    if expected is None: raise ValueError(f"不支持的模板类型：{kind}")
    if properties.get("类型") != expected: raise ValueError(f"类型必须为{expected}")
    data: dict[str, Any] = {
        "schema": f"stellarry-gnat-{kind}-v1",
        "id": properties.get("编号", ""), "label": properties.get("名称", ""),
        "description": properties.get("说明", ""),
    }
    if not body: raise ValueError("缺少规则或条件")
    if kind == "scoring":
        data["base_score"] = int(properties.get("基础分", "0"))
        grades = []
        for item in _split_top(properties.get("等级", ""), ",，"):
            match = re.fullmatch(r"(.+?)\s*[:：]\s*(-?\d+)", item)
            if not match: raise ValueError(f"无效等级：{item}")
            grades.append({"name": match[1].strip(), "minimum": int(match[2])})
        data["grades"] = grades
        rules = []
        for line in body:
            for clause in _split_top(line, ";；"):
                for item in _split_top(clause, ",，"):
                    match = re.fullmatch(r"(.+?)\s*([+-]\d+)", item)
                    if not match: raise ValueError(f"评分规则必须以 +整数 或 -整数 结尾：{item}")
                    rules.append({"name": match[1].strip(), "points": int(match[2]),
                                  "when": _condition(match[1])})
        data["rules"] = rules
    else:
        data["scoring_profile"] = properties.get("评分版本", "")
        if kind == "secondary-filter":
            data["primary_filter"] = properties.get("一次筛选器", "")
        else:
            data["minimum_score"] = int(properties.get("最低分", "-100"))
        data["rule"] = _filter_rule("；".join(body))
    return data


__all__ = ["FIELD_NAMES", "parse_chinese_template"]
