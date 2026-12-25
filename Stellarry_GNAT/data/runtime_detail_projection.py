from __future__ import annotations

import re
import struct
from pathlib import Path
from typing import Any

from ..framework.runtime_scoring import project_runtime_score_flags, project_surface_colours
from ..framework.conditions import Conditions
from .native_catalogue import project_runtime_catalogue_fields
from .appearance_assets import grass_records, grass_texture_records


ROOT = Path(__file__).resolve().parents[2]

BIOMES = (
    "繁茂", "剧毒", "灼热", "辐射", "冰冻", "荒芜", "死亡", "怪异",
    "红色异常", "绿色异常", "蓝色异常", "测试", "沼泽", "熔岩",
    "水世界", "气态巨星", "全部",
)
LUSH_SUBTYPES = {
    1: "标A", 2: "标B", 3: "遗迹", 7: "泡泡", 13: "浮岛", 14: "浮花",
    15: "巨树", 19: "海花", 20: "稀蘑", 21: "繁蘑", 22: "石头",
    23: "故障", 24: "寄生", 25: "沼泽", 27: "丛林",
}
SUBTYPES = (
    "无", "标准", "高品质", "结构", "光束", "六边形", "分形立方体", "泡泡",
    "碎片", "轮廓", "外壳", "骨刺", "线框", "水培花园", "巨型植物",
    "巨型繁茂", "巨型环", "巨型岩石", "巨型灼热", "巨型剧毒", "变体 A",
    "变体 B", "变体 C", "变体 D", "寄生", "沼泽", "熔岩", "世界",
    "重混 A", "重混 B", "重混 C", "重混 D",
)
PLANET_CLASSES = ("Default（常规生成上下文）", "Initial（初始生成）", "InInitialSystem（初始星系上下文）")
PLANET_SIZES = ("大型星球", "中型星球", "小型星球", "卫星", "巨型星球")
STAR_TYPES = ("黄星", "绿星", "蓝星", "红星", "紫星")
WEATHER_TYPES = (
    "晴朗", "沙尘", "湿润", "降雪", "剧毒", "灼热", "辐射", "红色天气",
    "绿色天气", "蓝色天气", "沼泽", "熔岩", "泡泡", "怪异", "火焰",
    "寒冷晴朗", "气态巨星",
)
SENTINELS = ("低警戒", "常规", "高警戒／主动攻击", "腐化")
RAINBOWS = ("常驻", "偶尔", "仅风暴", "无")
EMISSIONS = ("无", "常亮", "脉冲", "仅夜间")
HAZARD_CONTEXTS = ("环境", "水中", "洞穴", "风暴", "夜间", "深水")
LIFE_LEVELS = ("无", "稀少", "中等", "丰富")
RESOURCE_LEVELS = ("较少", "丰富")
ATMOSPHERE_TYPES = ("无大气层", "正常大气层")
BUILDING_LEVELS = (
    "无建筑", "稀少", "中等", "完整", "异常", "半异常", "水世界", "气态巨星",
)
RACES = ("科尔瓦克斯贸易者", "维吉恩战士", "吉克探险者", "机械族", "阿特拉斯", "外交种族", "异域种族", "无", "建造者")
SYSTEM_CLASSES = ("常规", "初始", "异常", "游戏起始")
TRADING_CLASSES = ("采矿", "高科技", "贸易", "制造", "融合", "科学", "发电")
WEALTH_CLASSES = ("贫困", "中等", "富裕", "海盗")

PALETTE_NAMES = (
    "Grass", "Plant", "Leaf", "Wood", "Rock", "Stone", "Crystal", "Sand",
    "Dirt", "Metal", "Paint", "Plastic", "Fur", "Scale", "Feather", "Water",
    "Cloud", "Sky", "Space", "Underbelly", "Undercoat", "Snow", "SkyHorizon",
    "SkyFog", "SkyHeightFog", "SkySunset", "SkyNight", "WaterNear", "SpaceCloud",
    "SpaceBottom", "SpaceSolar", "SpaceLight", "Warrior", "Scientific", "Trader",
    "WarriorAlt", "ScientificAlt", "TraderAlt", "RockSaturated", "RockLight",
    "RockDark", "PlanetRing", "Custom_Head", "Custom_Torso", "Custom_Chest_Armour",
    "Custom_Backpack", "Custom_Arms", "Custom_Hands", "Custom_Legs", "Custom_Feet",
    "Cave", "GrassAlt", "BioShip_Body", "BioShip_Underbelly", "BioShip_Cockpit",
    "SailShip_Sails", "Freighter", "FreighterPaint", "PirateBase", "PirateAlt",
    "SpaceStationBase", "SpaceStationAlt", "SpaceStationLights", "DeepWaterBioLum",
)

CREATURE_NAMES = {
    "TRICERATOPS": "植食龙／三角龙", "ARTHROPOD": "水晶虫族",
    "FLYINGSNAKE": "飞天蠕虫", "HORROR_PET": "眼型飞天沙虫",
    "SANDWORM": "泰坦蠕虫", "BIRD": "飞鸟",
    "FISH": "鱼类", "FISHFLOCK": "鱼群", "SHARK": "鲨鱼", "COW": "牛型生物",
    "CAT": "猫型生物", "RODENT": "啮齿型生物", "ANTELOPE": "羚羊型生物",
    "DRILL": "钻地异形", "PLOUGH": "犁地异形", "BLOB": "团块生物",
}

_STATIC_RESOURCE_BY_SUBTYPE = {
    13: ("/ROCKY/ROCKOBJECTSFULL.MBIN", (1, 2, 3, 4, 5)),
    15: ("/LUSH/LUSHBIGPROPSOBJECTSFULL.MBIN", (6, 12, 13, 14)),
    20: ("/LUSH/LUSHROOMAOBJECTS.MBIN", (7, 8, 9)),
    21: ("/LUSH/LUSHROOMBOBJECTS.MBIN", (10, 11)),
}
_BUTTERFLY_FIELDS = {
    "BUTTERFLY": "fauna_generated_butterfly",
    "BUTTERFLOCK": "fauna_generated_butterflock",
    "LARGEBUTTERFLY": "fauna_generated_large_butterfly",
    "WEIRDBUTTERFLY": "fauna_generated_weird_butterfly",
}


def _enum(value: Any, names: tuple[str, ...], prefix: str) -> str | None:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    name = names[number] if 0 <= number < len(names) else f"未命名 {prefix}"
    return f"{number} · {name}"


