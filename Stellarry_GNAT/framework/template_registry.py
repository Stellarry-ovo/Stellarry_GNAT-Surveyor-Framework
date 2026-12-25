from __future__ import annotations

import json
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

class TemplateValidationError(ValueError):
    """A framework file is valid JSON but cannot be executed by this generator."""


_ID = re.compile(r"^[a-z0-9][a-z0-9._-]{1,63}$")
_OPS = {
    "eq", "ne", "gt", "gte", "lt", "lte", "in", "not_in",
    "truthy", "falsy", "disjoint", "subset",
}
_FLAG_NAMES = (
    "base stormless sentinel_low sentinel_high day_fog_full day_fog_partial sea grass "
    "water_8 water_5 water_3 no_titan_worm has_moon true_moon terrain_5 terrain_3 "
    "normal_fauna no_evil_swarm non_hostile_system tree_1 tree_2 treeless "
    "constant_rainbow sea_crystals light_sand "
    "rings foam_emission giant_compensation flying_worm night_hazard filter_76 "
    "filter_minor filter_severe filter_hell black_sand bubble_climate terrain_humid "
    "terrain_weather_10"
).split()
_FLAG_FIELDS = {name: 1 << index for index, name in enumerate(_FLAG_NAMES)}
ALL_SCORING_PROFILES = "*"
FILTER_FIELDS = frozenset({
    "score", "raw_score", "grade", "category", "score_with_grass",
    "lush_hqtree_numbers",
    "grass_colour_family", "leaf_colour_family", "sand_colour_family",
    "grass_source_index", "water_colour_index", "day_colour_index",
    "dusk_colour_index", "night_colour_index", "screen_filter_index",
    "storm_screen_filter_index", "biome_subtype", "planet_size",
    "terrain_setting_index", "weather_index", "storm_frequency",
    "weather_intensity", "sea_level", "sentinel_standard_level",
    "rainbow_type", "foam_emission_enum", "water_murkiness",
    "water_emission_enum", "conflict_level", "system_sun_count",
    "moon_count", "dead_moon_count", "underwater_decoration_display",
    "tree_bonus", "has_sandworms", "has_scrap", "in_abandoned_system",
    "in_empty_system", "in_gas_giant_system", "weather_extreme",
    "special_fauna", "has_moon", "true_moon", "has_rings",
    "in_pirate_system", "treeless_compensation", "bubble_climate_present",
    "light_solid_sand", "black_sand", "sea_crystals",
    "flying_worm_present", "night_hazard_drain", "bone_dragon",
    "ordinary_titan_worm", "evil_swarm_present", "water_active",
    "constant_rainbow",
} | {f"flags.{x}" for x in _FLAG_FIELDS})
SCORING_FIELDS = frozenset({"category"} | {f"flags.{x}" for x in _FLAG_FIELDS})
SYSTEM_FIELDS = SCORING_FIELDS | {
    "native_space_sky_colour_set_raw", "native_space_sky_colour_index", "native_system_sun_count",
    "grass_primary_colour_family", "leaf_primary_colour_family", "leaf_secondary_colour_family",
    "conflict_level_raw", "moon_count", "weather_index", "water_active", "has_rings",
    "underwater_decoration_index",
    "floral_tree_numbers", "category_tree_numbers", "category_static_resource_ids",
    "grass_primary_exact_colour_id", "grass_alt_primary_colour_family",
    "grass_alt_primary_exact_colour_id", "native_day_sky_family",
    "atmosphere_fog_primary_family", "sentinel_difficulty_reference_enum",
    "water_style_index", "planet_class", "star_type", "is_moon", "can_own_moons",
    "fauna_generated_butterfly", "fauna_generated_butterflock",
    "fauna_generated_large_butterfly", "fauna_generated_weird_butterfly",
    "fauna_generated_any_butterfly",
}

FILTER_FIELDS = FILTER_FIELDS | SYSTEM_FIELDS
SCORING_FIELDS = SYSTEM_FIELDS

