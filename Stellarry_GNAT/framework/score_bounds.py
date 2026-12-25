"""Compile conservative score bounds for the survey's scalar-field stage."""
from .conditions import Conditions, normalized
from .template_registry import score_flag_bit

# Wire order shared with survey_bounds.hpp. Only facts already final before
# object/role collection belong here. All other awards remain optimistic.
FACTS = (
    "stormless", "sentinel_low", "sentinel_high", "day_fog_full", "day_fog_partial",
    "sea", "water_8", "water_5", "water_3", "terrain_5", "terrain_3",
    "terrain_humid", "terrain_weather_10", "constant_rainbow", "night_hazard",
    "filter_76", "filter_minor", "filter_severe", "filter_hell",
)
INDEX = {"flags." + name: i for i, name in enumerate(FACTS)}


def _floor(node, facts, minimum):
    """None means impossible. An unknown OR arm must never raise the floor."""
    if "all" in node or "any" in node:
        conjunction = "all" in node
        values = [_floor(n, facts, minimum) for n in node["all" if conjunction else "any"]]
        if conjunction:
            return None if None in values else max(values, default=minimum)
        return min((v for v in values if v is not None), default=None)
    if facts.check_normalized(node)[0] is False:
        return None
    if node.get("field") in ("score", "raw_score", "score_with_grass"):
        value, op = node.get("value"), node["op"]
        if op == "in" and value and all(isinstance(v, int) for v in value):
            value, op = min(value), "gte"
        if isinstance(value, int) and op in ("eq", "gte", "gt"):
            return max(minimum, value + (op == "gt") - 8 * (node["field"] == "score_with_grass"))
    return minimum


def compile_bounds(data, predicate, minimum, categories):
    """Each row is subtype, optimistic margin with flags off, signed deltas.

    For each category select the same first matching system as final scoring.
    If selection depends on unavailable fields, leave it to the exact scorer.
    """
    rows, excluded = [], []
    for category, subtype in categories.items():
        facts = Conditions({"category": category, "biome": 0, "biome_subtype": subtype})
        floor = _floor(predicate, facts, minimum)
        if floor is None:
            excluded.append(subtype)
            continue
        systems = data.get("scoring_systems") or ()
        selected = data if not systems else None
        for system in systems:
            match = facts.check(system["scan_when"])[0]
            if match is None:
                break
            if match:
                selected = system
                break
        if not selected or not selected.get("rules"):
            continue
        margin = int(data.get("base_score", 0)) - floor
        weights = [0] * len(FACTS)
        for rule in selected["rules"]:
            node = normalized(rule["when"])
            points = rule["points"]
            index = INDEX.get(node.get("field"))
            if index is not None and node["op"] in ("truthy", "falsy"):
                if node["op"] == "falsy":
                    margin += points
                    points = -points
                weights[index] += points
            else:
                match = facts.check_normalized(node)[0]
                margin += max(0, points) if match is None else points * match
        # A required flag can also come from a mixed OR/NOT filter. Test
        # each polarity with every unrelated field left unknown. Encode only
        # proven failures; the penalty is a bound, never a scoring change.
        ceiling = margin + sum(max(0, w) for w in weights)
        if ceiling >= 0 and not predicate.get("always"):
            penalty = ceiling + 1
            for i, name in enumerate(FACTS):
                bit = score_flag_bit(name)
                for enabled in (False, True):
                    partial = Conditions(dict(facts.context, score_flags=bit if enabled else 0,
                                              score_flags_known_mask=bit))
                    required = _floor(predicate, partial, minimum)
                    if required is None or required > floor + ceiling:
                        if not enabled:
                            margin -= penalty
                        weights[i] += -penalty if enabled else penalty
        if margin + sum(max(0, w) for w in weights) < 0:
            excluded.append(subtype)
        elif margin + sum(min(0, w) for w in weights) < 0:
            row = [subtype, margin, *weights]
            if all(type(n) is int and abs(n) <= 2147483647 for n in row):
                rows.extend(row)
    return tuple(rows), tuple(excluded)
