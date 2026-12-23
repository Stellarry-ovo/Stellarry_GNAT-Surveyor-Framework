from __future__ import annotations

import struct

from Stellarry_GNAT.framework.template_registry import score_flag_bit
from Stellarry_GNAT.data.runtime_detail_projection import (
    build_full_detail_contract,
    enrich_runtime_result,
)


def _id_array(*values: str) -> str:
    return b"".join(value.encode("ascii").ljust(0x10, b"\0") for value in values).hex()


def test_runtime_projection_preserves_system_facts_and_groups_details() -> None:
    result = enrich_runtime_result({
        "portal": "10E100000057",
        "galaxy_index": 7,
        "galaxy_name": "Kikolgallr",
        "nms_version": "179292",
        "system_name": "Ardons",
        "system_seed": "0xE10700000057",
        "system_star_type": 0,
        "system_class": 0,
        "system_race": 1,
        "trading_class": 2,
        "wealth_class": 1,
        "planet_count": 1,
        "prime_planet_count": 2,
        "conflict_level": 1,
        "system_palettes": [],
        "positions": [{
            "slot": 0, "planet_name": "Edhabilli Inas", "planet_seed": "0x1",
            "biome": 0, "biome_subtype": 1, "planet_size": 1,
            "planet_class": 0, "terrain_setting_index": 1, "weather_index": 2,
            "storm_frequency": 0, "rainbow_type": 0, "sea_level": 120.0,
            "sentinel_standard_level": 0, "water_colour_index": 1,
            "water_selection_available": True, "water_selected_index": 1,
            "water_selection_weight": 0.75,
            "water_murkiness": 0.3, "water_emission_enum": 0,
            "foam_emission_enum": 2, "force_continents": False,
            "water_active_frequency": 0.625,
            "high_water_active_frequency": 0.25,
            "force_continental_noise": True,
            "screen_filter_index": 0, "has_sandworms": False,
            "storm_screen_filter_index": 3, "atmosphere_type": 1,
            "building_level": 2, "creature_life": 3, "planet_index": 4,
            "generation_prime": True, "sentinel_levels": [0, 1, 2, 3],
            "special_fauna": True, "inhabiting_race": 1,
            "in_abandoned_system": False, "in_empty_system": False,
            "in_gas_giant_system": False,
            "has_rings": True, "in_pirate_system": False,
            "palettes": [], "array_10_hex": "46495348000000000000000000000000",
            "array_20_hex": "504c414e545f4c555348000000000000504c414e545f49434f4e000000000000",
            "external_object_groups": [{"name": "CRYSTALS", "options": ["A.MBIN"]}],
        }],
    })
    planet = result["positions"][0]
    assert planet["system_seed"] == "0xE10700000057"
    assert planet["galaxy_name"] == "Kikolgallr"
    assert planet["system_name"] == "Ardons"
    assert planet["category"] == "标A"
    assert planet["fauna_presence_candidate_ids"] == ["FISH"]
    assert planet["extra_resource_hints"] == [
        {"hint": "PLANT_LUSH", "icon": "PLANT_ICON"}
    ]
    assert "flora_candidate_ids" not in planet
    assert "sea_crystals" not in planet
    assert planet["water_frequency"] == 0.625
    assert planet["deep_water_frequency"] == 0.25
    assert planet["force_continents"] is True
    assert planet["water_weight"] == 0.75
    contract = build_full_detail_contract(
        planet, portal="10E100000057", galaxy=8,
    )
    assert [group["title"] for group in contract["groups"]] == [
        "基础信息", "天空、天气与护卫", "海洋", "地表与植被",
        "生物与事件", "星系",
    ]
    assert contract["data_source"] == "CURRENT_GAME"
    creatures = next(group for group in contract["groups"] if group["id"] == "creatures")
    primary = next(item for item in creatures["items"] if item["key"] == "creature_primary")
    assert primary["asset_refs"] == ["creature:FISH"]
    ocean = next(group for group in contract["groups"] if group["id"] == "ocean")
    ocean_values = {item["key"]: item["value"] for item in ocean["items"]}
    assert ocean_values["water_frequency"] == 0.625
    assert ocean_values["deep_water_frequency"] == 0.25
    assert ocean_values["force_continents"] == "有"
    assert ocean_values["water_profile"] == "原生预设 1（WATERCOLOURS 加权选择结果）"
    assert ocean_values["water_weight"] == 0.75
    assert "water_colour_index" not in ocean_values
    basic = next(group for group in contract["groups"] if group["id"] == "basic")
    basic_values = {item["key"]: item["value"] for item in basic["items"]}
    assert basic_values["planet_index"] == 4
    assert basic_values["galaxy_name"] == "Kikolgallr"
    assert basic_values["system_name"] == "Ardons"
    assert basic_values["atmosphere_type"] == "1 · 正常大气层"
    assert basic_values["building_level"] == "2 · 中等"
    assert basic_values["generation_batch"] == "Prime"
    sky = next(group for group in contract["groups"] if group["id"] == "sky")
    assert {item["key"]: item["value"] for item in sky["items"]}["storm_filter"] == "索引 3"
    assert "3 · 腐化" in {item["key"]: item["value"] for item in sky["items"]}["sentinel_levels"]
    creature_values = {item["key"]: item["value"] for item in creatures["items"]}
    assert creature_values["creature_life"] == "3 · 丰富"
    assert creature_values["special_fauna"] == "有"
    system = next(group for group in contract["groups"] if group["id"] == "system")
    system_values = {item["key"]: item["value"] for item in system["items"]}
    assert system_values["inhabiting_race"] == "1 · 维吉恩战士"