_ZH_FLAG_ALIASES = {
    "基础分": "base", "无风暴": "stormless", "低警戒": "sentinel_low",
    "普通警戒": "sentinel_high", "高护卫": "sentinel_high",
    "天色雾色满分": "day_fog_full", "天色雾色部分分": "day_fog_partial",
    "有海": "sea", "草色": "grass", "水色满分": "water_8",
    "水色五分": "water_5", "水色三分": "water_3", "无泰坦蠕虫": "no_titan_worm",
    "有卫星": "has_moon", "真卫星": "true_moon", "地形五分": "terrain_5",
    "地形三分": "terrain_3", "湿润地形补分": "terrain_humid",
    "天气地形补分": "terrain_weather_10", "普通动物": "normal_fauna",
    "无邪恶虫群": "no_evil_swarm", "非敌对星系": "non_hostile_system",
    "树木一分": "tree_1", "树木两分": "tree_2", "无树补偿": "treeless",
    "泡泡气候补偿": "bubble_climate", "常驻彩虹": "constant_rainbow",
    "海面水晶": "sea_crystals", "浅色沙滩": "light_sand", "星环": "rings",
    "发光海岸": "foam_emission", "巨型星球补偿": "giant_compensation",
    "飞行蠕虫": "flying_worm", "飞行蠕虫扣分": "flying_worm",
    "飞行蠕虫（含眼型）扣分": "flying_worm",
    "夜间危害扣分": "night_hazard", "76滤镜扣分": "filter_76",
    "轻微滤镜扣分": "filter_minor", "严重滤镜扣分": "filter_severe",
    "地狱滤镜扣分": "filter_hell", "黑沙扣分": "black_sand",
}
_ZH_FILTER_FIELDS = {
    "评分": "score", "原始评分": "raw_score", "补草色评分": "score_with_grass",
    "评级": "grade", "乐土类型": "category", "树号": "lush_hqtree_numbers",
    "草色": "grass_colour_family", "树叶色": "leaf_colour_family",
    "沙色": "sand_colour_family", "草色索引": "grass_source_index",
    "水色索引": "water_colour_index", "昼间颜色索引": "day_colour_index",
    "黄昏颜色索引": "dusk_colour_index", "夜间颜色索引": "night_colour_index",
    "滤镜索引": "screen_filter_index", "风暴滤镜索引": "storm_screen_filter_index",
    "生态子类型": "biome_subtype", "星球大小": "planet_size",
    "地形类型索引": "terrain_setting_index", "天气类型索引": "weather_index",
    "风暴频率": "storm_frequency", "天气强度": "weather_intensity",
    "海平面": "sea_level", "护卫等级": "sentinel_standard_level",
    "彩虹类型": "rainbow_type", "海岸发光类型": "foam_emission_enum",
    "水体浑浊度": "water_murkiness", "水体发光类型": "water_emission_enum",
    "冲突等级": "conflict_level", "太阳数量": "system_sun_count",
    "卫星数量": "moon_count", "死亡卫星数量": "dead_moon_count",
    "海底类型": "underwater_decoration_display", "树木加分": "tree_bonus",
    "有泰坦蠕虫": "has_sandworms", "有废料": "has_scrap",
    "废弃星系": "in_abandoned_system", "空星系": "in_empty_system",
    "气态巨星星系": "in_gas_giant_system", "极端天气": "weather_extreme",
    "特殊动物": "special_fauna", "有卫星": "has_moon",
    "真卫星": "true_moon", "有星环": "has_rings",
    "海盗星系": "in_pirate_system", "无树补偿": "treeless_compensation",
    "泡泡气候补偿": "bubble_climate_present", "浅色沙滩": "light_solid_sand",
    "黑沙": "black_sand", "海面水晶": "sea_crystals",
    "飞天蠕虫": "flying_worm_present", "夜间危害": "night_hazard_drain",
    "骨龙": "bone_dragon", "普通泰坦蠕虫": "ordinary_titan_worm",
    "邪恶虫群": "evil_swarm_present", "有水体": "water_active",
    "常驻彩虹": "constant_rainbow",
}
_ZH_COLOUR_VALUES = {
    "白草": ("grass_colour_family", "White / pale neutral"),
    "粉草": ("grass_colour_family", "Pink / magenta"),
    "绿草": ("grass_colour_family", "Green"),
    "黄草": ("grass_colour_family", "Yellow"),
    "白树": ("leaf_colour_family", "White / pale neutral"),
    "粉树": ("leaf_colour_family", "Pink / magenta"),
    "绿树": ("leaf_colour_family", "Green"),
    "黄树": ("leaf_colour_family", "Yellow"),
    "黑草": ("grass_colour_family", "Black / very dark"),
    "灰草": ("grass_colour_family", "Grey / neutral"),
    "红草": ("grass_colour_family", "Red"),
    "橙草": ("grass_colour_family", "Orange"),
    "青草": ("grass_colour_family", "Cyan"),
    "蓝草": ("grass_colour_family", "Blue"),
    "紫草": ("grass_colour_family", "Purple"),
    "黑树": ("leaf_colour_family", "Black / very dark"),
    "灰树": ("leaf_colour_family", "Grey / neutral"),
    "红树": ("leaf_colour_family", "Red"),
    "橙树": ("leaf_colour_family", "Orange"),
    "青树": ("leaf_colour_family", "Cyan"),
    "蓝树": ("leaf_colour_family", "Blue"),
    "紫树": ("leaf_colour_family", "Purple"),
    "黑沙": ("sand_colour_family", "Black / very dark"),
    "白沙": ("sand_colour_family", "White / pale neutral"),
    "灰沙": ("sand_colour_family", "Grey / neutral"),
    "红沙": ("sand_colour_family", "Red"),
    "橙沙": ("sand_colour_family", "Orange"),
    "黄沙": ("sand_colour_family", "Yellow"),
    "绿沙": ("sand_colour_family", "Green"),
    "青沙": ("sand_colour_family", "Cyan"),
    "蓝沙": ("sand_colour_family", "Blue"),
    "紫沙": ("sand_colour_family", "Purple"),
    "粉沙": ("sand_colour_family", "Pink / magenta"),
}

