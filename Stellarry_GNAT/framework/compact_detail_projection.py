"""Presentation-only projection for compact runtime survey records."""

from __future__ import annotations

from typing import Any

from .template_registry import ImportedTemplate, score_flag_bit


_PLANET_SIZES = {0: "小型", 1: "中型", 2: "大型"}


def build_compact_detail_contract(
    item: dict[str, Any], *, portal: str, galaxy: int,
    slot: int, planet_size: int, position: dict[str, Any],
    scoring_template: ImportedTemplate,
) -> dict[str, Any]:
    """Expose stored scan evidence without invoking additional game functions."""
    groups: list[dict[str, Any]] = []

    def group(identifier: str, title: str) -> list[dict[str, Any]]:
        values: list[dict[str, Any]] = []
        groups.append({"id": identifier, "title": title, "items": values})
        return values

    def add(target: list[dict[str, Any]], key: str, label: str, value: Any) -> None:
        if value is None or value == "":
            return
        target.append({"key": key, "label": label, "value": value})

    basic = group("compact_basic", "基础信息")
    add(basic, "planet_name", "星球名称", item.get("default_procedural_planet_name") or item.get("planet_name"))
    add(basic, "portal", "传送门坐标", portal)
    add(basic, "galaxy", "周目", galaxy)
    add(basic, "slot", "星球序号", slot + 1)
    add(basic, "category", "类别", item.get("category"))
    if "biome" in item:
        add(basic, "biome", "生态", "类地（Lush）" if int(item["biome"]) == 0 else f"索引 {item['biome']}")
    if "biome_subtype" in item:
        add(basic, "biome_subtype", "生态子型", f"{item.get('category') or '未命名'} · {item['biome_subtype']}")
    add(basic, "planet_size", "星球大小", _PLANET_SIZES.get(int(planet_size), f"类型 {planet_size}"))
    if position:
        add(basic, "position", "空间位置", " / ".join(str(position.get(axis, "—")) for axis in ("x", "y", "z")))
    add(basic, "planet_seed", "星球种子", item.get("planet_seed"))

    score = group("compact_score", "评分摘要")
    add(score, "scoring_profile", "评分版本", scoring_template.label)
    add(score, "grade", "评级", item.get("grade"))
    add(score, "score", "分数", item.get("score"))
    add(score, "search_filter", "收录筛选器", item.get("search_filter"))

    flags = int(item.get("score_flags", 0))
    known = int(item.get("score_flags_known_mask", 0))

    def flag(name: str) -> bool | None:
        bit = score_flag_bit(name)
        return bool(flags & bit) if known & bit else None

    facts = group("compact_facts", "已确认评分事实")
    fact_specs = (
        ("storm", "风暴", (("stormless", "无"),), "有"),
        ("sentinel", "护卫", (("sentinel_low", "低警戒"), ("sentinel_high", "普通警戒")), "未命中加分等级"),
        ("sky_fog", "天色与雾色", (("day_fog_full", "满分"), ("day_fog_partial", "部分分")), "未命中评分色"),
        ("sea", "海洋", (("sea", "有"),), "无"),
        ("grass", "草色", (("grass", "符合评分标准"),), "不符合评分标准"),
        ("water", "水色", (("water_8", "8 分"), ("water_5", "5 分"), ("water_3", "3 分")), "未命中加分色"),
        ("titan_worm", "泰坦蠕虫", (("no_titan_worm", "无"),), "有"),
        ("moon", "卫星", (("true_moon", "真卫星"), ("has_moon", "有")), "无"),
        ("terrain", "地形", (("terrain_5", "5 分"), ("terrain_3", "3 分")), "未命中加分地形"),
        ("fauna", "普通动物", (("normal_fauna", "有"),), "无"),
        ("evil_swarm", "邪恶虫群", (("no_evil_swarm", "无"),), "有"),
        ("tree", "树木评分", (("tree_2", "2 分"), ("tree_1", "1 分"), ("treeless", "无树补偿")), "未命中树木分"),
        ("rainbow", "常驻彩虹", (("constant_rainbow", "有"),), "无"),
        ("sea_crystals", "海面水晶", (("sea_crystals", "有"),), "无"),
        ("rings", "行星环", (("rings", "有"),), "无"),
        ("foam", "发光海岸", (("foam_emission", "有"),), "无"),
        ("sand", "沙滩", (("light_sand", "浅色"), ("black_sand", "黑沙")), "未命中评分沙色"),
        ("flying_worm", "飞行蠕虫（含眼型）", (("flying_worm", "有"),), "无"),
    )
    for key, label, choices, fallback in fact_specs:
        states = [(name, text, flag(name)) for name, text in choices]
        if not any(state is not None for _, _, state in states):
            continue
        selected = next((text for _, text, state in states if state), fallback)
        add(facts, key, label, selected)

    breakdown = []
    base_score = int(scoring_template.data.get("base_score", 0))
    if "scoring_breakdown" in item:
        breakdown = list(item["scoring_breakdown"])
    elif base_score:
        breakdown.append({"label": "起始分", "points": base_score})
    from .conditions import Conditions
    checks = Conditions(item)
    for rule in (() if "scoring_breakdown" in item else scoring_template.data.get("rules", ())):
        if checks.check(rule["when"])[0] is True:
            breakdown.append({
                "label": str(rule.get("name") or "未命名评分项"),
                "points": int(rule["points"]),
            })

    # Remove empty optional groups without fabricating unavailable native facts.
    groups = [entry for entry in groups if entry["items"]]
    return {
        "schema": "stellarry-gnat-compact-detail-v1",
        "compact": True,
        "groups": groups,
        "score_breakdown": {
            "profile": scoring_template.id,
            "score": item.get("score"),
            "items": breakdown,
        },
    }


__all__ = ["build_compact_detail_contract"]
