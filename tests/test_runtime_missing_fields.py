import struct
from pathlib import Path
from unittest.mock import Mock

from Stellarry_GNAT.framework.template_registry import FrameworkRegistry, score_flag_bit
from Stellarry_GNAT.data.runtime_detail_projection import (
    build_full_detail_contract,
    enrich_runtime_result,
)
from Stellarry_GNAT.data.native_catalogue import palette_entry
from Stellarry_GNAT.integrations.version_calibration import (
    FEATURE_PROFILE_ANCHORS,
    FEATURE_SIGNATURE_ANCHORS,
    FIELD_ANCHOR_REQUIREMENTS,
    PROFILES,
)
from Stellarry_GNAT.web.server_core import State


def _token(name):
    return name.encode().ljust(0x20, b"\0").hex()


def test_runtime_projects_all_extended_facts_without_false_absence():
    result = enrich_runtime_result({"positions": [{
        "slot": 1, "biome": 0, "biome_subtype": 14, "planet_size": 0,
        "planet_class": 2, "star_type": 3, "weather_index": 5,
        "day_colour_index": 10, "sentinel_standard_level": 2,
        "water_colour_index": 4, "has_rings": True, "in_pirate_system": False,
        "has_sandworms": False, "has_scrap": False,
        "in_abandoned_system": False, "in_empty_system": False, "in_gas_giant_system": False,
        "grass_palette_available": True,
        "grass_colour_indices": [0, 7, 9, 6, 5],
        "grass_colours": [[0x5B/255, 0x66/255, 0x24/255, 1.0]],
        "grass_alt_palette_available": True,
        "grass_alt_colour_indices": [16, 55, 7, 22, 20],
        "grass_alt_colours": [[0x3C/255, 0x4F/255, 0x21/255, 1.0]],
        "palettes": [{"colours": [[0, 0, 0, 1]], "colour_indices": [0]}
                     for _ in range(23)] + [
            {"colours": [[0x90/255, 0x64/255, 0x1E/255, 1.0]], "colour_indices": [0]}
        ],
        "creature_roles_available": True,
        "creature_roles": [
            {"creature_id": "BUTTERFLOCK", "temperament": "UI_CREA_DESC_BUTTERFLY6"},
            {"creature_id": "WEIRDBUTTERFLY"},
        ],
        "descriptor_calls": [{
            "resource_path": "MODELS/PLANETS/BIOMES/HQLUSH/HQTREES/PARTS/HQTREE08.SCENE.MBIN",
            "token_count": 1, "tokens_hex": _token("_HQTREE_8"),
        }],
    }, {
        "slot": 2, "biome": 0, "biome_subtype": 21, "planet_size": 4,
        "external_object_groups": [{"name": "MAIN", "options": [
            "METADATA/SIMULATION/SOLARSYSTEM/BIOMES/LUSH/LUSHROOMBOBJECTS.MBIN",
        ]}],
        "descriptor_calls": [{
            "resource_path": "MODELS/PLANETS/BIOMES/LUSHROOM/LARGEBLUESHROOMSINGLE.SCENE.MBIN",
            "token_count": 0, "tokens_hex": "",
        }],
    }]})
    planet = result["positions"][0]
    assert planet["grass_primary_exact_colour_id"] == 500
    assert planet["grass_alt_primary_exact_colour_id"] == 55
    assert planet["grass_primary_colour_family"] == "Yellow"
    assert planet["grass_alt_primary_colour_family"] == "Green"
    assert planet["score_flags"] & score_flag_bit("grass")
    assert planet["atmosphere_fog_primary_family"] == "Orange / Red"
    assert planet["native_day_sky_family"] == "Cyan"
    assert planet["water_style_index"] == 4
    assert planet["sentinel_difficulty_reference_enum"] == 2
    assert planet["star_type"] == 3
    assert planet["can_own_moons"] is True
    assert planet["category_tree_numbers"] == [8]
    assert planet["floral_tree_numbers"] == [8]
    assert planet["fauna_generated_butterflock"] is True
    assert planet["fauna_generated_weird_butterfly"] is True
    assert planet["fauna_generated_any_butterfly"] is True
    assert planet["fauna_generated_butterfly"] is False
    assert result["positions"][1]["category_static_resource_ids"] == [10, 11]
    contract = build_full_detail_contract(planet, portal="1092FC199985", galaxy=1)
    basic = {item["key"]: item["value"] for group in contract["groups"] for item in group["items"]}
    assert basic["category"] == "浮花"
    assert basic["hqtree_numbers"] == "08"
    assert basic["butterflies"] == "蝶群、怪异蝶"


