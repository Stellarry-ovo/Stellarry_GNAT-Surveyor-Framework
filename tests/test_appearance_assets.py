from Stellarry_GNAT.data.appearance_assets import grass_records, grass_texture_records, _grass_preview_table
from Stellarry_GNAT.data.runtime_detail_projection import build_full_detail_contract


def test_absent_runtime_records_do_not_invent_grass():
    assert grass_records({"biome": 0, "biome_subtype": 1}) == []


def test_shared_texture_library_is_connected_to_clickable_field():
    texture, preview = next(iter(_grass_preview_table().items()))
    row = {"lush_grass_records": [{
        "texture_paths": [texture], "final_descriptor_name": "TEST_GRASS",
    }]}
    records = grass_records(row)
    assert records[0]["preview_url"] == preview["preview_url"]
    contract = build_full_detail_contract(row, portal="1092FC199985", galaxy=0)
    fields = [field for group in contract["groups"] for field in group["items"]]
    field = next(field for field in fields if field["key"] == "grass_appearance")
    assert field["asset_refs"] == [records[0]["id"]]
    assert contract["capabilities"]["grass_texture_previews"] is True


def test_unknown_texture_is_not_replaced_with_a_generic_image():
    assert grass_records({"lush_grass_records": [{
        "texture_paths": ["TEXTURES/MISSING.DDS"],
    }]})[0]["preview_url"] is None


def test_native_scrubgrass_selection_maps_only_selected_material():
    rows = grass_texture_records([{
        "resource_path": "MODELS/PLANETS/BIOMES/BARREN/PLANTS/SCRUBGRASS.SCENE.MBIN",
        "tokens": ["_SCRUBGRASS_4"],
    }])
    assert rows
    assert all("SCRUBGRASS4" in row["texture_paths"][0] for row in rows)
    assert all(row.get("preview_url") for row in grass_records({"lush_grass_records": rows}))


def test_unknown_descriptor_does_not_show_other_variants():
    assert grass_texture_records([{
        "resource_path": "MODELS/PLANETS/BIOMES/BARREN/PLANTS/SCRUBGRASS.SCENE.MBIN",
        "tokens": ["_NOT_A_REAL_VARIANT"],
    }]) == []