def _hex(colour: Any) -> str | None:
    if not isinstance(colour, (list, tuple)) or len(colour) < 3:
        return None
    try:
        channels = [max(0, min(255, round(float(value) * 255))) for value in colour[:3]]
    except (TypeError, ValueError):
        return None
    return "#" + "".join(f"{channel:02X}" for channel in channels)


def _normalised_hdr_hex(colour: Any) -> str | None:
    if not isinstance(colour, (list, tuple)) or len(colour) < 3:
        return None
    try:
        channels = [max(0.0, float(value)) for value in colour[:3]]
    except (TypeError, ValueError):
        return None
    peak = max(channels)
    if peak <= 0.0:
        return "#000000"
    return "#" + "".join(
        f"{max(0, min(255, round(value / peak * 255))):02X}"
        for value in channels
    )


def _decode_water_selection_record(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, str):
        return {}
    try:
        raw = bytes.fromhex(payload)
    except ValueError:
        return {}
    if len(raw) != 0x80:
        return {}

    result: dict[str, Any] = {}
    for key, offset in (
        ("caustics_colour", 0x00),
        ("emission_colour", 0x10),
        ("foam_colour", 0x20),
        ("foam_emission_colour", 0x30),
        ("scatter_colour", 0x40),
        ("transmittance_colour", 0x50),
    ):
        rgba = list(struct.unpack_from("<4f", raw, offset))
        result[key] = rgba
        result[f"{key}_hue_hex"] = _normalised_hdr_hex(rgba)
    for key, offset in (
        ("max_scatter_distance", 0x60),
        ("max_transmittance_distance", 0x64),
        ("min_scatter_distance", 0x68),
        ("min_transmittance_distance", 0x6C),
        ("selection_weighting", 0x70),
        ("subsurface_boost", 0x74),
        ("surface_absorption_multiplier", 0x78),
    ):
        result[key] = struct.unpack_from("<f", raw, offset)[0]
    return result


def _palette(item: dict[str, Any], index: int, *, system: bool = False) -> dict[str, Any] | None:
    key = "system_palettes" if system else "palettes"
    values = item.get(key)
    if not isinstance(values, list) or not 0 <= index < len(values):
        return None
    value = values[index]
    return value if isinstance(value, dict) else None


def _palette_summary(item: dict[str, Any], index: int, *, system: bool = False) -> tuple[str | None, str | None]:
    value = _palette(item, index, system=system)
    if not value:
        return None, None
    colours = value.get("colours") or []
    colour = _hex(colours[0]) if colours else None
    indices = value.get("colour_indices") or []
    detail = colour
    if indices:
        detail = f"索引 {indices[0]} · {colour or '—'}"
    return detail, colour


def _captured_colour_summary(
    item: dict[str, Any], colours_key: str, indices_key: str,
) -> tuple[str | None, str | None]:
    colours = item.get(colours_key)
    indices = item.get(indices_key)
    if not isinstance(colours, list) or not colours:
        return None, None
    colour = _hex(colours[0])
    detail = colour
    if isinstance(indices, list) and indices:
        detail = f"索引 {indices[0]} · {colour or '—'}"
    return detail, colour


def _decode_ids(payload: Any, stride: int) -> list[str]:
    if not isinstance(payload, str):
        return []
    try:
        raw = bytes.fromhex(payload)
    except ValueError:
        return []
    values: list[str] = []
    for offset in range(0, len(raw), stride):
        text = raw[offset:offset + stride].split(b"\0", 1)[0].decode("ascii", "ignore").strip()
        if text and text not in values:
            values.append(text)
    return values


def _decode_resource_hints(payload: Any) -> list[dict[str, str]]:
    if not isinstance(payload, str):
        return []
    try:
        raw = bytes.fromhex(payload)
    except ValueError:
        return []
    result: list[dict[str, str]] = []
    for offset in range(0, len(raw), 0x20):
        element = raw[offset:offset + 0x20]
        if len(element) != 0x20:
            continue
        hint = element[:0x10].split(b"\0", 1)[0].decode("ascii", "ignore").strip()
        icon = element[0x10:].split(b"\0", 1)[0].decode("ascii", "ignore").strip()
        if hint or icon:
            result.append({"hint": hint, "icon": icon})
    return result


def _decode_generated_record(payload: Any) -> dict[str, Any]:
    """Decode only fields proven by the current generator's final write-back."""
    if not isinstance(payload, str):
        return {}
    try:
        raw = bytes.fromhex(payload)
    except ValueError:
        return {}
    if len(raw) != 0x170:
        return {}

    def text(offset: int) -> str:
        return raw[offset:offset + 0x10].split(b"\0", 1)[0].decode("ascii", "ignore").strip()

    return {
        "planet_name": raw[:0x80].split(b"\0", 1)[0].decode("utf-8", "replace").strip(),
        "biome": struct.unpack_from("<I", raw, 0x80)[0],
        "biome_subtype": struct.unpack_from("<I", raw, 0x84)[0],
        "common_substance_id": text(0x88),
        "uncommon_substance_id": text(0x98),
        "rare_substance_id": text(0xA8),
        "building_level": struct.unpack_from("<I", raw, 0xB8)[0],
        "water_active": bool(raw[0x120]),
        "high_water": bool(raw[0x121]),
        "caves": bool(raw[0x122]),
        "has_rings": bool(raw[0x123]),
        "sentinel_nonzero_per_difficulty": [bool(raw[0x124 + index]) for index in range(4)],
        "sentinel_high_per_difficulty": [bool(raw[0x128 + index]) for index in range(4)],
        "sentinel_corrupt_per_difficulty": [bool(raw[0x12C + index]) for index in range(4)],
        "weather_intensity": 1 if raw[0x131] else 0,
        "generation_prime": bool(raw[0x132]),
        "terrain_setting_index": struct.unpack_from("<I", raw, 0x134)[0],
        "weather_index": struct.unpack_from("<I", raw, 0x164)[0],
        "storm_frequency": struct.unpack_from("<I", raw, 0x168)[0],
        "has_scrap": bool(raw[0x16C]),
    }


def _hazard_summary(item: dict[str, Any]) -> str | None:
    labels = (
        ("生命支持消耗", "hazard_life_support_drain"),
        ("辐射", "hazard_radiation"),
        ("惊悚", "hazard_spook_level"),
        ("温度", "hazard_temperature"),
        ("毒性", "hazard_toxicity"),
    )
    parts: list[str] = []
    for label, key in labels:
        values = item.get(key)
        if not isinstance(values, list):
            continue
        active = [
            f"{HAZARD_CONTEXTS[index]} {float(value):g}"
            for index, value in enumerate(values[:len(HAZARD_CONTEXTS)])
            if abs(float(value)) > 1e-6
        ]
        if active:
            parts.append(f"{label}：{'、'.join(active)}")
    return "；".join(parts) or None