def test_runtime_creature_roles_replace_candidate_only_display() -> None:
    contract = build_full_detail_contract({
        "creature_roles_available": True,
        "creature_roles": [{
            "creature_id": "CAT", "creature_type": 25,
            "terrain_tile_type": 1, "require_tag": "CAVE",
            "temperament": "UI_CREA_DESC_PREY2_1",
        }],
        "fauna_presence_candidate_ids": ["BIRD"],
    }, portal="100000000001", galaxy=1)
    creatures = next(group for group in contract["groups"] if group["id"] == "creatures")
    values = {item["key"]: item["value"] for item in creatures["items"]}
    assert values["fauna"] == "CAT"
    assert values["creature_primary"] == "猫型生物（CAT）"
    assert "CAT" in values["creature_roles"]
    assert "条件 CAVE" in values["creature_roles"]


def test_runtime_projection_rejects_mismatched_water_selection() -> None:
    result = enrich_runtime_result({
        "positions": [{
            "sea_level": 100.0,
            "water_colour_index": 3,
            "water_selection_available": True,
            "water_selected_index": 4,
            "water_selection_weight": 0.5,
        }],
    })
    assert "water_weight" not in result["positions"][0]
    assert "water_profile_record" not in result["positions"][0]
    assert "foam_hue" not in result["positions"][0]


def test_runtime_projection_decodes_selected_native_water_record() -> None:
    record = bytearray(0x80)
    colours = (
        (0x00, (0.2, 0.4, 0.8, 1.0)),
        (0x10, (0.3, 0.6, 0.9, 1.0)),
        (0x20, (0.5, 1.0, 1.5, 1.0)),
        (0x30, (0.986, 1.744, 2.0, 1.0)),
        (0x40, (0.25, 0.5, 1.0, 1.0)),
        (0x50, (0.1, 0.2, 0.4, 1.0)),
    )
    for offset, rgba in colours:
        struct.pack_into("<4f", record, offset, *rgba)
    for offset, value in (
        (0x60, 80.0), (0x64, 50.0), (0x68, 4.0), (0x6C, 2.0),
        (0x70, 0.75), (0x74, 1.25), (0x78, 0.5),
    ):
        struct.pack_into("<f", record, offset, value)

    result = enrich_runtime_result({"positions": [{
        "sea_level": 100.0,
        "water_colour_index": 1,
        "water_selection_available": True,
        "water_selected_index": 1,
        "water_selection_weight": 0.75,
        "water_selected_record_hex": record.hex(),
    }]})
    planet = result["positions"][0]
    assert planet["foam_hue"] == "#7EDEFF"
    assert planet["water_profile_record"]["selection_weighting"] == 0.75
    assert planet["water_profile_record"]["foam_emission_colour"] == [
        0.9860000014305115, 1.74399995803833, 2.0, 1.0,
    ]
    contract = build_full_detail_contract(
        planet, portal="1092FC199985", galaxy=1,
    )
    ocean = next(group for group in contract["groups"] if group["id"] == "ocean")
    values = {item["key"]: item["value"] for item in ocean["items"]}
    assert values["foam_hue"] == "#7EDEFF"
    assert values["water_foam_emission_colour"] == "#7EDEFF"
    assert values["water_min_scatter_distance"] == 4.0
    assert values["water_surface_absorption_multiplier"] == 0.5