_ZH_FILTER_FIELDS.update({
    "主草色":"grass_primary_colour_family", "主树色":"leaf_primary_colour_family",
    "副树色":"leaf_secondary_colour_family", "海底装饰号":"underwater_decoration_index",
    "原生冲突等级":"conflict_level_raw", "恒星数量":"native_system_sun_count",
    "宇宙背景色表":"native_space_sky_colour_set_raw", "宇宙背景色表索引":"native_space_sky_colour_index",
    "浮花树号":"floral_tree_numbers", "树号":"category_tree_numbers",
    "类别静态资源号":"category_static_resource_ids",
    "主草精确色号":"grass_primary_exact_colour_id", "副草色":"grass_alt_primary_colour_family",
    "副草精确色号":"grass_alt_primary_exact_colour_id", "白天天空色":"native_day_sky_family",
    "主雾色":"atmosphere_fog_primary_family", "护卫难度引用枚举":"sentinel_difficulty_reference_enum",
    "水体样式号":"water_style_index", "星球生成上下文类别":"planet_class",
    "恒星类型号":"star_type", "是卫星":"is_moon", "可拥有卫星":"can_own_moons",
    "普通蝶存在":"fauna_generated_butterfly", "蝶群存在":"fauna_generated_butterflock",
    "大型蝶存在":"fauna_generated_large_butterfly", "怪异蝶存在":"fauna_generated_weird_butterfly",
    "任一蝶形生物存在":"fauna_generated_any_butterfly",
})
_NUMERIC_FILTER_FIELDS = {
    "underwater_decoration_index", "conflict_level_raw", "native_system_sun_count",
    "native_space_sky_colour_set_raw", "native_space_sky_colour_index",
    "grass_primary_exact_colour_id", "grass_alt_primary_exact_colour_id",
    "water_style_index", "planet_class", "star_type",
    "score", "raw_score", "score_with_grass", "grass_source_index",
    "water_colour_index", "day_colour_index", "dusk_colour_index",
    "night_colour_index", "screen_filter_index", "storm_screen_filter_index",
    "biome_subtype", "planet_size", "terrain_setting_index", "weather_index",
    "storm_frequency", "weather_intensity", "sea_level",
    "sentinel_standard_level", "rainbow_type", "foam_emission_enum",
    "sentinel_difficulty_reference_enum",
    "water_murkiness", "water_emission_enum", "conflict_level",
    "system_sun_count", "moon_count", "dead_moon_count", "tree_bonus",
}
_BOOLEAN_FILTER_FIELDS = {
    "has_sandworms", "has_scrap", "in_abandoned_system", "in_empty_system",
    "in_gas_giant_system", "weather_extreme", "special_fauna", "has_moon",
    "true_moon", "has_rings", "in_pirate_system", "treeless_compensation",
    "bubble_climate_present", "light_solid_sand", "black_sand", "sea_crystals",
    "flying_worm_present", "night_hazard_drain", "bone_dragon",
    "ordinary_titan_worm", "evil_swarm_present", "water_active",
    "constant_rainbow",
    "is_moon", "can_own_moons", "fauna_generated_butterfly",
    "fauna_generated_butterflock", "fauna_generated_large_butterfly",
    "fauna_generated_weird_butterfly", "fauna_generated_any_butterfly",
}
_ZH_CATEGORIES = {
    name: name for name in (
        "标A", "标B", "遗迹", "泡泡", "浮岛", "浮花", "巨树", "海花",
        "稀蘑", "繁蘑", "石头", "故障", "寄生", "沼泽", "丛林",
    )
}


def _clean_txt_lines(text: str) -> list[str]:
    return [
        line.strip() for line in text.replace("；", ";").splitlines()
        if line.strip() and not line.lstrip().startswith(("#", "//"))
    ]


def _parse_int_list(value: str) -> list[int]:
    result: set[int] = set()
    for part in re.split(r"[,，、\s]+", value.strip()):
        if not part:
            continue
        match = re.fullmatch(r"(-?\d+)\s*[-~～]\s*(-?\d+)", part)
        if match:
            start, end = map(int, match.groups())
            result.update(range(min(start, end), max(start, end) + 1))
        elif re.fullmatch(r"-?\d+", part):
            result.add(int(part))
        else:
            raise TemplateValidationError(f"无法识别的数字或范围：{part}")
    return sorted(result)


