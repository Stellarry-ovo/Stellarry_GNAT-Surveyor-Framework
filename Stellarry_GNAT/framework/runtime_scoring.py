from __future__ import annotations

import colorsys
from typing import Any

from ..framework.template_registry import score_flag_bit


DEFAULT_GREEN_GRASS_INDICES = frozenset({
    12, 13, 16, 17, 18, 19, 27, 28, 29, 36, 37, 44, 45, 52, 53, 60, 61,
})

# Probe 3.4 / 1.5 classifies the native Grass palette source index with a
# subtype-specific table. The tuple order is green, white, pink.
SPECIAL_GRASS_INDEX_GROUPS = {
    3: (
        frozenset({
            0, 8, 20, 21, 22, 24, 25, 26, 27, 30, 31, 32, 33, 34,
            39, 40, 41, 42, 46, 47, 48, 49, 54, 55, 56, 57, 62, 63,
        }),
        frozenset(),
        frozenset(),
    ),
    7: (frozenset(range(0, 64, 4)), frozenset(), frozenset()),
    20: (
        frozenset({4, 5, 12, 13, 20, 21, 28, 29, 36, 37, 44, 45, 55, 63}),
        frozenset(),
        frozenset({49, 50, 57, 58}),
    ),
    25: (
        frozenset({4, 5, 6, 7, 12, 13, 14, 15, 20, 21, 22, 23,
                   28, 29, 30, 31, 50, 51, 58, 59}),
        frozenset(),
        frozenset({36, 37, 44, 45}),
    ),
    27: (
        frozenset({0, 1, 2, 3, 4, 5, 8, 9, 10, 11, 12, 13,
                   16, 17, 18, 19, 24, 25, 26, 27}),
        frozenset(),
        frozenset(),
    ),
}

PROBE_GREEN = 1 << 0
PROBE_BLACK = 1 << 1
PROBE_BROWN = 1 << 2
PROBE_GREY = 1 << 3
PROBE_COLOUR_ANCHORS = (
    ((.189, .028, .041), 0), ((.412, .118, .055), 0),
    ((.358, .149, .191), 0), ((.562, .235, .235), 0),
    ((.493, .258, .332), 0), ((.555, .269, .564), 0),
    ((.780, .400, .580), 0), ((.517, .268, .087), 0),
    ((.631, .333, .020), 0), ((.784, .412, .027), 0),
    ((.367, .287, .208), PROBE_BROWN), ((.464, .305, .219), 0),
    ((.278, .184, .204), 0), ((.388, .220, .184), 0),
    ((.612, .427, .129), 0), ((.577, .501, .388), 0),
    ((.850, .750, .200), 0), ((.700, .695, .558), 0),
    ((.310, .322, .204), PROBE_GREEN), ((.129, .275, .187), PROBE_GREEN),
    ((.263, .282, .165), PROBE_GREEN), ((.378, .420, .198), PROBE_GREEN),
    ((.249, .407, .318), PROBE_GREEN), ((.433, .660, .080), PROBE_GREEN),
    ((.400, .550, .250), PROBE_GREEN), ((.040, .422, .356), PROBE_GREEN),
    ((.134, .657, .427), PROBE_GREEN),
    ((.477, .458, .359), PROBE_GREEN | PROBE_GREY),
    ((.188, .282, .239), 0), ((.216, .376, .427), 0),
    ((.100, .350, .350), 0), ((.400, .700, .700), 0),
    ((.220, .278, .306), 0), ((.066, .255, .316), 0),
    ((.216, .357, .427), 0), ((.305, .417, .580), 0),
    ((.300, .600, .800), 0), ((.095, .437, .609), 0),
    ((.273, .222, .260), 0), ((.353, .263, .346), 0),
    ((.289, .148, .298), 0), ((.345, .281, .496), 0),
    ((.469, .147, .478), 0), ((.479, .412, .536), 0),
    ((.700, .600, .850), 0), ((.053, .050, .047), PROBE_BLACK),
    ((.325, .278, .278), PROBE_GREY), ((.437, .414, .381), PROBE_GREY),
    ((.493, .458, .422), PROBE_GREY), ((.532, .531, .496), PROBE_GREY),
    ((.689, .686, .602), 0), ((.678, .573, .518), 0),
)