def _asset(relative: str) -> str | None:
    return f"/{relative}" if (ROOT / "web" / relative).is_file() else None


def _external_groups(item: dict[str, Any]) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    for group in item.get("external_object_groups") or ():
        if not isinstance(group, dict):
            continue
        name = str(group.get("name") or "").upper()
        if name:
            result[name] = [str(value) for value in group.get("options") or ()]
    return result


def _creature_role_ids(item: dict[str, Any]) -> list[str]:
    values: list[str] = []
    if item.get("creature_roles_available") is True:
        for role in item.get("creature_roles") or ():
            if not isinstance(role, dict):
                continue
            creature_id = str(role.get("creature_id") or "").strip().upper()
            if creature_id and creature_id not in values:
                values.append(creature_id)
    if values:
        return values
    return [str(value).upper() for value in item.get("fauna_presence_candidate_ids") or ()]


def _project_runtime_group_fields(
    item: dict[str, Any], trees: list[int], groups: dict[str, list[str]],
) -> None:
    """Expose source-qualified resource and butterfly facts from game output."""
    subtype = int(item.get("biome_subtype", -1)) if isinstance(item.get("biome_subtype"), int) else -1
    if trees:
        if subtype == 14:
            item["floral_tree_numbers"] = trees
        if subtype in {1, 2, 3, 7, 14, 19}:
            item["category_tree_numbers"] = trees
    static_contract = _STATIC_RESOURCE_BY_SUBTYPE.get(subtype)
    if static_contract is not None:
        suffix, static_ids = static_contract
        main_paths = (
            str(value).replace("\\", "/").upper()
            for value in groups.get("MAIN", ())
        )
        if any(path.endswith(suffix) for path in main_paths):
            item["category_static_resource_ids"] = list(static_ids)
    if item.get("creature_roles_available") is True or "array_10_hex" in item:
        if item.get("creature_roles_available") is True:
            creature_ids = {
                str(role.get("creature_id") or "").strip().upper()
                for role in item.get("creature_roles") or () if isinstance(role, dict)
            }
        else:
            creature_ids = {
                str(value).strip().upper()
                for value in item.get("fauna_presence_candidate_ids") or ()
            }
        for creature_id, field in _BUTTERFLY_FIELDS.items():
            item[field] = creature_id in creature_ids
        item["fauna_generated_any_butterfly"] = any(item[field] for field in _BUTTERFLY_FIELDS.values())


def _creature_role_summary(item: dict[str, Any]) -> str | None:
    if item.get("creature_roles_available") is not True:
        return None
    parts: list[str] = []
    for role in item.get("creature_roles") or ():
        if not isinstance(role, dict):
            continue
        creature_id = str(role.get("creature_id") or "").strip().upper()
        if not creature_id:
            continue
        name = CREATURE_NAMES.get(creature_id, creature_id)
        terrain = role.get("terrain_tile_type")
        creature_type = role.get("creature_type")
        require_tag = str(role.get("require_tag") or "").strip()
        temperament = str(role.get("temperament") or "").strip()
        details = [f"类型 {creature_type}", f"地形 {terrain}"]
        if require_tag:
            details.append(f"条件 {require_tag}")
        if temperament:
            details.append(f"行为 {temperament}")
        parts.append(f"{name}（{creature_id}；{'；'.join(details)}）")
    return "、".join(parts) or None


def _descriptor_observations(
    item: dict[str, Any],
) -> tuple[list[str], list[str], str | None, list[dict[str, Any]]]:
    resources: dict[str, None] = {}
    tokens: dict[str, None] = {}
    grass: list[dict[str, Any]] = []
    sandworm_final_set: str | None = None
    for call in item.get("descriptor_calls") or ():
        if not isinstance(call, dict):
            continue
        resource = str(call.get("resource_path") or "")
        if resource:
            resources[resource] = None
        try:
            raw = bytes.fromhex(str(call.get("tokens_hex") or ""))
        except ValueError:
            continue
        count = int(call.get("token_count") or 0)
        if count < 0 or count > 4096 or len(raw) != count * 0x20:
            continue
        call_tokens: dict[str, None] = {}
        for offset in range(0, len(raw), 0x20):
            element = raw[offset:offset + 0x20]
            for match in re.finditer(rb"[ -~]{3,31}", element):
                value = match.group().decode("ascii").strip()
                if value.startswith("_"):
                    call_tokens[value] = None
        tokens.update(call_tokens)
        path = resource.replace("\\", "/").upper()
        if "SANDWORM" in path:
            committed_sets = [value for value in call_tokens if value.startswith("_SET_")]
            if committed_sets:
                sandworm_final_set = committed_sets[-1]
        if "GRASS" in path and path.endswith(".SCENE.MBIN"):
            observation = {"resource_path": path, "tokens": list(call_tokens)}
            if observation not in grass:
                grass.append(observation)
    return list(resources), list(tokens), sandworm_final_set, grass


_FINAL_SURFACE_FIELDS = (
    "biome", "biome_subtype", "category", "planet_size", "weather_index",
    "terrain_setting_index", "has_rings", "water_active", "water_style_index",
    "sentinel_standard_level", "moon_count", "is_moon", "has_sandworms",
    "grass_colour_family", "leaf_colour_family", "sand_colour_family",
    "grass_primary_colour_family", "leaf_primary_colour_family", "leaf_secondary_colour_family",
    "grass_primary_exact_colour_id", "grass_alt_primary_exact_colour_id",
    "grass_alt_primary_colour_family", "native_day_sky_family", "atmosphere_fog_primary_family",
)


