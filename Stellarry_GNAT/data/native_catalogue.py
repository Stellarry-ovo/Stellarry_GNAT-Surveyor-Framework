"""Read-only interpretation of game-returned palette values.

The catalogue is a local translation of native palette and sky colour tables.
It never selects a palette or generates a planet fact; selection comes from
the running game's returned colours and indices.
"""
from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path
import struct
from typing import Any


ROOT = Path(__file__).resolve().parents[2]
CATALOGUE = ROOT / "data/native_reference/palette_catalog.json"


@lru_cache(maxsize=1)
def _catalogue() -> dict[str, Any]:
    payload = json.loads(CATALOGUE.read_text(encoding="utf-8"))
    families = tuple(payload["family_names"])
    broad = tuple(payload["broad_family_names"])
    by_bits = {}
    by_hex = {}
    ambiguous_hex = set()
    for identifier, (colour_hex, family_id, broad_id, bits) in enumerate(payload["colours"]):
        entry = {
            "id": identifier,
            "family": families[family_id],
            "broad_family": broad[broad_id],
        }
        by_bits[tuple(bits)] = entry
        if colour_hex in by_hex:
            ambiguous_hex.add(colour_hex)
        else:
            by_hex[colour_hex] = entry
    for colour_hex in ambiguous_hex:
        by_hex.pop(colour_hex, None)
    payload["by_bits"] = by_bits
    payload["by_hex"] = by_hex
    return payload


def _hex(value: Any) -> str | None:
    if not isinstance(value, (list, tuple)) or len(value) < 3:
        return None
    try:
        channels = [max(0, min(255, round(float(channel) * 255))) for channel in value[:3]]
    except (TypeError, ValueError):
        return None
    return "#" + "".join(f"{channel:02X}" for channel in channels)


def palette_entry(rgba: Any) -> dict[str, Any] | None:
    if not isinstance(rgba, (list, tuple)) or len(rgba) < 3:
        return None
    try:
        channels = [float(rgba[index]) for index in range(3)]
        alpha = float(rgba[3]) if len(rgba) > 3 else 1.0
        bits = tuple(
            struct.unpack("<I", struct.pack("<f", value))[0]
            for value in (*channels, alpha)
        )
    except (TypeError, ValueError, struct.error):
        return None
    catalogue = _catalogue()
    found = catalogue["by_bits"].get(bits)
    if found is not None:
        return found
    colour = _hex(rgba)
    return catalogue["by_hex"].get(colour) if colour else None


def surface_family(entry: dict[str, Any]) -> str:
    # The game's surface catalogue labels colour id 12 as dark olive green.
    return "Green" if entry["id"] == 12 else entry["family"]


def native_day_family(biome: Any, subtype: Any, index: Any) -> str | None:
    if any(isinstance(value, bool) or not isinstance(value, int) for value in (biome, subtype, index)):
        return None
    effective = 12 if subtype == 25 else 13 if subtype == 26 else biome
    tables = _catalogue()["native_day"]
    if not 0 <= effective < len(tables["list_by_biome"]):
        return None
    offset, count = tables["ranges"][tables["list_by_biome"][effective]]
    if not 0 <= index < count:
        return None
    family_id = tables["family_ids"][offset + index]
    if not 0 <= family_id < len(tables["family_names"]):
        return None
    return tables["family_names"][family_id]


def project_runtime_catalogue_fields(item: dict[str, Any]) -> dict[str, Any]:
    """Add exact colour and game-table interpretations without guessing absence."""
    grass = item.get("grass_colours") or ()
    grass_entry = palette_entry(grass[0]) if grass else None
    if grass_entry is not None:
        item["grass_primary_exact_colour_id"] = grass_entry["id"]
        item["grass_primary_colour_family"] = surface_family(grass_entry)
        item["grass_colour_family"] = surface_family(grass_entry)
    alt = item.get("grass_alt_colours") or ()
    alt_entry = palette_entry(alt[0]) if alt else None
    if alt_entry is not None:
        item["grass_alt_primary_exact_colour_id"] = alt_entry["id"]
        item["grass_alt_primary_colour_family"] = surface_family(alt_entry)
    leaves = item.get("leaf_colours") or ()
    leaf_entry = palette_entry(leaves[0]) if leaves else None
    if leaf_entry is not None:
        item.setdefault("leaf_primary_colour_family", surface_family(leaf_entry))
    if len(leaves) > 1:
        secondary = palette_entry(leaves[1])
        if secondary is not None:
            item.setdefault("leaf_secondary_colour_family", surface_family(secondary))
    palettes = item.get("palettes")
    if isinstance(palettes, list) and len(palettes) > 23:
        fog = palettes[23]
        fog_colours = fog.get("colours") if isinstance(fog, dict) else None
        fog_entry = palette_entry(fog_colours[0]) if fog_colours else None
        if fog_entry is not None:
            item["atmosphere_fog_primary_family"] = fog_entry["broad_family"]
    sky_family = native_day_family(
        item.get("biome"), item.get("biome_subtype"), item.get("day_colour_index")
    )
    if sky_family is not None:
        item["native_day_sky_family"] = sky_family
    if item.get("water_style_index") is None and item.get("water_colour_index") is not None:
        item["water_style_index"] = item["water_colour_index"]
    if (item.get("sentinel_difficulty_reference_enum") is None
            and item.get("sentinel_standard_level") is not None):
        item["sentinel_difficulty_reference_enum"] = item["sentinel_standard_level"]
    if item.get("star_type") is None and item.get("star_type_raw") is not None:
        item["star_type"] = item["star_type_raw"]
    if item.get("star_type") is None and item.get("system_star_type") is not None:
        item["star_type"] = item["system_star_type"]
    size = item.get("planet_size")
    if item.get("can_own_moons") is None and isinstance(size, int) and not isinstance(size, bool):
        item["can_own_moons"] = size in (0, 4)
    return item