def classify_probe_grass(subtype: int, source_index: int) -> tuple[bool, bool, bool]:
    """Return Probe-compatible green/white/pink facts for native Grass."""
    groups = SPECIAL_GRASS_INDEX_GROUPS.get(
        subtype,
        (DEFAULT_GREEN_GRASS_INDICES, frozenset({0}), frozenset({3})),
    )
    return tuple(source_index in group for group in groups)  # type: ignore[return-value]


def _probe_colour_flags(rgba: Any) -> int | None:
    if not isinstance(rgba, (list, tuple)) or len(rgba) < 3:
        return None
    try:
        r, g, b = (float(rgba[index]) for index in range(3))
    except (TypeError, ValueError):
        return None
    return min(
        PROBE_COLOUR_ANCHORS,
        key=lambda item: (
            .3 * (r - item[0][0]) ** 2
            + .59 * (g - item[0][1]) ** 2
            + .11 * (b - item[0][2]) ** 2
        ) ** .5,
    )[1]


def _underwater_decoration(item: dict[str, Any]) -> str:
    for group in item.get("external_object_groups") or ():
        if not isinstance(group, dict) or str(group.get("name", "")).upper() != "UNDERWATER":
            continue
        options = group.get("options") or ()
        if not options:
            return ""
        filename = str(options[0]).replace("\\", "/").rsplit("/", 1)[-1]
        stem = filename.rsplit(".", 1)[0]
        return stem.rsplit("UNDERWATER", 1)[-1].upper()
    return ""