def test_surface_colours_use_runtime_captures_not_overwritten_palette_slots() -> None:
    palettes = [
        {"colours": [[0.0, 0.0, 0.0, 1.0]], "colour_indices": [index]}
        for index in range(64)
    ]
    contract = build_full_detail_contract({
        "palettes": palettes,
        "grass_palette_available": True,
        "grass_colours": [[1.0, 0.0, 0.0, 1.0]],
        "grass_colour_indices": [7],
        "grass_alt_palette_available": True,
        "grass_alt_colours": [[1.0, 1.0, 0.0, 1.0]],
        "grass_alt_colour_indices": [51],
        "leaf_colours": [[0.0, 1.0, 0.0, 1.0]],
        "leaf_colour_indices": [8],
        "sand_colours": [[0.0, 0.0, 1.0, 1.0]],
        "sand_colour_indices": [9],
    }, portal="1092FC199985", galaxy=1)
    surface = next(group for group in contract["groups"] if group["id"] == "surface")
    values = {item["key"]: item["value"] for item in surface["items"]}
    assert values["grass_colour"] == "索引 7 · #FF0000"
    assert values["leaf_colour"] == "索引 8 · #00FF00"
    assert values["sand"] == "索引 9 · #0000FF"
    assert values["grass_alt_colour"] == "索引 51 · #FFFF00"


def test_generated_record_uses_native_water_cave_and_summary_offsets() -> None:
    record = bytearray(0x170)
    record[:5] = b"Alpha"
    struct.pack_into("<I", record, 0x80, 0)
    struct.pack_into("<I", record, 0x84, 14)
    record[0x88:0x8F] = b"YELLOW2"
    record[0x98:0x9D] = b"LUSH1"
    record[0xA8:0xAE] = b"WATER1"
    struct.pack_into("<I", record, 0xB8, 2)
    record[0x120:0x124] = b"\x01\x01\x01\x01"
    record[0x124:0x128] = b"\x00\x01\x01\x01"
    record[0x128:0x12C] = b"\x00\x01\x00\x00"
    record[0x12C:0x130] = b"\x00\x00\x00\x01"
    record[0x131] = 1
    record[0x132] = 1
    struct.pack_into("<I", record, 0x134, 9)
    struct.pack_into("<I", record, 0x164, 12)
    struct.pack_into("<I", record, 0x168, 3)
    record[0x16C] = 1

    result = enrich_runtime_result({
        "positions": [{
            "planet_name": "Alpha", "biome": 0, "biome_subtype": 14,
            "common_substance_id": "YELLOW2", "uncommon_substance_id": "LUSH1",
            "rare_substance_id": "WATER1", "building_level": 2,
            "has_rings": True, "weather_intensity": 1, "generation_prime": True,
            "terrain_setting_index": 9, "weather_index": 12, "storm_frequency": 3,
            "has_scrap": True, "sea_level": 120, "record_hex": record.hex(),
        }],
    })
    planet = result["positions"][0]
    assert planet["generated_record_consistent"] is True
    assert planet["water_active"] is True
    assert planet["high_water"] is True
    assert planet["caves"] is True
    assert planet["generated_record"]["sentinel_high_per_difficulty"] == [False, True, False, False]
    assert planet["generated_record"]["sentinel_corrupt_per_difficulty"] == [False, False, False, True]