def _txt_metadata(lines: list[str]) -> tuple[dict[str, str], dict[str, list[str]]]:
    metadata: dict[str, str] = {}
    sections: dict[str, list[str]] = {}
    section = ""
    for line in lines:
        heading = re.fullmatch(r"\[(.+)]", line)
        if heading:
            section = heading.group(1).strip()
            sections.setdefault(section, [])
            continue
        if section:
            sections[section].extend(x.strip() for x in line.split(";") if x.strip())
            continue
        match = re.match(r"([^:=：]+)\s*[:=：]\s*(.*)", line)
        if not match:
            raise TemplateValidationError(f"模板头部无法识别：{line}")
        metadata[match.group(1).strip()] = match.group(2).strip()
    return metadata, sections


def _parse_scoring_txt(text: str) -> dict[str, Any]:
    metadata, sections = _txt_metadata(_clean_txt_lines(text))
    if metadata.get("类型") != "评分版本":
        raise TemplateValidationError("评分模板的“类型”必须写为“评分版本”")
    identifier = metadata.get("编号", "")
    rules = []
    for expression in sections.get("评分项", []):
        match = re.fullmatch(r"(.+?)\s*([+-]\s*\d+)", expression)
        if not match:
            raise TemplateValidationError(f"评分项应写为“名称+分数”或“名称-分数”：{expression}")
        label = match.group(1).strip()
        flag = _ZH_FLAG_ALIASES.get(label)
        condition = {"field": f"flags.{flag}", "op": "truthy"} if flag else _parse_filter_condition(label)
        _validate_rule(condition, SCORING_FIELDS, set())
        points = int(match.group(2).replace(" ", ""))
        rules.append({"name": label, "points": points, "when": condition})
    grades = []
    for expression in sections.get("等级", []):
        match = re.fullmatch(r"(.+?)\s*(?:>=|≥|:|：)\s*(-?\d+)", expression)
        if not match:
            raise TemplateValidationError(f"等级应写为“名称>=最低分”：{expression}")
        grades.append({"name": match.group(1).strip(), "minimum": int(match.group(2))})
    return {
        "schema": "stellarry-gnat-scoring-v1", "id": identifier,
        "label": metadata.get("名称", identifier), "description": metadata.get("说明", ""),
        "base_score": int(metadata.get("起始分", "0")), "rules": rules, "grades": grades,
    }


def _parse_filter_condition(expression: str) -> dict[str, Any]:
    if expression in {"始终通过", "无筛选条件"}:
        return {"always": True}
    compact = re.sub(r"\s+", "", expression)
    if compact in {"白草或黄草黄树", "白草|黄草黄树"}:
        return {"any": [
            {"field": "grass_colour_family", "op": "eq", "value": "White / pale neutral"},
            {"all": [
                {"field": "grass_colour_family", "op": "eq", "value": "Yellow"},
                {"field": "leaf_colour_family", "op": "eq", "value": "Yellow"},
            ]},
        ]}
    colour = _ZH_COLOUR_VALUES.get(compact)
    if colour is not None:
        return {"field": colour[0], "op": "eq", "value": colour[1]}
    category = compact.removesuffix("乐土")
    if category in _ZH_CATEGORIES:
        return {"field": "category", "op": "eq", "value": category}
    collection_call = re.fullmatch(r"(.+?)[:：]?[\(（](.+)[\)）]", compact)
    if collection_call:
        label, raw = collection_call.groups()
        field = _ZH_FILTER_FIELDS.get(label)
        if field in {"lush_hqtree_numbers", "floral_tree_numbers",
                     "category_tree_numbers", "category_static_resource_ids"}:
            return {"field": field, "op": "subset", "value": _parse_int_list(raw)}
        raise TemplateValidationError(f"字段“{label}”不是编号集合")
    for prefix, op in (("树号仅限", "subset"), ("树号排除", "disjoint")):
        if expression.startswith(prefix):
            value = expression[len(prefix):].lstrip("=:： ")
            return {"field": "lush_hqtree_numbers", "op": op,
                    "value": _parse_int_list(value)}
    match = re.fullmatch(r"(.+?)\s*(>=|<=|!=|=|>|<|≥|≤)\s*(.+)", expression)
    if match:
        label, symbol, raw = (x.strip() for x in match.groups())
        field = _ZH_FILTER_FIELDS.get(label)
        if field is None:
            raise TemplateValidationError(f"当前版本不支持筛选字段：{label}")
        op = {">=": "gte", "≥": "gte", "<=": "lte", "≤": "lte", ">": "gt",
              "<": "lt", "=": "eq", "!=": "ne"}[symbol]
        if field in _NUMERIC_FILTER_FIELDS:
            try:
                value: Any = float(raw) if "." in raw else int(raw)
            except ValueError as error:
                raise TemplateValidationError(f"字段“{label}”需要数字：{raw}") from error
        elif field in _BOOLEAN_FILTER_FIELDS:
            values = {
                "是": True, "有": True, "真": True, "true": True, "1": True,
                "否": False, "无": False, "假": False, "false": False, "0": False,
            }
            if raw.casefold() not in values:
                raise TemplateValidationError(f"字段“{label}”应填写“是/否”或“有/无”")
            value = values[raw.casefold()]
        elif field in {"lush_hqtree_numbers", "floral_tree_numbers",
                       "category_tree_numbers", "category_static_resource_ids"}:
            value = _parse_int_list(raw)
            op = "subset" if op == "eq" else op
        elif field in {"grass_primary_colour_family", "grass_alt_primary_colour_family",
                       "leaf_primary_colour_family", "leaf_secondary_colour_family",
                       "native_day_sky_family", "atmosphere_fog_primary_family"}:
            from .chinese_templates import _scalar
            value = _scalar(field, raw)
        else:
            alias = _ZH_COLOUR_VALUES.get(raw)
            value = alias[1] if alias is not None and alias[0] == field else raw
        return {"field": field, "op": op, "value": value}
    flag = _ZH_FLAG_ALIASES.get(expression)
    if flag is not None:
        return {"field": f"flags.{flag}", "op": "truthy"}
    raise TemplateValidationError(f"无法识别的筛选条件：{expression}")


