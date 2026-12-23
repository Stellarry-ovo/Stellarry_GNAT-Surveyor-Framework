"""Public runtime field planning and compact survey projection."""

from __future__ import annotations

from typing import Any, Iterable


_COMPACT_BASE_FIELDS = {
    "slot", "planet_size", "x", "y", "z",
    "biome", "biome_subtype", "category", "score", "grade",
    "score_flags", "score_flags_known_mask", "score_flag_unknowns",
    "planet_seed", "default_procedural_planet_name", "planet_name",
    "scoring_profile", "search_filter", "intersection_plan_sha256",
    "scoring_system", "scoring_system_label", "scoring_tag", "scoring_tag_color", "scoring_breakdown", "available_scoring_systems",
    "runtime_stage", "full_detail_generated",
    "system_upload_status", "system_upload_query_state",
    "system_upload_checked_at_ns",
    "planet_upload_status", "planet_upload_query_state", "planet_upload_evidence",
    "planet_upload_checked_at_ns", "input_planet_seed", "input_planet_class",
    "input_discovery_variant",
}


def compact_runtime_result(
    item: dict[str, Any], required_fields: Iterable[str] = (),
) -> dict[str, Any]:
    """Keep scan identity, score evidence and fields required by the active plan.

    A ``flags.*`` requirement is represented by the native score flag bitset,
    rather than by copying the complete runtime response into the database.
    """
    fields = set(_COMPACT_BASE_FIELDS)
    fields.update(str(field) for field in required_fields if not str(field).startswith("flags."))
    compact = {key: item[key] for key in fields if key in item}
    compact["compact_result"] = True
    compact["detail_available"] = False
    return compact


__all__ = ["compact_runtime_result"]