def test_descriptor_truth_requires_sandworm_final_commit() -> None:
    token = b"_SET_BONEXRARE\0".ljust(0x20, b"\0")
    result = enrich_runtime_result({
        "positions": [{
            "has_sandworms": True,
            "external_object_groups": [{
                "name": "MAIN", "options": ["NOT_A_BONEXRARE_RESULT.MBIN"],
            }],
            "descriptor_calls": [{
                "resource_path": "MODELS/PLANETS/CREATURES/SANDWORM.SCENE.MBIN",
                "token_count": 1,
                "tokens_hex": token.hex(),
            }],
        }],
    })
    planet = result["positions"][0]
    assert planet["sandworm_set"] == "_SET_BONEXRARE"
    assert planet["bone_dragon"] is True
    assert "ordinary_titan_worm" not in planet


def test_native_system_sun_count_is_propagated_without_replay() -> None:
    result = enrich_runtime_result({
        "system_sun_count": 1,
        "system_sun_count_status": "CURRENT_GAME_NATIVE_BASE_SELECTION",
        "system_sun_count_runtime_final": 3,
        "system_sun_count_runtime_status": "CURRENT_GAME_NATIVE_CONTEXT_RESULT",
        "system_sun_count_context_override": True,
        "positions": [{}],
    })
    planet = result["positions"][0]
    assert planet["sun_count"] == 1
    assert planet["sun_count_status"] == "CURRENT_GAME_NATIVE_BASE_SELECTION"
    assert planet["sun_count_runtime_final"] == 3
    assert planet["sun_count_context_override"] is True


def test_runtime_scoring_tracks_proved_false_separately_from_unknown() -> None:
    result = enrich_runtime_result({
        "conflict_level": 1,
        "positions": [{
            "biome": 0, "biome_subtype": 1,
            "weather_index": 2, "storm_frequency": 0,
            "sentinel_standard_level": 0, "day_colour_index": 0,
            "sea_level": 120.0, "water_colour_index": 2,
            "has_sandworms": False, "terrain_setting_index": 1,
            "rainbow_type": 0, "has_rings": False,
            "foam_emission_enum": 0, "planet_size": 1,
            "screen_filter_index": 0, "in_pirate_system": False,
            "array_10_hex": "46495348000000000000000000000000",
            "external_object_groups": [],
            "grass_palette_available": True,
            "grass_colour_indices": [12, 7, 9, 6, 5],
        }],
    })
    planet = result["positions"][0]
    assert planet["score_flags"] != 0
    assert planet["score_flags_known_mask"] & planet["score_flags"] == planet["score_flags"]
    assert "grass" not in planet["score_flag_unknowns"]
    assert planet["is_green_grass"] is True
    assert planet["is_white_grass"] is False
    assert planet["is_pink_grass"] is False
    assert planet["legacy_grass_flags"] == 1
    assert "has_moon" in planet["score_flag_unknowns"]
    assert "rings" not in planet["score_flag_unknowns"]


def test_runtime_grass_uses_probe_subtype_rules_and_native_source_index() -> None:
    result = enrich_runtime_result({
        "positions": [
            {"biome": 0, "biome_subtype": 1, "grass_palette_available": True,
             "grass_colour_indices": [0]},
            {"biome": 0, "biome_subtype": 1, "grass_palette_available": True,
             "grass_colour_indices": [3]},
            {"biome": 0, "biome_subtype": 3, "grass_palette_available": True,
             "grass_colour_indices": [0]},
            {"biome": 0, "biome_subtype": 7, "grass_palette_available": True,
             "grass_colour_indices": [4]},
            {"biome": 0, "biome_subtype": 20, "grass_palette_available": True,
             "grass_colour_indices": [49]},
            {"biome": 0, "biome_subtype": 25, "grass_palette_available": True,
             "grass_colour_indices": [36]},
            {"biome": 0, "biome_subtype": 27, "grass_palette_available": True,
             "grass_colour_indices": [9]},
        ],
    })
    planets = result["positions"]
    assert planets[0]["legacy_grass_flags"] == 2
    assert planets[1]["legacy_grass_flags"] == 4
    assert planets[2]["legacy_grass_flags"] == 1
    assert planets[3]["legacy_grass_flags"] == 1
    assert planets[4]["legacy_grass_flags"] == 4
    assert planets[5]["legacy_grass_flags"] == 4
    assert planets[6]["legacy_grass_flags"] == 1
    assert all("grass" not in planet["score_flag_unknowns"] for planet in planets)