def _parse_filter_txt(text: str) -> dict[str, Any]:
    metadata, sections = _txt_metadata(_clean_txt_lines(text))
    if metadata.get("类型") != "筛选器":
        raise TemplateValidationError("筛选模板的“类型”必须写为“筛选器”")
    conditions = [_parse_filter_condition(x) for x in sections.get("条件", [])]
    if not conditions:
        raise TemplateValidationError("筛选模板缺少[条件]")
    rule = conditions[0] if len(conditions) == 1 else {"all": conditions}
    identifier = metadata.get("编号", "")
    return {
        "schema": "stellarry-gnat-filter-v1", "id": identifier,
        "label": metadata.get("名称", identifier), "description": metadata.get("说明", ""),
        "scoring_profile": metadata.get("评分版本", ""), "rule": rule,
    }


def _read_template(path: Path, kind: str) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8-sig")
    # Atomic imports are validated again as ``<id>.txt.importing`` before
    # replacement, so format detection must consider the complete suffix set.
    if ".txt" in {suffix.casefold() for suffix in path.suffixes}:
        if re.search(r"(?m)^\s*(规则|条件)\s*[:：]\s*$", text):
            from .chinese_templates import parse_chinese_template
            return parse_chinese_template(path, kind)
        return _parse_filter_txt(text) if kind == "filter" else _parse_scoring_txt(text)
    return json.loads(text)


def score_flag_bit(name: str) -> int:
    """Return the stable scoring ABI bit for one flag name."""
    try:
        return _FLAG_FIELDS[str(name)]
    except KeyError as error:
        raise TemplateValidationError(f"未知评分标志：{name}") from error


def score_flag_mask(fields: Any) -> int:
    """Build a bit mask from ``flags.<name>`` template field names."""
    mask = 0
    for field in fields:
        text = str(field)
        if text.startswith("flags."):
            mask |= score_flag_bit(text[6:])
    return mask


@dataclass(frozen=True, slots=True)
class ImportedTemplate:
    kind: str
    id: str
    label: str
    description: str
    scoring_profile: str
    data: dict[str, Any]
    path: Path
    imported: bool = True

    def supports_scoring_profile(self, identifier: str) -> bool:
        return self.scoring_profile in {str(identifier), ALL_SCORING_PROFILES}

    def accepts(self, score: int, score_flags: int, *, raw_score: int | None = None, grade: str = "", category: str = "") -> bool:
        if self.kind != "filter":
            raise TypeError("accepts is only available for filter templates")
        from .conditions import Conditions
        return Conditions({
            "score": int(score), "raw_score": int(score if raw_score is None else raw_score),
            "score_flags": int(score_flags), "grade": str(grade), "category": str(category),
        }).check(self.data["rule"])[0] is True

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "description": self.description,
            "scoringProfile": self.scoring_profile,
            "imported": self.imported,
            "deletable": True,
        }


def _normalise(source: dict[str, Any], kind: str) -> dict[str, Any]:
    if kind == "scoring" and ("scoring_items" in source or "scoring_systems" in source):
        from .shared_scoring_items import expand_scoring_items
        from .scoring_systems import validate_systems
        try:
            data = expand_scoring_items(source)
            validate_systems(data, _validate_rule, SYSTEM_FIELDS)
            return data
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise TemplateValidationError(f"多体系评分模板无效：{exc}") from exc
    if "scoring_systems" in source:
        raise TemplateValidationError("多体系评分需要共享评分项")
    return source