def enrich_runtime_result(result: dict[str, Any], *, early_gates=()) -> dict[str, Any]:
    system_keys = (
        "portal", "galaxy_index", "galaxy_name", "system_seed", "system_seed_enabled", "system_name",
        "system_class", "system_race", "system_star_type", "system_screen_filter",
        "trading_class", "wealth_class", "planet_count", "prime_planet_count",
        "system_planet_body_count", "system_moon_count",
        "conflict_level", "system_sun_count", "system_sun_count_status",
        "system_sun_count_runtime_final", "system_sun_count_runtime_status",
        "system_sun_count_context_override",
        "system_palettes", "system_visual_detail_available", "nms_version",
        "space_sky_colour_set_raw", "space_sky_colour_set",
        "space_sky_colour_index",
    )
    positions = result.get("positions") or []
    ordinary_count = result.get("planet_count")
    prime_count = result.get("prime_planet_count")
    topology_available = (
        isinstance(ordinary_count, int)
        and not isinstance(ordinary_count, bool)
        and isinstance(prime_count, int)
        and not isinstance(prime_count, bool)
        and ordinary_count >= 0
        and prime_count >= 0
        and ordinary_count + prime_count == len(positions)
        and all(
            isinstance(item, dict)
            and isinstance(item.get("slot"), int)
            and item.get("slot") == index
            and isinstance(item.get("planet_size"), int)
            for index, item in enumerate(positions)
        )
    )
    moon_children: dict[int, list[dict[str, Any]]] = {}
    if topology_available:
        for start, stop in (
            (0, ordinary_count),
            (ordinary_count, ordinary_count + prime_count),
        ):
            parent_slot: int | None = None
            for index in range(start, stop):
                body = positions[index]
                is_moon = int(body["planet_size"]) == 3
                body["is_moon"] = is_moon
                body["moon_parent_internal_slot"] = parent_slot if is_moon else None
                body["generation_batch"] = "prime" if start == ordinary_count else "ordinary"
                if is_moon:
                    if parent_slot is None:
                        topology_available = False
                        break
                    moon_children.setdefault(parent_slot, []).append(body)
                else:
                    parent_slot = int(body["slot"])
            if not topology_available:
                break
    if topology_available:
        result["system_moon_count"] = sum(
            1 for item in positions if item.get("is_moon") is True
        )
        result["system_planet_body_count"] = len(positions) - result["system_moon_count"]
        for body in positions:
            children = moon_children.get(int(body["slot"]), [])
            moon_count = len(children) if body.get("is_moon") is False else 0
            dead_moon_count = sum(int(child.get("biome", -1)) == 6 for child in children)
            body["moon_count"] = moon_count
            body["dead_moon_count"] = dead_moon_count
            body["has_moon"] = moon_count > 0
            body["true_moon"] = (
                body.get("is_moon") is False
                and dead_moon_count == 1
                and (int(body["planet_size"]) == 4 or moon_count == 1)
            )
            body["moon_topology_status"] = "CURRENT_GAME_NATIVE_TOPOLOGY"
    else:
        for body in positions:
            if isinstance(body, dict):
                for key in (
                    "is_moon", "moon_parent_internal_slot", "moon_count",
                    "dead_moon_count", "has_moon", "true_moon",
                    "moon_topology_status", "generation_batch",
                ):
                    body.pop(key, None)
    shared = {key: result.get(key) for key in system_keys if key in result}
    for source in positions:
        if not isinstance(source, dict):
            continue
        for key, value in shared.items():
            source.setdefault(key, value)
        if source.get("system_sun_count") in (1, 2, 3):
            source["sun_count"] = int(source["system_sun_count"])
            source["sun_count_status"] = source.get("system_sun_count_status")
            source["sun_count_runtime_final"] = source.get("system_sun_count_runtime_final")
            source["sun_count_context_override"] = bool(
                source.get("system_sun_count_context_override", False)
            )
        if "water_active_frequency" in source:
            source["water_frequency"] = source["water_active_frequency"]
        if "high_water_active_frequency" in source:
            source["deep_water_frequency"] = source["high_water_active_frequency"]
        if "force_continental_noise" in source:
            source["force_continents"] = bool(source["force_continental_noise"])
        selection_index = source.get("water_selected_index")
        profile_index = source.get("water_colour_index")
        if (
            source.get("water_selection_available") is True
            and selection_index is not None
            and profile_index is not None
            and int(selection_index) == int(profile_index)
            and source.get("water_selection_weight") is not None
        ):
            source["water_weight"] = source["water_selection_weight"]
            water_record = _decode_water_selection_record(
                source.get("water_selected_record_hex")
            )
            if water_record:
                source["water_profile_record"] = water_record
                source["foam_hue"] = water_record["foam_emission_colour_hue_hex"]
        else:
            source.pop("water_weight", None)
            source.pop("water_profile_record", None)
            source.pop("foam_hue", None)
        source["water_active"] = float(source.get("sea_level") or 0) > 0
        source["weather_is_stormless"] = (
            int(source.get("storm_frequency", -1)) == 0
            and int(source.get("weather_index", -1)) != 4
        )
        source["weather_has_storms"] = not source["weather_is_stormless"]
        source["constant_rainbow"] = int(source.get("rainbow_type", -1)) == 0
        source["night_hazard_drain"] = int(source.get("weather_index", -1)) == 1
        if int(source.get("biome", -1)) == 0:
            subtype = int(source.get("biome_subtype", -1))
            source["category"] = LUSH_SUBTYPES.get(subtype, f"其他({subtype})")
        if source.get("runtime_stage") in ("CATEGORY_REJECTED", "SCORE_REJECTED"):
            # Native category rejection deliberately skips every later
            # generator stage. Keep only the stage facts, topology and shared
            # system context assembled above; do not recreate an empty full
            # detail projection in the framework.
            continue
        record = _decode_generated_record(source.get("record_hex"))
        if record:
            source["water_active"] = record["water_active"]
            source["high_water"] = record["high_water"]
            source["caves"] = record["caves"]
        source["generated_record"] = record
        source["generated_record_consistent"] = all(
            source.get(key) == value
            for key, value in record.items()
            if key in source
        )
        project_surface_colours(source)
        project_runtime_catalogue_fields(source)
        if early_gates:
            partial = Conditions({key: source[key] for key in _FINAL_SURFACE_FIELDS if key in source})
            if any(partial.check_normalized(gate["rule"])[0] is False for gate in early_gates):
                source["runtime_stage"] = "FILTER_REJECTED"
                continue
        source["fauna_presence_candidate_ids"] = _decode_ids(source.get("array_10_hex"), 0x10)
        source["extra_resource_hints"] = _decode_resource_hints(source.get("array_20_hex"))
        source["fauna_presence_candidate_count"] = len(source["fauna_presence_candidate_ids"])
        groups = _external_groups(source)
        source["surface_main_object_list"] = "、".join(groups)
        # CRYSTALS/FULL.MBIN is the general crystal object table and appears on
        # planets without the Probe's sea-crystal property.  Keep that table in
        # surface_objects, but do not mislabel it as the final sea-crystal fact.
        option_text = " ".join(value for values in groups.values() for value in values).upper()
        source["evil_swarm_present"] = (
            "GRUBS" in groups or "GRUBS_ALL" in groups or "BUGGRUBS" in option_text
        )
        descriptor_resources, descriptor_tokens, sandworm_set, grass_observations = _descriptor_observations(source)
        source["descriptor_resource_paths"] = descriptor_resources
        source["descriptor_token_ids"] = descriptor_tokens
        if grass_observations:
            source["grass_descriptor_observations"] = grass_observations
            source["lush_grass_records"] = grass_texture_records(grass_observations)
            source["grass_appearance"] = "、".join(
                f"{Path(value['resource_path']).stem}："
                f"{','.join(value['tokens']) if value['tokens'] else '静态模型'}"
                for value in grass_observations
            )
            bubble_scene = (
                "MODELS/PLANETS/BIOMES/COMMON/GRASS/"
                "BUBBLELUSHGRASS.SCENE.MBIN"
            )
            emissive = any(
                value["resource_path"] == bubble_scene
                for value in grass_observations
            )
            source["glowing_grass_asset_available"] = emissive
            source["any_emissive_grass_asset_available"] = emissive
        else:
            source.pop("grass_descriptor_observations", None)
            source.pop("lush_grass_records", None)
            source.pop("grass_appearance", None)
            source.pop("glowing_grass_asset_available", None)
            source.pop("any_emissive_grass_asset_available", None)
        if sandworm_set is not None:
            source["sandworm_set"] = sandworm_set
        source["bone_dragon"] = (
            bool(source.get("has_sandworms"))
            and sandworm_set == "_SET_BONEXRARE"
        )
        # Classify the ordinary branch only when the final runtime SET was
        # observed. HasSandWorms by itself proves only the event family.
        if (
            bool(source.get("has_sandworms"))
            and sandworm_set is not None
            and sandworm_set != "_SET_BONEXRARE"
        ):
            source["ordinary_titan_worm"] = True
        else:
            source.pop("ordinary_titan_worm", None)
        # The current game exposes both the ordinary flying worm and the
        # eye-shaped variant through the fauna candidate array.  Probe V1.6.8
        # scores both as the same flying-worm penalty.
        source["flying_worm_present"] = bool(
            {"FLYINGSNAKE", "HORROR_PET"}
            & set(source["fauna_presence_candidate_ids"])
        )
        tree_numbers = sorted({
            int(match.group(1)) for match in re.finditer(r"HQTREE(\d{1,2})", option_text)
        } | {
            int(match.group(1))
            for token in descriptor_tokens
            for match in [re.fullmatch(r"_HQTREE_(\d{1,2})", token)]
            if match is not None
        })
        source["lush_hqtree_numbers"] = tree_numbers if int(source.get("biome_subtype", -1)) == 2 else []
        # Missing selections are unknown, never proof of absence. Native
        # remote object descriptions can now confirm trees without streaming
        # the target surface; older surface evidence remains compatible.
        surface_capture_observed = bool(source.get("descriptor_calls"))
        source["runtime_surface_capture_observed"] = surface_capture_observed
        if int(source.get("biome", -1)) == 0:
            source["lush_hqtree_capture_status"] = (
                "CONFIRMED" if tree_numbers else "AWAITING_SURFACE_RUNTIME"
            )
        _project_runtime_group_fields(source, tree_numbers, groups)
        project_runtime_score_flags(source, colours_ready=True)
        from ..framework.scoring_systems import project_fields
        project_fields(source, catalogue_ready=True)
    return result