def test_runtime_grass_remains_unknown_without_lush_native_capture() -> None:
    result = enrich_runtime_result({
        "positions": [
            {"biome": 4, "biome_subtype": 1, "grass_palette_available": True,
             "grass_colour_indices": [12]},
            {"biome": 0, "biome_subtype": 1, "grass_palette_available": False,
             "grass_colour_indices": [12]},
        ],
    })
    for planet in result["positions"]:
        assert "grass" in planet["score_flag_unknowns"]
        assert "legacy_grass_flags" not in planet


def test_runtime_tree_bubble_underwater_sand_and_fauna_scoring() -> None:
    result = enrich_runtime_result({
        "positions": [{
            "biome": 0, "biome_subtype": 20, "weather_index": 12,
            "runtime_semantic_available": True,
            "grass_palette_available": True,
            "grass_colour_indices": [49],
            "grass_colours": [[.780, .400, .580, 1.0]],
            "leaf_colours": [[.412, .118, .055, 1.0], [.129, .275, .187, 1.0]],
            "sand_colours": [[.053, .050, .047, 1.0], [.689, .686, .602, 1.0]],
            "external_object_groups": [{
                "name": "UNDERWATER",
                "options": [
                    "METADATA/SIMULATION/SOLARSYSTEM/BIOMES/UNDERWATER/"
                    "UNDERWATERLEAFCORAL.MBIN",
                ],
            }],
            "creature_roles_available": True,
            "creature_roles": [{
                "temperament": "UI_CREA_DESC_PLAYERPRED",
                "require_tag": "",
                "creature_id": "CAT",
                "terrain_tile_type": 1,
                "creature_type": 8,
            }],
        }],
    })
    planet = result["positions"][0]
    assert planet["treeless_compensation"] is True
    assert planet["bubble_climate_present"] is True
    assert planet["underwater_decoration_display"] == "LEAFCORAL"
    assert planet["sea_crystals"] is True
    assert planet["light_solid_sand"] is True
    assert planet["black_sand"] is True
    assert planet["if_has_playerpredator"] == 1
    assert planet["normal_fauna_scoring_exact"] is True
    assert not {
        "tree_1", "tree_2", "treeless", "bubble_climate",
        "sea_crystals", "light_sand", "black_sand", "normal_fauna",
    } & set(planet["score_flag_unknowns"])


def test_runtime_normal_fauna_matches_probe_role_rules() -> None:
    result = enrich_runtime_result({
        "positions": [{
            "biome": 0,
            "creature_roles_available": True,
            "creature_roles": [
                {"temperament": "", "require_tag": "ALIEN", "creature_id": "COW"},
                {"temperament": "", "require_tag": "", "creature_id": "ARTHROPOD"},
                {"temperament": "", "require_tag": "", "creature_id": "PROTOROLLER"},
            ],
        }, {
            "biome": 0,
            "creature_roles_available": True,
            "creature_roles": [
                {"temperament": "", "require_tag": "", "creature_id": "COW"},
            ],
        }],
    })
    hostile, normal = result["positions"]
    assert hostile["if_has_arthropod"] == 1
    assert hostile["if_has_alien"] == 1
    assert not hostile["score_flags"] & score_flag_bit("normal_fauna")
    assert normal["score_flags"] & score_flag_bit("normal_fauna")


def test_runtime_flying_worm_includes_eye_variant() -> None:
    result = enrich_runtime_result({
        "positions": [
            {"biome": 0, "array_10_hex": _id_array("HORROR_PET")},
            {"biome": 0, "array_10_hex": _id_array("FLYINGSNAKE")},
            {"biome": 0, "array_10_hex": _id_array("BIRD")},
        ],
    })
    eye_variant, ordinary_variant, unrelated = result["positions"]
    assert eye_variant["flying_worm_present"] is True
    assert ordinary_variant["flying_worm_present"] is True
    assert unrelated["flying_worm_present"] is False
    assert eye_variant["score_flags"] & score_flag_bit("flying_worm")
    assert ordinary_variant["score_flags"] & score_flag_bit("flying_worm")
    assert not unrelated["score_flags"] & score_flag_bit("flying_worm")