def _validate_rule(node: Any, fields: frozenset[str], used: set[str]) -> None:
    if not isinstance(node, dict) or not node:
        raise TemplateValidationError("规则必须是非空对象")
    if "always" in node:
        if len(node) != 1 or node["always"] is not True:
            raise TemplateValidationError("always 规则必须写为 {\"always\": true}")
        return
    branches = [key for key in ("all", "any", "not") if key in node]
    if branches:
        if len(branches) != 1 or len(node) != 1:
            raise TemplateValidationError("组合规则一次只能使用 all、any 或 not 之一")
        key = branches[0]
        children = node[key]
        if key == "not":
            _validate_rule(children, fields, used)
        elif not isinstance(children, list) or not children:
            raise TemplateValidationError(f"{key} 必须包含至少一条规则")
        else:
            for child in children:
                _validate_rule(child, fields, used)
        return
    field = str(node.get("field", ""))
    op = str(node.get("op", ""))
    if field not in fields:
        raise TemplateValidationError(f"当前版本不支持字段：{field or '（空）'}")
    if op not in _OPS:
        raise TemplateValidationError(f"不支持的判断方式：{op or '（空）'}")
    if op not in {"truthy", "falsy"} and "value" not in node:
        raise TemplateValidationError(f"字段 {field} 的 {op} 判断缺少 value")
    if op in {"in", "not_in", "disjoint", "subset"} and not isinstance(node.get("value"), list):
        raise TemplateValidationError(f"字段 {field} 的 {op} 值必须是数组")
    used.add(field)


def _field(context: dict[str, Any], name: str) -> Any:
    if name.startswith("flags."):
        bit = _FLAG_FIELDS[name[6:]]
        return bool(int(context.get("score_flags", 0)) & bit)
    if name == "score_with_grass":
        return int(context.get("score", 0)) + (0 if _field(context, "flags.grass") else 8)
    return context.get(name)


_COLOUR_ALIASES = {
    "Black": "Black / very dark", "White": "White / pale neutral",
    "Grey": "Grey / neutral", "Gray": "Grey / neutral",
    "Pink": "Pink / magenta",
}
_NATIVE_SKY_ALIASES = {
    "Yellow": "Yellow / Gold", "Orange": "Orange / Gold",
    "Purple": "Purple / Pink", "Grey": "Grey / Neutral",
    "Gray": "Grey / Neutral", "White": "White / pale",
}
_FOG_ALIASES = {
    "Black": "Dark / Unusual", "White": "White / Pale",
    "Grey": "Grey / Neutral", "Gray": "Grey / Neutral",
    "Orange": "Orange / Red", "Yellow": "Yellow / Gold",
    "Purple": "Purple / Pink", "Pink": "Purple / Pink",
}
_FIELD_VALUE_ALIASES = {
    "grass_colour_family": _COLOUR_ALIASES,
    "leaf_colour_family": _COLOUR_ALIASES,
    "grass_primary_colour_family": _COLOUR_ALIASES,
    "grass_alt_primary_colour_family": _COLOUR_ALIASES,
    "leaf_primary_colour_family": _COLOUR_ALIASES,
    "leaf_secondary_colour_family": _COLOUR_ALIASES,
    "native_day_sky_family": _NATIVE_SKY_ALIASES,
    "atmosphere_fog_primary_family": _FOG_ALIASES,
}


def _canonical_value(field: str, value: Any) -> Any:
    aliases = _FIELD_VALUE_ALIASES.get(field)
    if aliases is None or not isinstance(value, str):
        return value
    return aliases.get(value, value)


def _canonical_operand(field: str, op: str, value: Any) -> Any:
    if op in {"in", "not_in", "subset", "disjoint"} and isinstance(value, (list, tuple)):
        return [_canonical_value(field, item) for item in value]
    return _canonical_value(field, value)


def evaluate_rule(node: dict[str, Any] | list[Any], context: dict[str, Any]) -> bool:
    # Stored legacy templates may represent an ``all`` group as a bare array.
    if isinstance(node, list):
        return all(evaluate_rule(child, context) for child in node)
    if not isinstance(node, dict):
        raise TemplateValidationError("运行时规则节点必须是对象或规则数组")
    if node.get("always") is True and len(node) == 1:
        return True
    if "all" in node:
        return all(evaluate_rule(child, context) for child in node["all"])
    if "any" in node:
        return any(evaluate_rule(child, context) for child in node["any"])
    if "not" in node:
        return not evaluate_rule(node["not"], context)
    field = str(node["field"])
    op = str(node["op"])
    left = _canonical_value(field, _field(context, field))
    right = _canonical_operand(field, op, node.get("value"))
    if op == "eq":
        return left == right
    if op == "ne":
        return left != right
    if left is None and op in {"gt", "gte", "lt", "lte", "in", "not_in"}:
        return False
    if op == "gt":
        return left > right
    if op == "gte":
        return left >= right
    if op == "lt":
        return left < right
    if op == "lte":
        return left <= right
    if op == "in":
        return left in right
    if op == "not_in":
        return left not in right
    if op == "truthy":
        return bool(left)
    if op == "falsy":
        return not bool(left)
    if op == "disjoint":
        # Missing/not-applicable native arrays fail closed.  This is important
        # for HQTREE: an empty list is a valid resolved value, while ``None``
        # means the generator did not prove the requested field.
        if left is None or isinstance(left, (str, bytes)):
            return False
        try:
            return set(left).isdisjoint(right)
        except TypeError as exc:
            raise TemplateValidationError("disjoint 两侧必须是可迭代值") from exc
    if op == "subset":
        if left is None or isinstance(left, (str, bytes)):
            return False
        try:
            return bool(left) and set(left).issubset(right)
        except TypeError as exc:
            raise TemplateValidationError("subset 两侧必须是可迭代值") from exc
    raise TemplateValidationError(f"不支持的运行时判断方式：{op}")