def build_full_detail_contract(item: dict[str, Any], *, portal: str, galaxy: int) -> dict[str, Any]:
    groups: list[dict[str, Any]] = []
    assets: list[dict[str, Any]] = []

    def group(identifier: str, title: str) -> list[dict[str, Any]]:
        values: list[dict[str, Any]] = []
        groups.append({"id": identifier, "title": title, "items": values})
        return values

    def add(target: list[dict[str, Any]], key: str, label: str, value: Any,
            *, colour: str | None = None, refs: list[str] | None = None) -> None:
        if value is None or value == "":
            return
        row: dict[str, Any] = {"key": key, "label": label, "value": value}
        if colour:
            row["colour_hex"] = colour
        if refs:
            row["asset_refs"] = refs
        target.append(row)

    basic = group("basic", "基础信息")
    add(basic, "planet_name", "星球名称", item.get("planet_name"))
    add(basic, "system_name", "星系名称", item.get("system_name"))
    add(basic, "portal", "传送门坐标", portal)
    add(basic, "galaxy", "周目", galaxy)
    add(basic, "galaxy_name", "星系团名称", item.get("galaxy_name"))
    add(basic, "category", "类别", item.get("category"))
    add(basic, "planet_seed", "星球种子", item.get("planet_seed"))
    add(basic, "system_seed", "星系种子", item.get("system_seed"))
    add(basic, "planet_index", "星系内星球槽位", item.get("planet_index"))
    add(basic, "biome", "生态", _enum(item.get("biome"), BIOMES, "生态"))
    subtype = int(item.get("biome_subtype", -1))
    subtype_name = LUSH_SUBTYPES.get(subtype) if int(item.get("biome", -1)) == 0 else None
    add(basic, "subtype", "生态子型", f"{subtype} · {subtype_name or (SUBTYPES[subtype] if 0 <= subtype < len(SUBTYPES) else '未命名')}")
    add(basic, "classification", "星球描述分类", item.get("planet_description"))
    add(basic, "world_type", "世界类型", item.get("planet_type_description"))
    add(basic, "planet_size", "星球体型", _enum(item.get("planet_size"), PLANET_SIZES, "体型"))
    if item.get("is_moon") is True:
        add(basic, "body_relation", "天体关系", "卫星")
        parent = item.get("moon_parent_internal_slot")
        add(basic, "moon_parent", "所属行星", None if parent is None else f"内部槽位 {parent}")
    elif int(item.get("moon_count") or 0) > 0:
        add(basic, "moon_count", "拥有卫星", item.get("moon_count"))
        if item.get("true_moon") is True:
            add(basic, "true_moon", "真卫星评分条件", "满足")
    add(basic, "planet_class", "生成上下文", _enum(item.get("planet_class"), PLANET_CLASSES, "PlanetClass"))
    add(basic, "generation_batch", "原生生成批次", (
        "Prime" if item.get("generation_prime") else "常规"
    ) if "generation_prime" in item else None)
    add(basic, "terrain", "地形", f"索引 {item['terrain_setting_index']}" if "terrain_setting_index" in item else None)
    add(basic, "atmosphere_type", "大气层类型", _enum(item.get("atmosphere_type"), ATMOSPHERE_TYPES, "大气层"))
    add(basic, "building_level", "建筑密度", _enum(item.get("building_level"), BUILDING_LEVELS, "建筑密度"))

    sky = group("sky", "天空、天气与护卫")
    add(sky, "weather", "天气", _enum(item.get("weather_index"), WEATHER_TYPES, "天气"))
    add(sky, "weather_description", "天气描述", item.get("weather_description"))
    add(sky, "weather_generation", "天气生成族", item.get("weather_description"))
    weather_intensity = item.get("weather_intensity")
    if weather_intensity is not None:
        add(sky, "weather_severity", "天气强度", "极端" if int(weather_intensity) == 1 else "常规")
    add(sky, "storm", "风暴", "无" if item.get("weather_is_stormless") else "有")
    add(sky, "sentinel", "护卫", _enum(item.get("sentinel_standard_level"), SENTINELS, "护卫"))
    sentinel_levels = item.get("sentinel_levels")
    if isinstance(sentinel_levels, list) and sentinel_levels:
        add(sky, "sentinel_levels", "各难度护卫等级", " / ".join(
            _enum(value, SENTINELS, "护卫") or "未知" for value in sentinel_levels
        ))
    add(sky, "sentinel_description", "护卫描述", (item.get("sentinel_descriptions") or [None, None, None])[2])
    add(sky, "rainbow", "彩虹", _enum(item.get("rainbow_type"), RAINBOWS, "彩虹"))
    add(sky, "filter", "画面滤镜", f"索引 {item['screen_filter_index']}" if "screen_filter_index" in item else None)
    add(sky, "storm_filter", "风暴画面滤镜", f"索引 {item['storm_screen_filter_index']}" if "storm_screen_filter_index" in item else None)
    hazard_values = [
        value
        for key in (
            "hazard_life_support_drain", "hazard_radiation", "hazard_spook_level",
            "hazard_temperature", "hazard_toxicity",
        )
        for value in (item.get(key) or ())
        if isinstance(value, (int, float)) and float(value) != 0.0
    ]
    if hazard_values:
        add(sky, "passive_hazard", "被动环境危害", "、".join(map(str, hazard_values)))
    for key, label, palette_index in (
        ("day_sky", "白天天空", 17), ("dusk_sky", "黄昏天空", 25),
        ("night_sky", "夜空", 26), ("atmosphere_horizon_summary", "地平线色", 22),
        ("atmosphere_fog_summary", "雾色", 23),
        ("atmosphere_height_fog_summary", "高空雾色", 24),
        ("atmosphere_cloud_summary", "云层色", 16),
    ):
        text, colour = _palette_summary(item, palette_index)
        add(sky, key, label, text, colour=colour)

    space = group("space_sky", "宇宙背景")
    add(space, "space_sky_set", "宇宙背景色表", {
        "Common": "常见色表", "Rare": "稀有色表",
    }.get(str(item.get("space_sky_colour_set")), item.get("space_sky_colour_set")))
    add(space, "space_sky_index", "宇宙背景色表索引", item.get("space_sky_colour_index"))
    for key, label, palette_index in (
        ("space_sky", "宇宙主色", 18), ("space_cloud", "宇宙云色", 28),
        ("space_bottom", "宇宙底部颜色", 29), ("solar_map_background", "星系图背景色", 30),
        ("space_light", "宇宙光照色", 31),
    ):
        text, colour = _palette_summary(item, palette_index, system=True)
        add(space, key, label, text, colour=colour)

    ocean = group("ocean", "海洋")
    water = bool(item.get("water_active"))
    add(ocean, "water", "海洋", "有" if water else "无")
    if water:
        if "water_colour_index" in item:
            add(
                ocean,
                "water_profile",
                "水体渲染配置",
                f"原生预设 {item['water_colour_index']}（WATERCOLOURS 加权选择结果）",
            )
            add(
                ocean,
                "water_profile_source",
                "水体参数来源",
                "当前游戏 WATERCOLOURS 原生记录",
            )
        add(ocean, "water_weight", "水体预设选择权重", item.get("water_weight"))
        water_record = item.get("water_profile_record")
        if isinstance(water_record, dict):
            for key, label in (
                ("caustics_colour", "焦散颜色"),
                ("emission_colour", "水体发光颜色"),
                ("foam_colour", "泡沫颜色"),
                ("foam_emission_colour", "泡沫发光色相"),
                ("scatter_colour", "散射颜色"),
                ("transmittance_colour", "透射颜色"),
            ):
                colour = water_record.get(f"{key}_hue_hex")
                add(ocean, f"water_{key}", label, colour, colour=colour)
            for key, label in (
                ("min_scatter_distance", "最小散射距离"),
                ("max_scatter_distance", "最大散射距离"),
                ("min_transmittance_distance", "最小透射距离"),
                ("max_transmittance_distance", "最大透射距离"),
                ("subsurface_boost", "次表面增强"),
                ("surface_absorption_multiplier", "表面吸收倍率"),
            ):
                add(ocean, f"water_{key}", label, water_record.get(key))
        water_text, water_hex = _palette_summary(item, 15)
        deep_text, deep_hex = _palette_summary(item, 63)
        add(ocean, "water_colour", "海水主色", water_text, colour=water_hex)
        add(ocean, "deep_biolum", "深水生物光主色", deep_text, colour=deep_hex)
        add(ocean, "sea_level", "海水深度", item.get("sea_level"))
        add(ocean, "high_water", "高水位", "有" if item.get("high_water") else "无")
        add(ocean, "water_frequency", "海洋生成比例", item.get("water_frequency"))
        add(ocean, "deep_water_frequency", "高水位生成比例", item.get("deep_water_frequency"))
        add(ocean, "murkiness", "浑浊度", item.get("water_murkiness"))
        if "sea_crystals" in item:
            add(ocean, "sea_crystals", "海面水晶", "有" if item["sea_crystals"] else "无")
        object_groups = _external_groups(item)
        underwater_paths = (object_groups.get("UNDERWATER") or []) + (
            object_groups.get("UNDERWATERVFX") or []
        )
        add(ocean, "underwater", "水下群落对象表", "、".join(underwater_paths))
        add(ocean, "water_emission", "水体发光", _enum(item.get("water_emission_enum"), EMISSIONS, "发光"))
        add(ocean, "foam_emission", "泡沫／海岸发光", _enum(item.get("foam_emission_enum"), EMISSIONS, "发光"))
        add(ocean, "foam_hue", "原生泡沫发光色", item.get("foam_hue"), colour=item.get("foam_hue"))
        add(ocean, "force_continents", "强制生成大陆", "有" if item.get("force_continents") else "无")

    surface = group("surface", "地表与植被")
    add(surface, "surface_objects", "地表对象表", item.get("surface_main_object_list"))
    add(surface, "surface_source", "生态对象源", item.get("generation_terrain_file") or item.get("terrain_file"))
    add(surface, "resources", "星球资源", item.get("resources_description"))
    add(surface, "resource_level", "资源丰度", _enum(item.get("resource_level"), RESOURCE_LEVELS, "资源"))
    add(surface, "common_substance", "常见资源", item.get("common_substance_id"))
    add(surface, "uncommon_substance", "罕见资源", item.get("uncommon_substance_id"))
    add(surface, "rare_substance", "稀有资源", item.get("rare_substance_id"))
    resource_hints = item.get("extra_resource_hints") or []
    if resource_hints:
        add(surface, "extra_resource_hints", "额外资源提示", "、".join(
            f"{value.get('hint') or '未命名'}（图标 {value.get('icon') or '—'}）"
            for value in resource_hints
        ))
    add(surface, "flora", "植物丰度", item.get("flora_description") or _enum(item.get("life"), LIFE_LEVELS, "生命"))
    grass_text, grass_hex = _captured_colour_summary(
        item, "grass_colours", "grass_colour_indices")
    add(surface, "grass_colour", "草地颜色", grass_text, colour=grass_hex)
    grass_alt_text, grass_alt_hex = _captured_colour_summary(
        item, "grass_alt_colours", "grass_alt_colour_indices")
    add(surface, "grass_alt_colour", "草地副色", grass_alt_text, colour=grass_alt_hex)
    grass_assets = grass_records(item)
    assets.extend(grass_assets)
    add(surface, "grass_appearance", "草地外观", item.get("grass_appearance") or
        "、".join(value["native_name"] for value in grass_assets),
        refs=[value["id"] for value in grass_assets if value.get("preview_url")] or None)
    if "glowing_grass_asset_available" in item:
        add(
            surface, "emissive_grass", "发光草",
            "有" if item["glowing_grass_asset_available"] else "无",
        )
    leaf_text, leaf_hex = _captured_colour_summary(
        item, "leaf_colours", "leaf_colour_indices")
    add(surface, "leaf_colour", "树叶颜色", leaf_text, colour=leaf_hex)
    sand_text, sand_hex = _captured_colour_summary(
        item, "sand_colours", "sand_colour_indices")
    add(surface, "sand", "沙滩颜色", sand_text, colour=sand_hex)
    add(surface, "scrap", "可回收废料", "有" if item.get("has_scrap") else "无")
    add(surface, "caves", "洞穴生成", "有" if item.get("caves") else "无")
    add(surface, "floating_islands", "浮空岛", "有" if subtype == 13 else "无")
    add(surface, "mushrooms", "大型蘑菇植被", "有" if subtype in {20, 21} else "无")
    tree_numbers = list(dict.fromkeys(
        int(value) for value in (
            item.get("category_tree_numbers")
            or item.get("lush_hqtree_numbers")
            or item.get("floral_tree_numbers")
            or ()
        )
    ))
    tree_refs: list[str] = []
    for number in tree_numbers:
        asset_id = f"tree:{number:02d}"
        tree_refs.append(asset_id)
        assets.append({
            "id": asset_id, "native_name": f"HQTREE{number:02d}",
            "translated_name": f"高质量 Lush 树木 {number:02d}",
            "variable_names": [f"_HQTREE_{number:02d}"],
            "preview_url": _asset(f"assets/game-models/hqtree/{number:02d}.png"),
        })
    if tree_refs:
        add(surface, "hqtree_numbers", "Lush 树木图鉴", "、".join(f"{number:02d}" for number in tree_numbers), refs=tree_refs)
    if tree_refs:
        add(surface, "tree_presence", "树木", "有")
    elif int(item.get("biome", -1)) == 0 and subtype in {20, 21, 22, 23, 24}:
        add(surface, "tree_presence", "树木", "无")

    creatures = group("creatures", "生物与事件")
    creature_refs: list[str] = []
    creature_ids = _creature_role_ids(item)
    role_summary = _creature_role_summary(item)
    add(creatures, "creature_life", "动物丰度", _enum(item.get("creature_life"), LIFE_LEVELS, "动物丰度"))
    add(creatures, "special_fauna", "特殊动物存在", (
        "有" if item.get("special_fauna") else "无"
    ) if "special_fauna" in item else None)
    add(creatures, "fauna", "普通动物", "无" if not creature_ids else item.get("fauna_description") or "、".join(creature_ids))
    for creature_id in creature_ids:
        asset_id = f"creature:{creature_id}"
        creature_refs.append(asset_id)
        assets.append({
            "id": asset_id, "native_name": creature_id,
            "translated_name": CREATURE_NAMES.get(creature_id, f"{creature_id} 生物原型"),
            "variable_names": [creature_id],
            "preview_url": _asset(f"assets/game-models/creatures/{creature_id.lower()}.png"),
        })
    if creature_ids:
        primary_id = creature_ids[0]
        add(creatures, "creature_primary", "主要动物",
            f"{CREATURE_NAMES.get(primary_id, primary_id)}（{primary_id}）",
            refs=[f"creature:{primary_id}"])
    add(creatures, "creature_roles", "原生动物角色", role_summary, refs=creature_refs or None)
    if item.get("if_has_triceratops"):
        refs = ["creature:TRICERATOPS"] if "TRICERATOPS" in creature_ids else None
        add(creatures, "triceratops", "三角龙信号", "有", refs=refs)
    if item.get("if_has_arthropod"):
        refs = ["creature:ARTHROPOD"] if "ARTHROPOD" in creature_ids else None
        add(creatures, "arthropod", "虫族信号", "有", refs=refs)
    if item.get("if_has_alien"):
        refs = [value for value in creature_refs if any(
            token in value for token in ("PROTO", "WEIRD", "ALIEN")
        )]
        add(creatures, "alien", "怪异生物信号", "有", refs=refs or None)
    creature_tables = [
        item.get(key) for key in (
            "creature_land_file", "creature_air_file", "creature_cave_file",
            "creature_water_file", "creature_extra_water_file", "creature_robot_file",
        ) if item.get(key)
    ]
    add(creatures, "creature_tables", "原生生物生成表", "、".join(creature_tables))
    feature_specs = []
    if item.get("evil_swarm_present"):
        feature_specs.append(("evil_swarm", "邪恶虫群", "evil_swarm_grubs.png"))
    if item.get("bone_dragon"):
        feature_specs.append(("bone_dragon", "骨龙", "bone_dragon.png"))
    elif item.get("ordinary_titan_worm"):
        feature_specs.append(("ordinary_titan", "普通泰坦蠕虫", "titan_worm.png"))
    elif item.get("has_sandworms"):
        feature_specs.append(("sandworms", "泰坦蠕虫事件", "titan_worm.png"))
    for key, label, filename in feature_specs:
        asset_id = f"feature:{key}"
        assets.append({"id": asset_id, "native_name": key.upper(), "translated_name": label,
                       "variable_names": [key.upper()], "preview_url": _asset(f"assets/game-models/features/{filename}")})
        add(creatures, key, label, "有", refs=[asset_id])
    add(creatures, "flying_worm", "飞天蠕虫", "有" if item.get("flying_worm_present") else "无")
    butterfly_labels = (
        ("fauna_generated_butterfly", "普通蝶"), ("fauna_generated_butterflock", "蝶群"),
        ("fauna_generated_large_butterfly", "大型蝶"),
        ("fauna_generated_weird_butterfly", "怪异蝶"),
    )
    butterflies = [label for key, label in butterfly_labels if item.get(key) is True]
    if any(key in item for key, _label in butterfly_labels):
        add(creatures, "butterflies", "蝶形生物", "、".join(butterflies) or "无")

    system = group("system", "星系")
    add(system, "star_type", "恒星类型", _enum(item.get("system_star_type"), STAR_TYPES, "恒星"))
    add(system, "planet_body_count", "行星/巨行星数", item.get("system_planet_body_count"))
    add(system, "moon_body_count", "卫星数", item.get("system_moon_count"))
    add(system, "planet_count", "主星球数", item.get("planet_count"))
    add(system, "prime_generation_count", "Prime 生成批次天体数", item.get("prime_planet_count"))
    add(system, "rings", "行星环", "有" if item.get("has_rings") else "无")
    add(system, "system_state", "星系状态", _enum(item.get("system_class"), SYSTEM_CLASSES, "状态"))
    add(system, "race", "主导种族", _enum(item.get("system_race"), RACES, "种族"))
    add(system, "economy_type", "经济类型", _enum(item.get("trading_class"), TRADING_CLASSES, "经济"))
    add(system, "economy_tier", "经济等级", _enum(item.get("wealth_class"), WEALTH_CLASSES, "等级"))
    add(system, "conflict", "冲突等级", int(item.get("conflict_level", 0)) + 1)
    add(system, "sun_count", "恒星数量", item.get("sun_count"))
    add(system, "sun_count_runtime_final", "当前游戏上下文恒星数量", item.get("sun_count_runtime_final"))
    add(system, "sun_count_status", "恒星数量证据", item.get("sun_count_status"))
    add(system, "system_filter", "星系画面滤镜", f"索引 {item['system_screen_filter']}" if "system_screen_filter" in item else None)
    add(system, "pirate", "海盗星系", "有" if item.get("in_pirate_system") else "无")
    add(system, "abandoned", "废弃星系上下文", (
        "有" if item.get("in_abandoned_system") else "无"
    ) if "in_abandoned_system" in item else None)
    add(system, "empty", "空星系上下文", (
        "有" if item.get("in_empty_system") else "无"
    ) if "in_empty_system" in item else None)
    add(system, "gas_giant_system", "气态巨星系统上下文", (
        "有" if item.get("in_gas_giant_system") else "无"
    ) if "in_gas_giant_system" in item else None)
    add(system, "inhabiting_race", "星球居住种族", _enum(item.get("inhabiting_race"), RACES, "种族"))

    evidence = group("runtime_evidence", "当前游戏运行时证据")
    add(evidence, "runtime_semantic_status", "完整语义捕获", (
        "当前游戏函数直接返回" if item.get("runtime_semantic_available") is True
        else None
    ))
    add(evidence, "grass_generation_status", "草地生成证据", (
        "当前游戏 Grass/GrassAlt 写入已捕获"
        if item.get("grass_palette_available") is True
        and item.get("grass_alt_palette_available") is True else None
    ))
    add(evidence, "external_status", "生态对象表证据", (
        "当前游戏 ExternalObject 最终对象表已捕获"
        if item.get("runtime_semantic_available") is True
        and isinstance(item.get("external_object_groups"), list) else None
    ))
    add(evidence, "tree_path_status", "树木选择证据", (
        "当前游戏最终 HQTREE 选择已确认"
        if item.get("lush_hqtree_numbers") else None
    ))
    add(evidence, "space_sky_status", "宇宙背景证据", (
        "当前游戏星系调色板最终值已捕获"
        if item.get("system_palettes") else None
    ))
    worm_evidence = "、".join(
        str(value) for value in item.get("descriptor_resource_paths") or ()
        if "SANDWORM" in str(value).upper() or "FIEND" in str(value).upper()
    )
    add(evidence, "bone_dragon_status", "骨龙证据", (
        f"当前游戏 Descriptor：{worm_evidence}"
        if item.get("bone_dragon") and worm_evidence else None
    ))
    add(evidence, "input_planet_seed", "生成输入星球种子", item.get("input_planet_seed"))
    add(evidence, "input_planet_class", "生成输入 PlanetClass", _enum(item.get("input_planet_class"), PLANET_CLASSES, "PlanetClass"))
    add(evidence, "input_star_type", "生成输入恒星类型", _enum(item.get("input_star_type"), STAR_TYPES, "恒星"))
    add(evidence, "sandworm_set", "泰坦蠕虫最终 SET", item.get("sandworm_set"))
    descriptor_resources = item.get("descriptor_resource_paths") or []
    descriptor_tokens = item.get("descriptor_token_ids") or []
    add(evidence, "descriptor_resources", "已调用 Descriptor 资源", "、".join(descriptor_resources))
    add(evidence, "descriptor_tokens", "Descriptor 最终选择 token", "、".join(descriptor_tokens))

    groups[:] = [value for value in groups if value["items"] and value["id"] != "runtime_evidence"]
    return {
        "schema_version": 2,
        "data_source": "CURRENT_GAME",
        "groups": groups,
        "asset_catalog": assets,
        "capabilities": {
            "tree_coordinate_selection": bool(tree_refs),
            "grass_texture_previews": any(value.get("preview_url") for value in grass_assets),
            "tree_model_previews": any(value.get("preview_url") for value in assets if value["id"].startswith("tree:")),
            "creature_model_previews": any(value.get("preview_url") for value in assets if value["id"].startswith("creature:")),
            "clickable_asset_fields": bool(assets),
        },
    }


__all__ = ["build_full_detail_contract", "enrich_runtime_result"]