def _integer(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _colour_family(colour: Any, source_index: int | None = None) -> str | None:
    if not isinstance(colour, (list, tuple)) or len(colour) < 3:
        return None
    try:
        red, green, blue = (
            min(max(float(value), 0.0), 1.0) for value in colour[:3]
        )
    except (TypeError, ValueError):
        return None
    # Surface palette entry 12 is the game's canonical green catalogue entry.
    if source_index == 12:
        return "Green"
    hue, saturation, value = colorsys.rgb_to_hsv(red, green, blue)
    degrees = hue * 360.0
    if value < 0.12:
        return "Black / very dark"
    if saturation < 0.10 and value > 0.85:
        return "White / pale neutral"
    if saturation < 0.15:
        return "Grey / neutral"
    if degrees < 15 or degrees >= 345:
        return "Red"
    if degrees < 40:
        return "Orange"
    if degrees < 70:
        return "Yellow"
    if degrees < 165:
        return "Green"
    if degrees < 195:
        return "Cyan"
    if degrees < 255:
        return "Blue"
    if degrees < 290:
        return "Purple"
    return "Pink / magenta"


def project_runtime_score_flags(item: dict[str, Any], *, colours_ready=False) -> dict[str, Any]:
    """Project only scoring facts proved by the current game Runtime.

    A false bit is meaningful only when the same bit is present in
    ``score_flags_known_mask``.  Consumers must reject a scoring profile when
    any required bit is absent from that mask.
    """
    flags = 0
    known = 0
    evidence: dict[str, str] = {}

    def set_fact(name: str, value: bool | None, detail: Any = "") -> None:
        nonlocal flags, known
        if value is None:
            return
        bit = score_flag_bit(name)
        known |= bit
        if value:
            flags |= bit
        evidence[name] = str(detail)

    if not colours_ready:
        project_surface_colours(item)
    _surface_score(item, set_fact)
    _environment_score(item, set_fact)
    unresolved = (
        "grass", "has_moon", "true_moon", "normal_fauna", "tree_1",
        "tree_2", "treeless", "bubble_climate", "sea_crystals",
        "light_sand", "black_sand",
    )
    item["score_flags"] = flags
    item["score_flags_known_mask"] = known
    item["score_flag_unknowns"] = [
        name for name in unresolved if not known & score_flag_bit(name)
    ]
    item["score_flag_evidence"] = evidence
    return item


def project_surface_colours(item):
    biome = _integer(item.get("biome"))
    subtype = _integer(item.get("biome_subtype"))
    grass_index: int | None = None
    grass_indices = item.get("grass_colour_indices")
    if (
        biome == 0
        and item.get("grass_palette_available") is True
        and isinstance(grass_indices, (list, tuple))
        and grass_indices
    ):
        grass_index = _integer(grass_indices[0])
    if biome == 0 and subtype is not None and grass_index is not None:
        green, white, pink = classify_probe_grass(subtype, grass_index)
        legacy_flags = int(green) | (int(white) << 1) | (int(pink) << 2)
        item.update({
            "is_green_grass": green,
            "is_white_grass": white,
            "is_pink_grass": pink,
            "legacy_grass_flags": legacy_flags,
            "legacy_grass_flags_exact": True,
            "grass_source_index": grass_index,
            "grass_classification_status": "CURRENT_GAME_NATIVE_PROBE_SEMANTICS",
        })
        if white:
            item["grass_colour_family"] = "White / pale neutral"
        elif pink:
            item["grass_colour_family"] = "Pink / magenta"
        elif green:
            item["grass_colour_family"] = "Green"
        else:
            grass_colours = item.get("grass_colours") or ()
            item["grass_colour_family"] = _colour_family(
                grass_colours[0] if grass_colours else None, grass_index,
            )

        leaf_colours = item.get("leaf_colours") or ()
        leaf_indices = item.get("leaf_colour_indices") or ()
        item["leaf_colour_family"] = _colour_family(
            leaf_colours[0] if leaf_colours else None,
            _integer(leaf_indices[0]) if leaf_indices else None,
        )
        sand_colours = item.get("sand_colours") or ()
        sand_indices = item.get("sand_colour_indices") or ()
        item["sand_colour_family"] = _colour_family(
            sand_colours[0] if sand_colours else None,
            _integer(sand_indices[0]) if sand_indices else None,
        )


def _surface_score(item, set_fact):
    subtype = _integer(item.get("biome_subtype"))
    indices = item.get("grass_colour_indices")
    if (_integer(item.get("biome")) == 0 and subtype is not None
            and item.get("grass_palette_available") is True
            and isinstance(indices, (list, tuple)) and indices and _integer(indices[0]) is not None):
        weather = _integer(item.get("weather_index"))
        green, white, pink = item["is_green_grass"], item["is_white_grass"], item["is_pink_grass"]
        sand_colours = item.get("sand_colours") or ()
        set_fact(
            "grass", bool(item["legacy_grass_flags"]),
            f"subtype={subtype}; native_grass_index={item['grass_source_index']}; "
            f"green={green}; white={white}; pink={pink}",
        )
        no_tree_subtype = subtype in {20, 21, 22, 23, 24}
        tree_points: int | None = None
        if white or pink:
            tree_points = 1 if no_tree_subtype else 2
        elif green:
            if no_tree_subtype:
                tree_points = 1
            else:
                grass_colours = item.get("grass_colours") or ()
                leaf_colours = item.get("leaf_colours") or ()
                grass_primary = _probe_colour_flags(
                    grass_colours[0] if grass_colours else None
                )
                leaf_primary = _probe_colour_flags(
                    leaf_colours[0] if len(leaf_colours) >= 1 else None
                )
                leaf_secondary = _probe_colour_flags(
                    leaf_colours[1] if len(leaf_colours) >= 2 else None
                )
                if subtype == 27 and grass_primary is not None:
                    tree_points = 2 if grass_primary & PROBE_GREEN else 0
                elif subtype in {13, 14, 25} and leaf_primary is not None:
                    tree_points = 2 if leaf_primary & PROBE_GREEN else 0
                elif subtype in {1, 2, 3, 7, 15, 19} and (
                    leaf_primary is not None and leaf_secondary is not None
                ):
                    tree_points = (
                        2 if leaf_primary & PROBE_GREEN
                        else (1 if leaf_secondary & PROBE_GREEN else 0)
                    )
                else:
                    tree_points = 0
        else:
            tree_points = 0
        if tree_points is not None:
            treeless = no_tree_subtype and tree_points == 1
            item.update({
                "tree_bonus": tree_points,
                "treeless_compensation": treeless,
                "tree_scoring_exact": True,
            })
            set_fact("tree_1", tree_points == 1 and not treeless, tree_points)
            set_fact("tree_2", tree_points == 2, tree_points)
            set_fact("treeless", treeless, f"subtype={subtype}; points={tree_points}")
            bubble = (
                treeless and subtype in {20, 21} and weather is not None
                and weather == 12
            )
            if weather is not None:
                item["bubble_climate_present"] = bubble
            set_fact(
                "bubble_climate", bubble if weather is not None else None,
                f"subtype={subtype}; weather={weather}; treeless={treeless}",
            )

        if len(sand_colours) >= 2:
            sand_primary = _probe_colour_flags(sand_colours[0])
            sand_secondary = _probe_colour_flags(sand_colours[1])
            if sand_primary is not None and sand_secondary is not None:
                black = bool((sand_primary | sand_secondary) & PROBE_BLACK)
                if subtype in {7, 20, 21}:
                    light = True
                elif subtype == 27:
                    light = bool(sand_primary & PROBE_GREY)
                else:
                    forbidden = PROBE_BLACK | (
                        PROBE_BROWN if white or pink else 0
                    )
                    light = (
                        not bool(sand_primary & PROBE_BLACK)
                        and not bool(sand_secondary & forbidden)
                    )
                item.update({
                    "light_solid_sand": light,
                    "black_sand": black,
                    "sand_scoring_exact": True,
                })
                set_fact("light_sand", light, f"subtype={subtype}")
                set_fact("black_sand", black, f"subtype={subtype}")


def _environment_score(item, set_fact):
    biome = _integer(item.get("biome"))
    subtype = _integer(item.get("biome_subtype"))
    weather = _integer(item.get("weather_index"))
    storm = _integer(item.get("storm_frequency"))
    sentinel = _integer(item.get("sentinel_standard_level"))
    day = _integer(item.get("day_colour_index"))
    sea_level = item.get("sea_level")
    water_index = _integer(item.get("water_colour_index"))
    terrain = _integer(item.get("terrain_setting_index"))
    conflict = _integer(item.get("conflict_level"))
    screen_filter = _integer(item.get("screen_filter_index"))
    planet_size = _integer(item.get("planet_size"))
    set_fact("base", None if biome is None else biome == 0, f"biome={biome}")
    set_fact(
        "stormless",
        None if storm is None or weather is None else storm == 0 and weather != 4,
        f"storm_frequency={storm}; weather={weather}",
    )
    set_fact("sentinel_low", None if sentinel is None else sentinel == 0, sentinel)
    set_fact("sentinel_high", None if sentinel is None else sentinel == 1, sentinel)
    set_fact(
        "day_fog_full",
        None if subtype is None or day is None else (
            (subtype != 25 and day == 0) or (subtype == 25 and day == 1)
        ),
        f"subtype={subtype}; day={day}",
    )
    set_fact(
        "day_fog_partial",
        None if subtype is None or day is None else (
            (subtype != 25 and day in {10, 11}) or
            (subtype == 25 and day in {0, 6})
        ),
        f"subtype={subtype}; day={day}",
    )
    try:
        has_sea = None if sea_level is None else float(sea_level) > 20.0
    except (TypeError, ValueError):
        has_sea = None
    set_fact("sea", has_sea, f"sea_level={sea_level}")
    if has_sea is False:
        for name in ("water_8", "water_5", "water_3"):
            set_fact(name, False, "no sea")
    elif has_sea is True and water_index is not None:
        set_fact("water_8", water_index in {0, 1, 2, 3, 4}, water_index)
        set_fact("water_5", water_index == 5, water_index)
        set_fact("water_3", water_index == 6, water_index)

    worms = item.get("has_sandworms")
    set_fact(
        "no_titan_worm",
        None if not isinstance(worms, bool) or subtype is None
        else (not worms or subtype == 24),
        f"has_sandworms={worms}; subtype={subtype}",
    )
    has_moon = item.get("has_moon")
    true_moon = item.get("true_moon")
    topology_status = item.get("moon_topology_status")
    if topology_status == "CURRENT_GAME_NATIVE_TOPOLOGY":
        set_fact(
            "has_moon", has_moon if isinstance(has_moon, bool) else None,
            f"moon_count={item.get('moon_count')}",
        )
        set_fact(
            "true_moon", true_moon if isinstance(true_moon, bool) else None,
            f"moon_count={item.get('moon_count')}; "
            f"dead_moon_count={item.get('dead_moon_count')}; size={planet_size}",
        )
    if terrain is not None:
        set_fact("terrain_5", terrain in {1, 2, 5, 6, 7}, terrain)
        set_fact("terrain_3", terrain in {12, 13, 18, 22, 23, 24, 25, 28}, terrain)
        set_fact(
            "terrain_humid", weather == 12 and terrain in {12, 13, 18}
            if weather is not None else None,
            f"terrain={terrain}; weather={weather}",
        )
        set_fact(
            "terrain_weather_10", weather == 10 and terrain in {12, 13, 18}
            if weather is not None else None,
            f"terrain={terrain}; weather={weather}",
        )

    evil_swarm = item.get("evil_swarm_present")
    if isinstance(evil_swarm, bool) and subtype is not None:
        set_fact(
            "no_evil_swarm", not evil_swarm or subtype == 25,
            f"evil_swarm={evil_swarm}; subtype={subtype}",
        )
    if item.get("creature_roles_available") is True:
        roles = item.get("creature_roles") or ()
        if isinstance(roles, (list, tuple)):
            player_predator = arthropod = alien = triceratops = False
            for role in roles:
                if not isinstance(role, dict):
                    continue
                creature = str(role.get("creature_id", ""))
                player_predator = player_predator or str(role.get("temperament", "")) == "UI_CREA_DESC_PLAYERPRED"
                arthropod = arthropod or creature == "ARTHROPOD"
                alien = alien or creature == "PROTOROLLER" or str(role.get("require_tag", "")) == "ALIEN"
                triceratops = triceratops or creature == "TRICERATOPS"
                if player_predator and arthropod and alien and triceratops:
                    break
            item.update({
                "if_has_playerpredator": int(player_predator),
                "if_has_triceratops": int(triceratops),
                "if_has_arthropod": int(arthropod),
                "if_has_alien": int(alien),
                "normal_fauna_scoring_exact": True,
            })
            set_fact(
                "normal_fauna", not (player_predator or arthropod or alien),
                f"player_predator={player_predator}; arthropod={arthropod}; "
                f"alien={alien}; role_count={len(roles)}",
            )
    if item.get("runtime_semantic_available") is True:
        underwater = _underwater_decoration(item)
        item["underwater_decoration_display"] = underwater
        sea_crystals = underwater in {"CRYSTALS", "LEAFCORAL"}
        item["sea_crystals"] = sea_crystals
        set_fact("sea_crystals", sea_crystals, underwater or "no UNDERWATER selection")
    pirate = item.get("in_pirate_system")
    if conflict is not None and isinstance(pirate, bool):
        set_fact(
            "non_hostile_system", conflict in {0, 1} and not pirate,
            f"conflict={conflict}; pirate={pirate}",
        )
    rainbow = _integer(item.get("rainbow_type"))
    set_fact("constant_rainbow", None if rainbow is None else rainbow == 0, rainbow)
    rings = item.get("has_rings")
    set_fact("rings", rings if isinstance(rings, bool) else None, rings)
    foam = _integer(item.get("foam_emission_enum"))
    set_fact("foam_emission", None if foam is None else foam != 0, foam)
    set_fact(
        "giant_compensation", None if planet_size is None else planet_size == 4,
        planet_size,
    )
    flying = item.get("flying_worm_present")
    set_fact("flying_worm", flying if isinstance(flying, bool) else None, flying)
    night_hazard = item.get("night_hazard_drain")
    set_fact(
        "night_hazard",
        night_hazard if isinstance(night_hazard, bool) else None,
        night_hazard,
    )
    if screen_filter is not None:
        set_fact("filter_76", screen_filter == 76, screen_filter)
        set_fact("filter_minor", screen_filter in {9, 20, 41, 42, 82}, screen_filter)
        set_fact("filter_severe", screen_filter in {15, 75, 77, 78, 80}, screen_filter)
        set_fact(
            "filter_hell",
            screen_filter != 0 and screen_filter not in {
                9, 15, 20, 41, 42, 75, 76, 77, 78, 80, 82,
            },
            screen_filter,
        )

__all__ = ["classify_probe_grass", "project_runtime_score_flags"]