def test_runtime_moon_topology_drives_scoring_without_prime_alias() -> None:
    result = enrich_runtime_result({
        "planet_count": 4,
        "prime_planet_count": 2,
        "positions": [
            {"slot": 0, "planet_size": 0, "biome": 0},
            {"slot": 1, "planet_size": 0, "biome": 0},
            {"slot": 2, "planet_size": 3, "biome": 6},
            {"slot": 3, "planet_size": 2, "biome": 1},
            {"slot": 4, "planet_size": 2, "biome": 2},
            {"slot": 5, "planet_size": 2, "biome": 3},
        ],
    })
    planets = result["positions"]
    assert planets[2]["is_moon"] is True
    assert planets[2]["moon_parent_internal_slot"] == 1
    assert planets[1]["moon_count"] == 1
    assert planets[1]["has_moon"] is True
    assert planets[1]["true_moon"] is True
    assert "has_moon" not in planets[1]["score_flag_unknowns"]
    assert "true_moon" not in planets[1]["score_flag_unknowns"]
    assert planets[4]["is_moon"] is False


def test_giant_can_own_multiple_moons_but_true_moon_requires_one_dead_child() -> None:
    result = enrich_runtime_result({
        "planet_count": 0,
        "prime_planet_count": 4,
        "positions": [
            {"slot": 0, "planet_size": 4, "biome": 10},
            {"slot": 1, "planet_size": 3, "biome": 6},
            {"slot": 2, "planet_size": 3, "biome": 2},
            {"slot": 3, "planet_size": 3, "biome": 5},
        ],
    })
    giant = result["positions"][0]
    assert giant["moon_count"] == 3
    assert giant["dead_moon_count"] == 1
    assert giant["true_moon"] is True
    assert result["system_planet_body_count"] == 1
    assert result["system_moon_count"] == 3


def test_external_bonexrare_path_does_not_classify_bone_dragon() -> None:
    result = enrich_runtime_result({
        "positions": [{
            "has_sandworms": True,
            "external_object_groups": [{
                "name": "MAIN", "options": ["BONEXRARE_CANDIDATE.MBIN"],
            }],
        }],
    })
    planet = result["positions"][0]
    assert planet["bone_dragon"] is False
    assert "sandworm_set" not in planet
    assert "ordinary_titan_worm" not in planet


def test_runtime_grass_appearance_and_emissive_asset_use_descriptor_truth() -> None:
    grass_token = b"_GRASS_BLOBBY\0".ljust(0x20, b"\0")
    result = enrich_runtime_result({
        "positions": [{
            "descriptor_calls": [{
                "resource_path": (
                    "MODELS\\PLANETS\\BIOMES\\COMMON\\GRASS\\"
                    "BUBBLELUSHGRASS.SCENE.MBIN"
                ),
                "token_count": 1,
                "tokens_hex": grass_token.hex(),
            }],
        }],
    })
    planet = result["positions"][0]
    assert planet["glowing_grass_asset_available"] is True
    assert planet["any_emissive_grass_asset_available"] is True
    assert planet["grass_appearance"] == "BUBBLELUSHGRASS.SCENE：_GRASS_BLOBBY"
    contract = build_full_detail_contract(
        planet, portal="1092FC199985", galaxy=1,
    )
    surface = next(group for group in contract["groups"] if group["id"] == "surface")
    values = {item["key"]: item["value"] for item in surface["items"]}
    assert values["grass_appearance"] == "BUBBLELUSHGRASS.SCENE：_GRASS_BLOBBY"
    assert values["emissive_grass"] == "有"


def test_runtime_grass_fields_stay_unknown_without_descriptor_evidence() -> None:
    result = enrich_runtime_result({"positions": [{"descriptor_calls": []}]})
    planet = result["positions"][0]
    assert "grass_appearance" not in planet
    assert "glowing_grass_asset_available" not in planet
    contract = build_full_detail_contract(
        planet, portal="1092FC199985", galaxy=1,
    )
    surface = next(group for group in contract["groups"] if group["id"] == "surface")
    keys = {item["key"] for item in surface["items"]}
    assert "grass_appearance" not in keys
    assert "emissive_grass" not in keys