class FrameworkRegistry:
    def __init__(self, builtins_dir: Path, user_dir: Path) -> None:
        self.builtins_dir = Path(builtins_dir)
        self.user_dir = Path(user_dir)
        self.user_dir.mkdir(parents=True, exist_ok=True)
        self._items: dict[str, dict[str, ImportedTemplate]] = {"filter": {}, "scoring": {}}
        self._load_warnings: list[str] = []
        self.reload()

    def reload(self) -> None:
        self._items = {"filter": {}, "scoring": {}}
        self._load_warnings = []
        for imported, root in ((False, self.builtins_dir), (True, self.user_dir)):
            for kind in ("filter", "scoring"):
                folder = root / ("filters" if kind == "filter" else "scoring")
                if not folder.is_dir():
                    continue
                # Built-in filters may be grouped by scoring-profile directory.
                # User imports remain compatible whether they are flat or
                # grouped in the same way.
                # Prefer the normalized JSON template when a legacy TXT file
                # with the same id is still present.  This lets framework
                # updates replace older TXT definitions without deleting user
                # files during migration.
                paths = sorted(folder.rglob("*.json")) + sorted(folder.rglob("*.txt"))
                for path in paths:
                    try:
                        item = self.validate_file(path, kind, imported=imported)
                    except TemplateValidationError as error:
                        if not imported:
                            raise
                        self._load_warnings.append(f"已忽略无效用户模板 {path}: {error}")
                        continue
                    if item.id in self._items[kind]:
                        if imported:
                            previous = self._items[kind][item.id]
                            self._load_warnings.append(
                                f"已忽略重复模板 {item.id}: {path}"
                                f"（已加载 {previous.path}）"
                            )
                        continue
                    self._items[kind][item.id] = item

    @property
    def load_warnings(self) -> tuple[str, ...]:
        """返回本次加载中被隔离的用户模板。

        内置模板损坏仍会终止启动；用户目录中的手工拷贝、重复或半写文件
        不应让整个 UI 无法启动。
        """
        return tuple(self._load_warnings)

    def validate_file(self, path: Path, kind: str, *, imported: bool = True) -> ImportedTemplate:
        path = Path(path)
        if path.stat().st_size > 256 * 1024:
            raise TemplateValidationError("模板文件不能超过 256KB")
        try:
            source = _read_template(path, kind)
        except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as error:
            if isinstance(error, TemplateValidationError):
                raise
            raise TemplateValidationError(f"无法读取模板：{error}") from error
        if not isinstance(source, dict):
            raise TemplateValidationError("模板顶层必须是对象")
        data = _normalise(source, kind)
        if data.get("schema") != f"stellarry-gnat-{kind}-v1":
            raise TemplateValidationError("模板 schema 或格式类型不受支持")
        identifier, label = str(data.get("id", "")), str(data.get("label", "")).strip()
        if not _ID.fullmatch(identifier):
            raise TemplateValidationError("模板 id 只能使用 2–64 位小写字母、数字、点、横线或下划线")
        if not label or len(label) > 32:
            raise TemplateValidationError("模板名称必须为 1–32 个字符")
        used: set[str] = set()
        if kind == "filter":
            _validate_rule(data.get("rule"), FILTER_FIELDS, used)
            scoring_profile = str(data.get("scoring_profile", ""))
            if not scoring_profile:
                raise TemplateValidationError("筛选器缺少 scoring_profile")
        else:
            rules = data.get("rules")
            if not isinstance(rules, list) or not rules:
                raise TemplateValidationError("评分模板必须包含非空 rules 数组")
            for index, rule in enumerate(rules, 1):
                if not isinstance(rule, dict) or type(rule.get("points")) is not int:
                    raise TemplateValidationError(f"第 {index} 个评分项缺少整数 points")
                _validate_rule(rule.get("when"), SYSTEM_FIELDS if "scoring_items" in data else SCORING_FIELDS, used)
            self._validate_grades(data.get("grades"))
            for system in data.get("scoring_systems", ()):
                _validate_rule(system["applicable_when"], SYSTEM_FIELDS, used)
                _validate_rule(system["scan_when"], SYSTEM_FIELDS, used)
            scoring_profile = identifier
        data["required_fields"] = sorted(used)
        return ImportedTemplate(kind, identifier, label, str(data.get("description", "")), scoring_profile, data, path, imported)

    @staticmethod
    def _validate_grades(grades: Any) -> None:
        if not isinstance(grades, list) or not 2 <= len(grades) <= 10:
            raise TemplateValidationError("等级数量必须为 2–10 个")
        previous = None
        names: set[str] = set()
        for item in grades:
            if not isinstance(item, dict) or not str(item.get("name", "")).strip() or type(item.get("minimum")) is not int:
                raise TemplateValidationError("每个等级必须包含 name 与整数 minimum")
            name, minimum = str(item["name"]).strip(), int(item["minimum"])
            if "color" in item and not re.fullmatch(r"#[\da-fA-F]{6}", str(item["color"])):
                raise TemplateValidationError("等级颜色应为 #RRGGBB")
            if name in names or len(name) > 8:
                raise TemplateValidationError("等级名称必须唯一且不超过 8 个字符")
            if previous is not None and minimum >= previous:
                raise TemplateValidationError("等级最低分必须从高到低排列")
            names.add(name); previous = minimum

    def list(self, kind: str) -> tuple[ImportedTemplate, ...]:
        return tuple(self._items[kind].values())

    def get(self, kind: str, identifier: str) -> ImportedTemplate:
        try:
            return self._items[kind][str(identifier)]
        except KeyError as error:
            raise TemplateValidationError("所选模板不存在或不可用") from error

    def import_file(self, path: Path, kind: str) -> ImportedTemplate:
        source = Path(path)
        candidate = self.validate_file(source, kind)
        if candidate.id in self._items[kind]:
            raise TemplateValidationError(f"模板 ID 已存在：{candidate.id}")
        suffix = source.suffix.casefold()
        if suffix not in {".txt", ".json"}:
            raise TemplateValidationError("模板文件必须为中文 TXT 或兼容 JSON")
        destination = self.user_dir / ("filters" if kind == "filter" else "scoring") / f"{candidate.id}.json"
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = destination.with_suffix(destination.suffix + ".importing")
        try:
            temporary.write_text(json.dumps(candidate.data, ensure_ascii=False, indent=2), encoding="utf-8")
            # 在替换正式文件前再验证一次，避免关闭窗口或存储异常
            # 留下不完整模板，导致下次启动失败。
            self.validate_file(temporary, kind)
            os.replace(temporary, destination)
            self.reload()
        finally:
            temporary.unlink(missing_ok=True)
        return self.get(kind, candidate.id)

    def delete(self, kind: str, identifier: str) -> None:
        if kind not in {"filter", "scoring"}:
            raise TemplateValidationError("模板类型无效")
        item = self.get(kind, identifier)
        path = item.path.resolve()
        allowed_roots = (
            (self.builtins_dir / ("filters" if kind == "filter" else "scoring")).resolve(),
            (self.user_dir / ("filters" if kind == "filter" else "scoring")).resolve(),
        )
        if path.suffix.casefold() not in {".txt", ".json"} or not any(
            path.is_relative_to(root) for root in allowed_roots
        ):
            raise TemplateValidationError("模板文件不在可删除目录中")
        try:
            path.unlink()
        except OSError as error:
            raise TemplateValidationError(f"无法删除模板文件：{error}") from error
        self.reload()

    def evaluate_filter(self, identifier: str, context: dict[str, Any], grades=None) -> bool:
        from .conditions import Conditions
        from .grade_predicates import lower_grade_predicates
        from .scoring_systems import project_fields
        item = self.get("filter", identifier)
        facts = dict(context)
        project_fields(facts)
        rule = item.data["rule"]
        if grades:
            rule = lower_grade_predicates(rule, grades)
        return Conditions(facts).check(rule)[0] is True

    def accepts(self, identifier: str, *, score: int, raw_score: int, score_flags: int, grade: str = "", category: str = "") -> bool:
        return self.evaluate_filter(identifier, {"score": int(score), "raw_score": int(raw_score), "score_flags": int(score_flags), "grade": str(grade), "category": str(category)})

    def score(self, identifier: str, *, score_flags: int | None = None, category: str = "",
              context=None, requested=None, grades=None) -> tuple[int, str]:
        from .scoring_systems import score_system
        item = self.get("scoring", identifier)
        facts = dict(context or {})
        if score_flags is not None:
            facts["score_flags"] = int(score_flags)
        if category:
            facts["category"] = category
        scored = score_system(item.data, facts, grades or item.data["grades"], requested)
        return scored["score"], scored["grade"]

    def required_score_flag_mask(self, identifier: str) -> int:
        item = self.get("scoring", identifier)
        return score_flag_mask(item.data.get("required_fields", ()))

    @staticmethod
    def required_score_flag_mask_for_name(name: str) -> int:
        return score_flag_bit(name)