def test_missing_capture_does_not_create_false_butterfly_or_tree_values():
    planet = enrich_runtime_result({"positions": [{
        "biome": 0, "biome_subtype": 2, "planet_size": 3,
    }]})["positions"][0]
    assert "is_moon" not in planet
    assert planet["can_own_moons"] is False
    assert "fauna_generated_any_butterfly" not in planet
    assert "category_tree_numbers" not in planet


def test_new_fields_are_valid_in_json_and_txt_templates(tmp_path):
    registry = FrameworkRegistry(Path("framework/game_runtime"), tmp_path / "profiles")
    source = tmp_path / "new-fields.txt"
    source.write_text(
        "类型=筛选器\n编号=extended.fields\n名称=扩展字段\n评分版本=*\n"
        "[条件]\n浮花树号：(8)\n类别静态资源号：(10)\n主草色=白\n"
        "副草色=黄\n主草精确色号=500\n副草精确色号=55\n白天天空色=蓝\n"
        "主雾色=Orange / Red\n护卫难度引用枚举=2\n水体样式号=4\n"
        "星球生成上下文类别=2\n恒星类型号=3\n是卫星=否\n可拥有卫星=是\n"
        "任一蝶形生物存在=是\n", encoding="utf-8")
    item = registry.import_file(source, "filter")
    assert {"floral_tree_numbers", "category_static_resource_ids",
            "grass_alt_primary_colour_family", "native_day_sky_family",
            "fauna_generated_any_butterfly"} <= set(item.data["rule"]["all"][i]["field"]
                                                   for i in range(len(item.data["rule"]["all"])))
    assert registry.evaluate_filter("extended.fields", {
        "floral_tree_numbers": [8], "category_static_resource_ids": [10],
        "grass_primary_colour_family": "White / pale neutral",
        "grass_alt_primary_colour_family": "Yellow",
        "grass_primary_exact_colour_id": 500, "grass_alt_primary_exact_colour_id": 55,
        "native_day_sky_family": "Blue", "atmosphere_fog_primary_family": "Orange / Red",
        "sentinel_difficulty_reference_enum": 2, "water_style_index": 4,
        "planet_class": 2, "star_type": 3, "is_moon": False, "can_own_moons": True,
        "fauna_generated_any_butterfly": True,
    })


def test_field_anchor_requirements_are_part_of_survey_calibration():
    known = set(PROFILES[0].signatures) | set(PROFILES[0].callsites) | set(FEATURE_PROFILE_ANCHORS["survey"])
    known |= set(FEATURE_SIGNATURE_ANCHORS["survey"])
    for field, anchors in FIELD_ANCHOR_REQUIREMENTS.items():
        assert set(anchors) <= known, field
    assert {"load_model", "descriptor_context_host"} <= set(FEATURE_PROFILE_ANCHORS["survey"])


def test_calibration_report_summarises_all_survey_field_anchors():
    state = object.__new__(State)
    state.scanner = Mock()
    state.scanner.state.snapshot.return_value = {"running": False}
    state.settings = {"game_process_pid": 7}
    state.session = Mock()
    state.session.calibrate_current_version.return_value = {
        "anchors": {}, "product_version": "179292",
        "features": {
            "survey": {"available": True, "offset_checks": [], "field_checks": [
                {"field": "floral_tree_numbers", "available": True},
                {"field": "water_style_index", "available": False},
            ]},
        },
    }
    result = State.calibrate_game_version(state, 7)
    assert result["result"]["offset_summary"]["fields_passed"] == 1
    assert result["result"]["offset_summary"]["fields_failed"] == 1
    assert "生成字段锚点通过 1 项、未通过 1 项" in result["message"]


def test_palette_id_lookup_uses_float_bits_for_shared_display_colour():
    import json
    root = Path(__file__).resolve().parents[1]
    values = json.loads((root / "data/native_reference/palette_catalog.json").read_text(encoding="utf-8"))["colours"]
    shared = next(entry for entry in values if sum(item[0] == entry[0] for item in values) > 1)
    matches = [item for item in values if item[0] == shared[0]]
    for item in matches:
        rgba = [struct.unpack("<f", struct.pack("<I", bits))[0] for bits in item[3]]
        assert palette_entry(rgba)["id"] == values.index(item)
