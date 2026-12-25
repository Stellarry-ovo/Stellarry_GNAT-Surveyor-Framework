from pathlib import Path
import random
import subprocess

import pytest

from Stellarry_GNAT.framework.conditions import Conditions
from Stellarry_GNAT.framework.intersection_plan import compile_intersection_plan, _LUSH_CATEGORY_SUBTYPES
from Stellarry_GNAT.framework.runtime_scoring import project_runtime_score_flags
from Stellarry_GNAT.framework.score_bounds import compile_bounds, FACTS
from Stellarry_GNAT.framework.scoring_systems import select_system
from Stellarry_GNAT.framework.template_registry import FrameworkRegistry, score_flag_bit, evaluate_rule
from Stellarry_GNAT.data.runtime_detail_projection import enrich_runtime_result


def test_colour_or_and_unknown_are_not_split():
    def colour(field, value):
        return {"field": field + "_colour_family", "op": "eq", "value": value}
    gate = {"rule": {"any": [colour("grass", "White / pale neutral"),
                             {"all": [colour("grass", "Yellow"), colour("leaf", "Yellow")]}]}}
    for grass, leaf, rejected in [
        ("White / pale neutral", "Green", False), ("Yellow", "Yellow", False),
        ("Green", "Yellow", True), ("Yellow", "Green", True), ("Yellow", None, False),
    ]:
        item = dict(biome=0, biome_subtype=14, grass_colour_family=grass, leaf_colour_family=leaf)
        enrich_runtime_result({"positions": [item]}, early_gates=[gate])
        assert (item.get("runtime_stage") == "FILTER_REJECTED") == rejected
        assert ("fauna_presence_candidate_ids" in item) != rejected


def test_rejected_moon_still_counts():
    planet = dict(slot=0, biome=0, biome_subtype=14, planet_size=0)
    moon = dict(slot=1, biome=0, biome_subtype=2, planet_size=3, runtime_stage="SCORE_REJECTED")
    enrich_runtime_result(dict(planet_count=2, prime_planet_count=0, positions=[planet, moon]))
    assert planet["moon_count"] == 1 and "score_flags" not in moon


def test_threshold_and_mixed_branches():
    storm = {"field": "flags.stormless", "op": "truthy"}
    unknown = {"field": "flags.flying_worm", "op": "truthy"}
    data = dict(base_score=70, rules=[dict(when=storm, points=20),
                                    dict(when=unknown, points=-30)])
    categories = {"浮花": 14}
    floor = {"field": "score", "op": "gte", "value": 90}
    rows, excluded = compile_bounds(data, floor, 0, categories)
    assert not excluded and rows[1] < 0 and rows[1] + rows[2] == 0
    assert compile_bounds(data, floor, 91, categories)[1] == (14,)
    assert compile_bounds(data, {"any": [floor, unknown]}, 0, categories) == ((), ())
    guarded = {"any": [floor, {"not": storm}]}
    assert compile_bounds(data, guarded, 0, categories) == ((), ())
    rows, _ = compile_bounds(data, {"not": storm}, 0, categories)
    assert rows[1] >= 0 and rows[1] + rows[2] < 0
    data["rules"][1]["points"] = 20
    assert compile_bounds(data, floor, 0, categories) == ((), ())


@pytest.mark.parametrize("profile", ["v1.6.7", "v1.6.8", "v2.0"])
def test_native_score_bounds(tmp_path, profile):
    registry = FrameworkRegistry(Path("framework"), tmp_path)
    if profile not in {item.id for item in registry.list("scoring")}:
        pytest.skip(f"可选评分模板 {profile} 未包含在当前发布包中")
    template = registry.get("scoring", profile)
    data = template.data
    rng = random.Random(17)
    lines, expected = [], []
    for minimum in (50, 90, 100):
        plan = compile_intersection_plan(template, registry.get("filter", "universal.no_filter"),
                                         minimum_score=minimum)
        width = len(FACTS) + 2
        rows = plan.score_bounds
        table = {rows[i]: rows[i:i+width] for i in range(0, len(rows), width)}
        for category, subtype in _LUSH_CATEGORY_SUBTYPES.items():
            for _ in range(32):
                values = [subtype, rng.randrange(2), rng.randrange(14), rng.randrange(3),
                          rng.choice([0, 1, 6, 10, 11, 12]), rng.choice([0, 20, 21, 80]),
                          rng.randrange(9), rng.randrange(30), rng.randrange(2),
                          rng.choice([0, 0, 0, 9, 15, 76, 84])]
                item = dict(zip(("biome_subtype", "storm_frequency", "weather_index",
                                 "sentinel_standard_level", "day_colour_index", "sea_level",
                                 "water_colour_index", "terrain_setting_index", "rainbow_type",
                                 "screen_filter_index"), values))
                item.update(category=category, biome=0, night_hazard_drain=values[2] == 1)
                project_runtime_score_flags(item)
                flags = item["score_flags"]
                system = select_system(data, Conditions(item)) or data
                item.update(grass_primary_colour_family="Green", leaf_primary_colour_family="Green",
                            leaf_secondary_colour_family="Green", native_space_sky_colour_set_raw=0,
                            native_space_sky_colour_index=0, native_system_sun_count=1,
                            conflict_level_raw=0, moon_count=1, water_active=True,
                            underwater_decoration_index=1, has_rings=False)
                item["score_flags"] |= rng.getrandbits(64) & ~item["score_flags_known_mask"]
                score = data.get("base_score", 0) + sum(
                    rule["points"] for rule in system["rules"] if evaluate_rule(rule["when"], item))
                if subtype not in table:
                    assert subtype not in plan.excluded_subtypes or score < minimum
                    continue
                row = table[subtype]
                margin = row[1] + sum(weight for key, weight in zip(FACTS, row[2:])
                                      if flags & score_flag_bit(key))
                assert margin >= score - minimum
                lines.append(" ".join(map(str, [*values, *row])))
                expected.append(str(int(margin < 0)))
    assert set(expected) == {"0", "1"}
    exe = Path(".build/score_gate_check/survey_bounds_check.exe")
    if exe.exists():
        result = subprocess.run([str(exe)], input="\n".join(lines)+"\n", text=True,
                                capture_output=True, check=True)
        assert result.stdout.splitlines() == expected