def test_runtime_space_sky_selection_is_shared_and_displayed() -> None:
    result = enrich_runtime_result({
        "space_sky_colour_set_raw": 1,
        "space_sky_colour_set": "Rare",
        "space_sky_colour_index": 37,
        "planet_count": 1,
        "prime_planet_count": 0,
        "positions": [{"slot": 0, "planet_size": 2}],
    })
    planet = result["positions"][0]
    assert planet["space_sky_colour_set"] == "Rare"
    assert planet["space_sky_colour_index"] == 37
    contract = build_full_detail_contract(
        planet, portal="1092FC199985", galaxy=1,
    )
    group = next(value for value in contract["groups"] if value["id"] == "space_sky")
    values = {item["key"]: item["value"] for item in group["items"]}
    assert values["space_sky_set"] == "稀有色表"
    assert values["space_sky_index"] == 37


def test_runtime_evidence_is_not_invented_when_capture_is_absent() -> None:
    contract = build_full_detail_contract(
        {}, portal="1092FC199985", galaxy=1,
    )
    evidence = next(
        (value for value in contract["groups"] if value["id"] == "runtime_evidence"),
        {"items": []},
    )
    keys = {item["key"] for item in evidence["items"]}
    assert "grass_generation_status" not in keys
    assert "external_status" not in keys
    assert "tree_path_status" not in keys
    assert "bone_dragon_status" not in keys


def test_runtime_evidence_group_is_hidden_even_when_capture_is_present() -> None:
    contract = build_full_detail_contract({
        "runtime_semantic_available": True,
        "grass_palette_available": True,
        "grass_alt_palette_available": True,
        "input_planet_seed": 123,
        "descriptor_resource_paths": ["HQTREE01.DESCRIPTOR.MBIN"],
    }, portal="1092FC199985", galaxy=1)
    assert all(group["id"] != "runtime_evidence" for group in contract["groups"])


def test_primary_creature_preview_is_exactly_one_asset() -> None:
    contract = build_full_detail_contract({
        "creature_roles_available": True,
        "creature_roles": [
            {"creature_id": "CAT", "creature_type": 1, "terrain_tile_type": 0},
            {"creature_id": "BIRD", "creature_type": 2, "terrain_tile_type": 0},
        ],
    }, portal="1092FC199985", galaxy=1)
    creatures = next(group for group in contract["groups"] if group["id"] == "creatures")
    primary = next(item for item in creatures["items"] if item["key"] == "creature_primary")
    assert primary["asset_refs"] == ["creature:CAT"]


def test_runtime_hqtree_catalog_matches_scanner_contract() -> None:
    contract = build_full_detail_contract({
        "biome": 0, "biome_subtype": 1,
        "lush_hqtree_numbers": [1, 2, 1],
    }, portal="1092FC199985", galaxy=1)
    surface = next(group for group in contract["groups"] if group["id"] == "surface")
    trees = next(item for item in surface["items"] if item["key"] == "hqtree_numbers")
    assert trees["value"] == "01、02"
    assert trees["asset_refs"] == ["tree:01", "tree:02"]
    assert {asset["id"] for asset in contract["asset_catalog"]} == {"tree:01", "tree:02"}


def test_lush_hqtree_empty_result_stays_pending_without_surface_capture() -> None:
    result = enrich_runtime_result({
        "positions": [{"biome": 0, "descriptor_calls": []}],
    })
    planet = result["positions"][0]
    assert planet["lush_hqtree_numbers"] == []
    assert planet["runtime_surface_capture_observed"] is False
    assert planet["lush_hqtree_capture_status"] == "AWAITING_SURFACE_RUNTIME"


def test_lush_hqtree_remains_pending_during_partial_surface_capture() -> None:
    result = enrich_runtime_result({
        "positions": [{
            "biome": 0,
            "descriptor_calls": [{
                "resource_path": "MODELS/PLANETS/BIOMES/COMMON/GRASS/CROSSGRASS.SCENE.MBIN",
                "token_count": 0,
                "tokens_hex": "",
            }],
        }],
    })
    planet = result["positions"][0]
    assert planet["runtime_surface_capture_observed"] is True
    assert planet["lush_hqtree_capture_status"] == "AWAITING_SURFACE_RUNTIME"
