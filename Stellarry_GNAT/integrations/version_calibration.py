from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import struct
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
from .function_signatures import SIGNATURES, SIGNATURE_KINDS
from .calibration_progress import advance
from .entry_path_calibration import ReachabilityReport, trace_entry_paths
from .calibration_contracts import (
    FEATURE_CALL_ORDINALS,
    signature_call_offsets,
    validate_feature_anchor,
    pe_pointer_at_rva,
)


SCHEMA_VERSION = 7
# Bump when semantic validation changes without a signature/profile change.
CALIBRATION_CONTRACT_REVISION = 9
RESTORE_PREPARE_CURRENT = (
    "89 88 ? ? ? ? 48 8D 8D ? ? ? ? C6 80 ? ? ? ? 01 "
    "48 8B 1D ? ? ? ? E8 ? ? ? ?"
)
RESTORE_PREPARE_LEGACY = (
    "89 88 ? ? ? ? C6 80 ? ? ? ? 01 48 8D 05 ? ? ? ? "
    "48 8B 0D ? ? ? ? 48 89 45 ? 48 81 C1 ? ? ? ?"
)
# Native-only patterns that are not part of the Python feature signature
# registry. They are included in the entry-anchored native resolution map so
# the injected runtime never has to fall back to scanning the full .text.
NATIVE_EXTRA_SIGNATURES = (
    "48 89 5C 24 ? 57 48 83 EC ? 80 B9 ? ? ? ? ? 48 8B F9 BB",
    "48 8B C4 44 88 40 ? 55 56 41 54 41 55 41 57 48 8D A8 ? ? ? ? "
    "48 81 EC ? ? ? ? 0F 10 42 30 4C 8B E2 0F 58 42 40",
    "44 88 4C 24 ? 4C 89 44 24 ? 48 89 54 24 ? 48 89 4C 24 ? 55 41 55",
    "44 89 4C 24 20 4C 89 44 24 18 89 54 24 10 55 53 56 57 41 54 41 55 "
    "41 56 41 57 48 8D AC 24 98 FC FF FF",
    "48 8B C4 55 53 56 41 54 41 56 48 8D A8 18 FF FF FF "
    "48 81 EC C0 01 00 00",
    "48 89 5C 24 ? 48 89 6C 24 ? 48 89 74 24 ? 57 41 56 41 57 "
    "48 83 EC 70 48 8B F1",
)

@dataclass(frozen=True)
class CalibrationProfile:
    identifier: str
    package: str
    signatures: dict[str, str]
    callsites: dict[str, tuple[str, int, str | None]]
    planet_abi: dict[str, int]


PROFILES = (
    CalibrationProfile(
        identifier="v7x-36c0",
        package="adaptive_v7x_36c0",
        signatures={
            "game_state_update": (
                "48 8B C4 48 89 58 10 48 89 70 18 48 89 78 20 55 41 54 41 55 "
                "41 56 41 57 48 8D A8 ? ? ? ? 48 81 EC ? ? ? ? F3 0F 10 91"
            ),
            "solar_constructor": (
                "48 89 5C 24 ? 48 89 6C 24 ? 48 89 74 24 ? 48 89 7C 24 ? "
                "41 56 48 83 EC 30 45 33 F6 48 C7 41 08 FF FF FF FF "
                "4C 89 71 10 48 8B F9 44 88 71 18 48 83 C1 20"
            ),
            "generate_solar": (
                "44 88 4C 24 ? 53 56 57 41 54 41 55 41 56 41 57 48 83 EC 50 "
                "4C 8B F2 44 89 01 49 C1 EE 20 4C 8B CA 44 8B D2 45 0F B6 E6"
            ),
            "system_sun_count": (
                "F3 0F 10 0D ? ? ? ? 33 C0 F3 0F 10 91 80 20 00 00 8B D0 "
                "0F 28 C1 4C 8B C1 F3 0F 5C 05 ? ? ? ? F3 0F 5C 0D ? ? ? ? "
                "0F 2F D0 0F 97 C2"
            ),
            "load_model": (
                "48 89 5C 24 ? 44 88 4C 24 ? 44 88 44 24 ? 55 56 57 41 54 "
                "41 55 41 56 41 57 48 8D AC 24 ? ? ? ? B8 90 1E 00 00"
            ),
            "descriptor_context_host": (
                "48 89 5C 24 20 48 89 4C 24 08 55 57 41 56 48 8D 6C 24 C9 "
                "48 81 EC C0 00 00 00 48 8B 5D 77"
            ),
            "solar_destructor": (
                "48 89 5C 24 ? 48 89 74 24 ? 57 48 83 EC 20 48 8B D9 "
                "48 81 C1 A0 36 00 00 E8 ? ? ? ? 48 8D 8B 70 36 00 00 "
                "E8 ? ? ? ? 48 8D 8B 50 10 00 00"
            ),
            "restore_local_load": (
                "48 83 EC 48 48 8B 0D ? ? ? ? 33 D2 48 81 C1 20 90 84 00 "
                "E8 ? ? ? ? 48 8B 0D ? ? ? ? "
                "48 81 C1 20 90 84 00 E8 ? ? ? ? 45 33 C9"
            ),
            "restore_ui_action": (
                "48 83 EC ? 48 8B 0D ? ? ? ? 33 D2 48 81 C1 ? ? ? ? "
                "C6 05 ? ? ? ? 00 E8 ? ? ? ? 45 33 C9 48 8D 15 ? ? ? ? "
                "41 B8 E8 03 00 00"
            ),
            "restore_options_prepare": RESTORE_PREPARE_LEGACY,
            "state_change": (
                "48 89 6C 24 ? 48 89 74 24 ? 57 48 83 EC ? "
                "4C 8B 51 ? 49 8B E8 4C 8B 1D ? ? ? ? 48 8B F9 "
                "48 8B 35 ? ? ? ? 48 89 5C 24 ?"
            ),
            "planet_data_cleanup_callsite": (
                "48 8D 8D A0 01 00 00 41 C6 86 33 01 00 00 01 0F 94 C0 "
                "41 88 86 31 01 00 00 E8 ? ? ? ? 4C 8D 9C 24 B8 3D 00 00"
            ),
            "planet_category_stage_callsite": (
                "41 89 87 ? ? ? ? 4C 8D 8D ? ? ? ? 41 89 97 ? ? ? ? "
                "49 8B CF 44 8B 46 ? 48 8D 95 ? ? ? ? 44 88 6C 24 ? "
                "E8 ? ? ? ? 44 38 6D ? 74"
            ),
            "water_selection_callsite": (
                "41 80 BF D0 06 00 00 00 74 0B 49 8B D6 49 8B CD "
                "E8 ? ? ? ? 41 80 7F 78 00"
            ),
            "descriptor_recursive": (
                "48 89 5C 24 ? 48 89 6C 24 ? 48 89 74 24 ? 57 41 56 41 57 "
                "48 83 EC 70 48 8B F1"
            ),
        },
        callsites={
            "planet_data_cleanup_callsite": (
                "48 8D 8D A0 01 00 00 41 C6 86 33 01 00 00 01 0F 94 C0 "
                "41 88 86 31 01 00 00 E8 ? ? ? ? 4C 8D 9C 24 B8 3D 00 00",
                0, None,
            ),
            "water_selection_callsite": (
                "41 80 BF D0 06 00 00 00 74 0B 49 8B D6 49 8B CD "
                "E8 ? ? ? ? 41 80 7F 78 00",
                0, None,
            ),
            "descriptor_callsite_0": (
                "48 8D 45 ? 48 89 44 24 ? 48 8D 45 ? 48 89 44 24 ? "
                "48 8D 45 ? 48 89 44 24 ? E8 ? ? ? ? 8B 45 ? 85 C0 48 8B 55 ?",
                0, "descriptor_recursive",
            ),
            "descriptor_callsite_1": (
                "48 85 C0 4C 8B CE 48 0F 45 D0 48 8D 44 24 ? 48 89 44 24 ? "
                "48 8B 85 ? ? ? ? 48 89 44 24 ? 48 8B 85 ? ? ? ? "
                "48 89 44 24 ? E8 ? ? ? ? 8B 44 24 ? BF 00 00 00 00",
                0, "descriptor_recursive",
            ),
            "descriptor_callsite_2": (
                "49 8B D7 48 89 45 ? 49 8B 46 10 48 85 C0 48 0F 45 D0 "
                "48 8D 44 24 ? 48 89 44 24 ? 48 8B 85 ? ? ? ? 48 89 44 24 ? "
                "48 8B 85 ? ? ? ? 48 89 44 24 ? E8 ? ? ? ? 8B 44 24 ? "
                "BB 00 00 00 00",
                0, "descriptor_recursive",
            ),
        },
        planet_abi={
            "object_size": 0x36C0,
            "solar_system_data_pointer_offset": 0x1038,
            "planet_count_offset": 0x760,
            "prime_planet_count_offset": 0x764,
            "record_offset": 0x790,
            "record_stride": 0x170,
            "position_offset": 0x20C0,
            "generation_input_offset": 0x2180,
            "generation_input_stride": 0x58,
            "planet_size_in_generation_input_offset": 0x40,
            "has_rings_in_generation_input_offset": 0x4D,
            "pirate_system_in_generation_input_offset": 0x51,
            "prime_in_generation_input_offset": 0x52,
            "solar_system_conflict_offset": 0x2530,
            "generated_array_20_header_offset": 0x100,
            "generated_array_10_header_offset": 0x110,
            "generated_array_header_size": 0x10,
            "generated_array_20_element_size": 0x20,
            "generated_array_10_element_size": 0x10,
            "generated_array_maximum_count": 4096,
            "planet_position_capacity": 8,
            "planet_data_snapshot_size": 0x39F2,
            "player_state_offset": 0xAAD0,
            "player_location_offset": 0x460,
            "player_previous_location_offset": 0x478,
            "saved_spawn_state_offset": 0xCEAD0,
            "big_position_matrix_size": 0x50,
        },
    ),
)

PROFILE_LAYOUT_FEATURES = {
    "survey": tuple(PROFILES[0].planet_abi),
    "full_preview": tuple(PROFILES[0].planet_abi),
}

FEATURE_PROFILE_ANCHORS = {
    "survey": (
        "game_state_update", "solar_constructor", "generate_solar", "system_sun_count",
        "solar_destructor", "planet_data_cleanup_callsite",
        "planet_category_stage_callsite", "water_selection_callsite",
        "descriptor_recursive", "descriptor_callsite_0",
        "descriptor_callsite_1", "descriptor_callsite_2",
        "load_model", "descriptor_context_host",
    ),
    "full_preview": (
        "load_model", "descriptor_context_host", "descriptor_recursive",
        "descriptor_callsite_0", "descriptor_callsite_1", "descriptor_callsite_2",
    ),
    "upload_status": (),
    "restore_reload": (
        "restore_ui_action", "restore_options_prepare", "state_change",
    ),
}

FEATURE_SIGNATURE_ANCHORS = {
    "survey": (
        "kGrassPaletteWriterCallSite", "kGrassAltPaletteWriterCallSite",
        "kWaterSelectionCallSite", "kSystemNameGenerator",
        "kProceduralNameCallSite", "kGalaxyNameGenerator",
    ),
    "full_preview": (
        *(name for name in SIGNATURES if name.startswith("kAppearance")),
        "kSystemNameGenerator", "kProceduralNameCallSite", "kGalaxyNameGenerator",
    ),
    "upload_status": (
        "discovery_status", "discovery_lookup", "discovery_planet",
        "kDiscoveryRequestInitialise",
    ),
    "restore_reload": (),
}

# Every derived field stays on the same entry-anchored survey resolution.
# These lists make field-to-anchor ownership explicit in the calibration UI.
_GENERATED_FACTS = (
    "game_state_update", "solar_constructor", "generate_solar",
    "solar_destructor", "planet_data_cleanup_callsite",
)
_SURFACE_RESOURCE_FACTS = (
    "planet_category_stage_callsite", "descriptor_recursive",
    "descriptor_callsite_0", "descriptor_callsite_1", "descriptor_callsite_2",
)
_GRASS_FACTS = (
    "kGrassPaletteWriterCallSite", "kGrassAltPaletteWriterCallSite",
)
FIELD_ANCHOR_REQUIREMENTS = {
    "category": _GENERATED_FACTS,
    "grass_primary_colour_family": _GENERATED_FACTS + _GRASS_FACTS,
    "grass_alt_primary_colour_family": _GENERATED_FACTS + _GRASS_FACTS,
    "grass_primary_exact_colour_id": _GENERATED_FACTS + _GRASS_FACTS,
    "grass_alt_primary_exact_colour_id": _GENERATED_FACTS + _GRASS_FACTS,
    "leaf_primary_colour_family": _GENERATED_FACTS,
    "leaf_secondary_colour_family": _GENERATED_FACTS,
    "native_day_sky_family": _GENERATED_FACTS,
    "atmosphere_fog_primary_family": _GENERATED_FACTS,
    "underwater_decoration_index": _GENERATED_FACTS,
    "sea_crystals": _GENERATED_FACTS,
    "water_active": _GENERATED_FACTS,
    "water_profile_record": _GENERATED_FACTS + ("water_selection_callsite",),
    "water_weight": _GENERATED_FACTS + ("water_selection_callsite",),
    "foam_hue": _GENERATED_FACTS + ("water_selection_callsite",),
    "water_style_index": _GENERATED_FACTS,
    "weather_index": _GENERATED_FACTS,
    "sentinel_standard_level": _GENERATED_FACTS,
    "sentinel_difficulty_reference_enum": _GENERATED_FACTS,
    "biome_subtype": _GENERATED_FACTS,
    "planet_class": _GENERATED_FACTS,
    "star_type": _GENERATED_FACTS,
    "planet_size": _GENERATED_FACTS,
    "in_pirate_system": _GENERATED_FACTS,
    "conflict_level_raw": _GENERATED_FACTS,
    "moon_count": _GENERATED_FACTS,
    "is_moon": _GENERATED_FACTS,
    "can_own_moons": _GENERATED_FACTS,
    "has_rings": _GENERATED_FACTS,
    "in_empty_system": _GENERATED_FACTS,
    "in_abandoned_system": _GENERATED_FACTS,
    "in_gas_giant_system": _GENERATED_FACTS,
    "native_system_sun_count": _GENERATED_FACTS + ("system_sun_count",),
    "native_space_sky_colour_set_raw": _GENERATED_FACTS,
    "native_space_sky_colour_index": _GENERATED_FACTS,
    "lush_hqtree_numbers": _GENERATED_FACTS + _SURFACE_RESOURCE_FACTS,
    "floral_tree_numbers": _GENERATED_FACTS + _SURFACE_RESOURCE_FACTS,
    "category_tree_numbers": _GENERATED_FACTS + _SURFACE_RESOURCE_FACTS,
    "category_static_resource_ids": _GENERATED_FACTS + _SURFACE_RESOURCE_FACTS,
    "fauna_generated_butterfly": _GENERATED_FACTS,
    "fauna_generated_butterflock": _GENERATED_FACTS,
    "fauna_generated_large_butterfly": _GENERATED_FACTS,
    "fauna_generated_weird_butterfly": _GENERATED_FACTS,
    "fauna_generated_any_butterfly": _GENERATED_FACTS,
}
for _flag in (
    "base", "stormless", "sentinel_low", "sentinel_high", "day_fog_full",
    "day_fog_partial", "no_titan_worm", "has_moon", "true_moon", "normal_fauna",
    "no_evil_swarm", "non_hostile_system", "constant_rainbow", "flying_worm",
    "night_hazard", "filter_76", "filter_minor", "filter_severe", "filter_hell",
    "rings", "foam_emission", "giant_compensation", "terrain_5", "terrain_3",
    "terrain_humid", "terrain_weather_10", "sea",
):
    FIELD_ANCHOR_REQUIREMENTS[f"flags.{_flag}"] = _GENERATED_FACTS
for _flag in ("grass", "tree_1", "tree_2", "treeless", "bubble_climate"):
    FIELD_ANCHOR_REQUIREMENTS[f"flags.{_flag}"] = _GENERATED_FACTS + _GRASS_FACTS
for _flag in ("water_8", "water_5", "water_3"):
    FIELD_ANCHOR_REQUIREMENTS[f"flags.{_flag}"] = _GENERATED_FACTS
for _flag in ("sea_crystals", "light_sand", "black_sand"):
    extra = _GRASS_FACTS if _flag in {"light_sand", "black_sand"} else ()
    FIELD_ANCHOR_REQUIREMENTS[f"flags.{_flag}"] = _GENERATED_FACTS + extra

PROFILE_FUNCTION_ENTRIES = {
    "game_state_update",
    "solar_constructor",
    "generate_solar",
    "system_sun_count",
    "load_model",
    "descriptor_context_host",
    "solar_destructor",
    "restore_ui_action",
    "state_change",
    "descriptor_recursive",
}


def executable_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest().upper()


def _file_version(path: Path) -> str:
    if os.name != "nt":
        return ""
    size = ctypes.windll.version.GetFileVersionInfoSizeW(str(path), None)
    if not size:
        return ""
    data = ctypes.create_string_buffer(size)
    if not ctypes.windll.version.GetFileVersionInfoW(str(path), 0, size, data):
        return ""
    pointer = ctypes.c_void_p()
    length = ctypes.c_uint()
    if ctypes.windll.version.VerQueryValueW(
        data, "\\VarFileInfo\\Translation", ctypes.byref(pointer), ctypes.byref(length)
    ) and length.value >= 4:
        words = ctypes.cast(pointer, ctypes.POINTER(ctypes.c_ushort))
        query = f"\\StringFileInfo\\{words[0]:04x}{words[1]:04x}\\ProductVersion"
        value_pointer = ctypes.c_void_p()
        value_length = ctypes.c_uint()
        if ctypes.windll.version.VerQueryValueW(
            data, query, ctypes.byref(value_pointer), ctypes.byref(value_length)
        ) and value_length.value:
            return ctypes.wstring_at(value_pointer, value_length.value).rstrip("\0")
    return ""


def game_version_identity(path: Path) -> dict[str, str]:
    """Read identity from this installation, never from another Steam library."""
    path = path.resolve()
    version = _file_version(path)
    build = ""
    try:
        steamapps = path.parents[3]
        if steamapps.name.casefold() == "steamapps" and path.parents[2].name.casefold() == "common":
            manifest = (steamapps / "appmanifest_275850.acf").read_text(encoding="utf-8")
            directory = re.search(r'"installdir"\s+"([^"]+)"', manifest)
            match = re.search(r'"buildid"\s+"(\d+)"', manifest)
            if directory and match and directory[1].casefold() == path.parents[1].name.casefold():
                build = match[1]
    except (OSError, IndexError, UnicodeError):
        pass
    label = f"游戏内部版本 {version}" if version else "游戏版本未标注"
    if build:
        label += f" · Steam 构建 {build}"
    return {"product_version": version, "steam_build_id": build, "version_label": label}


def _text_section(path: Path) -> tuple[bytes, int]:
    payload = path.read_bytes()
    if payload[:2] != b"MZ" or len(payload) < 0x100:
        raise ValueError("所选文件不是有效的 Windows 游戏程序")
    pe_offset = struct.unpack_from("<I", payload, 0x3C)[0]
    if payload[pe_offset:pe_offset + 4] != b"PE\0\0":
        raise ValueError("所选文件缺少有效 PE 标头")
    section_count = struct.unpack_from("<H", payload, pe_offset + 6)[0]
    optional_size = struct.unpack_from("<H", payload, pe_offset + 20)[0]
    section_table = pe_offset + 24 + optional_size
    for index in range(section_count):
        offset = section_table + index * 40
        name = payload[offset:offset + 8].rstrip(b"\0")
        virtual_address, raw_size, raw_offset = struct.unpack_from("<III", payload, offset + 12)
        if name == b".text":
            if raw_offset + raw_size > len(payload):
                break
            return payload[raw_offset:raw_offset + raw_size], virtual_address
    raise ValueError("无法读取游戏程序的代码段")


def _runtime_function_ranges(path: Path) -> list[tuple[int, int]] | None:
    """Read x64 .pdata boundaries; None means the file is not a PE32+ image."""
    payload = path.read_bytes()
    try:
        if payload[:2] != b"MZ":
            return None
        pe = struct.unpack_from("<I", payload, 0x3C)[0]
        if payload[pe:pe + 4] != b"PE\0\0":
            return None
        section_count = struct.unpack_from("<H", payload, pe + 6)[0]
        optional_size = struct.unpack_from("<H", payload, pe + 20)[0]
        optional = pe + 24
        if (optional_size < 112 + 4 * 8
                or struct.unpack_from("<H", payload, optional)[0] != 0x20B):
            return None
        image_size = struct.unpack_from("<I", payload, optional + 56)[0]
        if image_size == 0:
            return []
        directory_count = struct.unpack_from("<I", payload, optional + 108)[0]
        if directory_count <= 3:
            return []
        exception_rva, exception_size = struct.unpack_from(
            "<II", payload, optional + 112 + 3 * 8
        )
        if exception_rva == 0 or exception_size == 0:
            return []
        if exception_size % 12:
            return []
        section_table = optional + optional_size
        exception_offset = None
        for index in range(section_count):
            entry = section_table + index * 40
            _virtual_size, virtual_address, raw_size, raw_offset = struct.unpack_from(
                "<IIII", payload, entry + 8
            )
            if virtual_address <= exception_rva and (
                exception_rva + exception_size <= virtual_address + raw_size
            ):
                exception_offset = raw_offset + exception_rva - virtual_address
                break
        if exception_offset is None or exception_offset + exception_size > len(payload):
            return []
        result = []
        for offset in range(exception_offset, exception_offset + exception_size, 12):
            begin, end, unwind = struct.unpack_from("<III", payload, offset)
            if begin < end <= image_size and 0 < unwind < image_size:
                result.append((begin, end))
        return result
    except (IndexError, OverflowError, struct.error):
        return []


def _containing_function(
    ranges: list[tuple[int, int]] | None, rva: int
) -> tuple[int, int] | None:
    if ranges is None:
        return None
    matches = [item for item in ranges if item[0] <= rva < item[1]]
    return matches[0] if len(matches) == 1 else None


def _compile_pattern(value: str) -> tuple[bytes, bytes]:
    tokens = value.split()
    pattern = bytearray()
    mask = bytearray()
    for token in tokens:
        if token in {"?", "??"}:
            pattern.append(0)
            mask.append(0)
        else:
            pattern.append(int(token, 16))
            mask.append(0xFF)
    return bytes(pattern), bytes(mask)


def _matches(data: bytes, signature: str) -> list[int]:
    pattern, mask = _compile_pattern(signature)
    if not pattern or len(pattern) > len(data):
        return []
    if not any(mask):
        return []
    expression = b"".join(
        re.escape(bytes((value,))) if mask[index] else b"."
        for index, value in enumerate(pattern)
    )
    return [match.start() for match in re.finditer(b"(?=" + expression + b")", data, re.DOTALL)]


def _call_target(data: bytes, call_offset: int) -> int | None:
    if call_offset < 0 or call_offset + 5 > len(data) or data[call_offset] != 0xE8:
        return None
    displacement = struct.unpack_from("<i", data, call_offset + 1)[0]
    return call_offset + 5 + displacement


def _relative_call_offsets(signature: str) -> list[int]:
    """Return explicit CALL rel32 opcodes from a signature, not stored RVAs."""
    return signature_call_offsets(signature)


def _name_context_offset(text: bytes, position: int) -> int | None:
    """Validate the native naming context displacement, not a build constant."""
    call_offsets = _relative_call_offsets(SIGNATURES["kProceduralNameCallSite"])
    call_offset = call_offsets[FEATURE_CALL_ORDINALS["kProceduralNameCallSite"]]
    if position < 0 or position + call_offset + 5 > len(text):
        return None
    if text[position + 11:position + 14] != bytes.fromhex("48 81 C1"):
        return None
    offset = struct.unpack_from("<I", text, position + 14)[0]
    target = _call_target(text, position + call_offset)
    if not 0x100 <= offset <= 0x10000 or offset % 8:
        return None
    if target is None or not 0 <= target < len(text):
        return None
    return offset


def _inspect_profile(
    text: bytes,
    text_rva: int,
    profile: CalibrationProfile,
    function_ranges: list[tuple[int, int]] | None = None,
    *,
    reachability: ReachabilityReport | None = None,
) -> dict[str, Any]:
    boundary_available = reachability is not None or function_ranges is not None

    def find_matches(signature: str) -> list[int]:
        if reachability is not None:
            return [rva - text_rva for rva in reachability.matches(signature)]
        return _matches(text, signature)

    def owner_at(rva: int) -> tuple[int, int] | None:
        if reachability is not None:
            return reachability.functions.owner(rva)
        return _containing_function(function_ranges, rva)

    def owner_size(owner: tuple[int, int] | None) -> int | None:
        if owner is None:
            return None
        if reachability is not None and owner[0] in reachability.functions.chunk_map:
            return sum(
                end - begin
                for begin, end in reachability.functions.chunk_map[owner[0]]
            )
        return owner[1] - owner[0]

    anchors: dict[str, dict[str, Any]] = {}
    offsets: dict[str, list[int]] = {}
    for name, signature in profile.signatures.items():
        candidates = find_matches(signature)
        matches = candidates
        entry_verified = None
        if name in PROFILE_FUNCTION_ENTRIES and boundary_available:
            matches = []
            for position in candidates:
                owner = owner_at(text_rva + position)
                if owner is not None and owner[0] == text_rva + position:
                    matches.append(position)
                elif (
                    reachability is not None
                    and text_rva + position in reachability.synthetic_functions
                ):
                    # Some compiler-generated leaf helpers have no unwind
                    # record. They are still valid callable entries when the
                    # entry graph reached the exact target through a CALL.
                    matches.append(position)
            entry_verified = len(matches) == 1 and owner_at(
                text_rva + matches[0]
            ) is not None
        offsets[name] = matches
        anchors[name] = {
            "count": len(matches),
            "shape_candidates": len(candidates),
            "kind": (
                "function_entry" if name in PROFILE_FUNCTION_ENTRIES
                else "call_site" if name.endswith("_callsite")
                else "signature"
            ),
            "entry_boundary_verified": entry_verified,
            "entry_reachable": None if reachability is None else (
                len(matches) == 1
                and reachability.is_reachable(text_rva + matches[0])
            ),
            "rva": f"0x{text_rva + matches[0]:X}" if len(matches) == 1 else "",
        }

    restore_candidates: list[tuple[int, dict[str, int | str]]] = []
    callback = offsets.get("restore_ui_action", [])
    callback_root = None
    if len(callback) == 1 and callback[0] + 11 <= len(text):
        callback_root = callback[0] + 11 + struct.unpack_from("<i", text, callback[0] + 7)[0]

    # Discover the restore layout independently from the planet-generation
    # ABI. Both instruction immediates and the root-slot cross-reference are
    # read from this executable; these signatures intentionally wildcard
    # build-specific member offsets.
    if callback_root is not None:
        for pos in find_matches(RESTORE_PREPARE_LEGACY):
            kind = struct.unpack_from("<I", text, pos + 2)[0]
            pending = struct.unpack_from("<I", text, pos + 8)[0]
            root = pos + 27 + struct.unpack_from("<i", text, pos + 23)[0]
            if (
                kind == pending + 4
                and 0x10000 < pending < 0x1000000
                and pending % 4 == 0
                and root == callback_root
            ):
                restore_candidates.append((pos, {
                    "save_kind": kind,
                    "pending": pending,
                    "layout": "verified_instruction_immediates",
                }))

        for pos in find_matches(RESTORE_PREPARE_CURRENT):
            kind = struct.unpack_from("<I", text, pos + 2)[0]
            pending = struct.unpack_from("<I", text, pos + 15)[0]
            constructor = _call_target(text, pos + 27)
            root = pos + 27 + struct.unpack_from("<i", text, pos + 23)[0]
            if (
                kind != pending + 4
                or not 0x10000 < pending < 0x1000000
                or pending % 4
                or root != callback_root
                or constructor is None
                or constructor < 0
                or constructor + 7 > len(text)
                or text[constructor:constructor + 3] != bytes.fromhex("48 8D 05")
            ):
                continue
            restore_candidates.append((pos, {
                "save_kind": kind,
                "pending": pending,
                "layout": "constructor",
            }))

    anchors["restore_options_prepare"] = {
        "count": len(restore_candidates),
        "entry_reachable": None if reachability is None else (
            len(restore_candidates) == 1
            and reachability.is_reachable(text_rva + restore_candidates[0][0])
        ),
        "rva": f"0x{text_rva + restore_candidates[0][0]:X}"
        if len(restore_candidates) == 1 else "",
    }
    restore_offsets = restore_candidates[0][1] if len(restore_candidates) == 1 else {}

    for name, (signature, call_ordinal, target_name) in profile.callsites.items():
        shape_matches = (
            offsets[name] if name in offsets and profile.signatures[name] == signature
            else find_matches(signature)
        )
        call_offsets = _relative_call_offsets(signature)
        expected = offsets.get(target_name or "", [])
        verified: list[tuple[int, int]] = []
        call_offset = (
            call_offsets[call_ordinal]
            if 0 <= call_ordinal < len(call_offsets) else None
        )
        for shape in shape_matches:
            if call_offset is None:
                continue
            call = shape + call_offset
            target = _call_target(text, call)
            if target is None or not (0 <= target < len(text)):
                continue
            if target_name is not None and (len(expected) != 1 or target != expected[0]):
                continue
            if reachability is not None and not reachability.is_reachable(
                text_rva + target
            ):
                continue
            caller = owner_at(text_rva + shape)
            call_owner = owner_at(text_rva + call)
            if boundary_available and (
                caller is None or call_owner is None or caller[0] != call_owner[0]
            ):
                continue
            verified.append((shape, call, target, caller))
        anchors[name] = {
            "count": len(verified),
            "shape_candidates": len(shape_matches),
            "call_ordinal": call_ordinal,
            "signature_call_offsets": call_offsets,
            "target_verified_count": len(verified),
            "signature_rva": (
                f"0x{text_rva + verified[0][0]:X}" if len(verified) == 1 else ""
            ),
            "rva": f"0x{text_rva + verified[0][1]:X}" if len(verified) == 1 else "",
            "target_rva": f"0x{text_rva + verified[0][2]:X}" if len(verified) == 1 else "",
            "caller_function_rva": (
                f"0x{verified[0][3][0]:X}"
                if len(verified) == 1 and verified[0][3] is not None else ""
            ),
            "caller_function_size": (
                owner_size(verified[0][3])
                if len(verified) == 1 and verified[0][3] is not None else None
            ),
            "caller_boundary_verified": (
                verified[0][3] is not None if len(verified) == 1
                else False if boundary_available else None
            ),
            "entry_reachable": None if reachability is None else (
                len(verified) == 1
                and reachability.is_reachable(text_rva + verified[0][0])
            ),
        }

    required = (
        "game_state_update", "solar_constructor", "generate_solar", "system_sun_count",
        "load_model", "descriptor_context_host", "solar_destructor",
        "planet_data_cleanup_callsite", "planet_category_stage_callsite",
        "water_selection_callsite", "descriptor_recursive",
        "descriptor_callsite_0", "descriptor_callsite_1", "descriptor_callsite_2",
    )
    generation_ok = all(anchors[name]["count"] == 1 for name in required)
    # The native jump calls the ESC menu's manual restore action through a
    # state-change hook. The older local-load scheduler signature does not
    # prove that this path can be installed or invoked.
    restore_ok = all(
        anchors[name]["count"] == 1
        for name in ("restore_ui_action", "restore_options_prepare", "state_change")
    ) and restore_offsets.get("layout") in {
        "verified_instruction_immediates", "constructor",
    }
    return {
        "profile": profile.identifier,
        "package": profile.package,
        "anchors": anchors,
        "planet_abi": dict(profile.planet_abi),
        "restore_offsets": restore_offsets,
        "capabilities": {
            "planet_generation": generation_ok,
            "restore_reload": restore_ok,
        },
    }


def native_pattern_hash(signature: str) -> int:
    """FNV-1a over parsed native pattern words; wildcards stay -1."""
    value = 0xCBF29CE484222325
    for token in signature.split():
        word = -1 if token in {"?", "??"} else int(token, 16)
        unsigned = word & 0xFFFFFFFF
        for shift in (0, 8, 16, 24):
            value ^= (unsigned >> shift) & 0xFF
            value = (value * 0x100000001B3) & 0xFFFFFFFFFFFFFFFF
    return value


def build_native_anchor_resolution(
    report: ReachabilityReport, text: bytes, text_rva: int
) -> str:
    """Serialize only entry-reachable anchor addresses for the native bridge."""
    profile = PROFILES[0]
    patterns: set[str] = set(SIGNATURES.values())
    patterns.update(profile.signatures.values())
    patterns.update(signature for signature, _ordinal, _target in profile.callsites.values())
    patterns.update({RESTORE_PREPARE_CURRENT, RESTORE_PREPARE_LEGACY})
    patterns.update(NATIVE_EXTRA_SIGNATURES)

    lines = ["STELLARRY_ENTRY_ANCHORS_V1"]
    entries: dict[int, tuple[list[int], dict[int, list[int]]]] = {}
    for signature in sorted(patterns):
        try:
            pattern, _mask = _compile_pattern(signature)
        except (ValueError, TypeError):
            continue
        if not pattern:
            continue
        digest = native_pattern_hash(signature)
        matches = report.matches(signature)
        if not matches:
            continue
        calls_by_ordinal: dict[int, list[int]] = {}
        for ordinal, offset in enumerate(_relative_call_offsets(signature)):
            calls = []
            for match in matches:
                position = match + offset
                text_position = position - text_rva
                if (
                    0 <= text_position < len(text)
                    and text[text_position] == 0xE8
                    and report.is_reachable(position)
                ):
                    calls.append(position)
            if calls:
                calls_by_ordinal[ordinal] = calls
        entries[digest] = (matches, calls_by_ordinal)

    for digest, (matches, calls_by_ordinal) in sorted(entries.items()):
        lines.append(
            "SIG {:016X} {} {}".format(
                digest, len(matches), " ".join(f"{rva:X}" for rva in matches)
            )
        )
        for ordinal, calls in sorted(calls_by_ordinal.items()):
            lines.append(
                "CALL {:016X} {} {} {}".format(
                    digest, ordinal, len(calls), " ".join(f"{rva:X}" for rva in calls)
                )
            )
    return "\n".join(lines) + "\n"


def inspect_executable(path: Path) -> dict[str, Any]:
    path = path.resolve()
    if not path.is_file() or path.name.casefold() != "nms.exe":
        raise ValueError("请选择游戏目录中的 NMS.exe")
    text, text_rva = _text_section(path)
    advance(15)
    reachability = trace_entry_paths(path)
    advance(48)
    if reachability.truncated:
        raise RuntimeError(
            "入口可达图超出安全上限，未能完整核验全部游戏函数；未写入任何校准结果"
        )

    def find_matches(signature: str) -> list[int]:
        return [rva - text_rva for rva in reachability.matches(signature)]

    def owner_at(rva: int) -> tuple[int, int] | None:
        return reachability.functions.owner(rva)

    def owner_size(owner: tuple[int, int] | None) -> int | None:
        if owner is None:
            return None
        chunks = reachability.functions.chunk_map.get(owner[0])
        if chunks:
            return sum(end - begin for begin, end in chunks)
        return owner[1] - owner[0]

    attempts: list[dict[str, Any]] = []
    for profile in PROFILES:
        advance(48 + 20 * len(attempts) // len(PROFILES))
        attempts.append(
            _inspect_profile(
                text, text_rva, profile, reachability=reachability,
            )
        )
    viable = [item for item in attempts if item["capabilities"]["planet_generation"]]
    restore_viable = [item for item in attempts if item["capabilities"]["restore_reload"]]
    if len(viable) == 1:
        selected = viable[0]
    elif len(restore_viable) == 1:
        selected = restore_viable[0]
    elif len(attempts) == 1:
        # A single configured profile is enough to report independent anchor
        # results. Do not turn a failed survey/restore group into a total
        # calibration failure; upload and the other independent groups still
        # need their own checks and capability outcomes.
        selected = attempts[0]
    else:
        # With multiple profiles, identify the layout only when one profile
        # has a unique, multi-anchor fingerprint. Otherwise no profile-specific
        # offsets may be interpreted safely.
        identity_anchors = (
            "game_state_update", "solar_constructor", "generate_solar",
            "load_model", "descriptor_context_host",
        )
        scores = [
            sum(item["anchors"][name]["count"] == 1 for name in identity_anchors)
            for item in attempts
        ]
        best = max(scores, default=0)
        selected = (
            attempts[scores.index(best)]
            if best >= 2 and scores.count(best) == 1 else None
        )
    if selected is None:
        summary = "; ".join(
            f"{item['profile']}:" + ",".join(
                f"{name}={entry['count']}" for name, entry in item["anchors"].items()
            )
            for item in attempts
        )
        raise RuntimeError("未找到唯一且完整的兼容 ABI 配置；未写入任何校准结果。" + summary)
    state_entry = selected["anchors"]["state_change"]
    state_pos = int(state_entry["rva"], 16) - text_rva if state_entry["count"] == 1 else -1
    state_hook_ok = (
        state_pos >= 0
        and text[state_pos + 22:state_pos + 25] == bytes.fromhex("4C 8B 1D")
        and text[state_pos + 32:state_pos + 35] == bytes.fromhex("48 8B 35")
    )
    state_entry["hook_relocation_verified"] = state_hook_ok
    selected["capabilities"]["restore_reload"] &= state_hook_ok
    restore_vtable_ok = True
    if selected["restore_offsets"].get("layout") == "constructor":
        prepare = int(selected["anchors"]["restore_options_prepare"]["rva"], 16) - text_rva
        constructor = _call_target(text, prepare + 27)
        restore_vtable_ok = False
        if constructor is not None and 0 <= constructor and constructor + 7 <= len(text):
            table = text_rva + constructor + 7 + struct.unpack_from("<i", text, constructor + 3)[0]
            callback_rva = int(selected["anchors"]["restore_ui_action"]["rva"], 16)
            restore_vtable_ok = pe_pointer_at_rva(path.read_bytes(), table + 16) == callback_rva
        selected["anchors"]["restore_options_prepare"]["vtable_callback_verified"] = restore_vtable_ok
        selected["capabilities"]["restore_reload"] &= restore_vtable_ok
    feature_anchors = {}
    locations = {}
    for name, pattern in SIGNATURES.items():
        raw_hits = find_matches(pattern)
        contracts = [validate_feature_anchor(name, text, pos) for pos in raw_hits]
        # Native resolution rejects ambiguous signatures before dereferencing.
        # Keep identical semantics: invalid candidates cannot hide ambiguity.
        hits = raw_hits if len(raw_hits) == 1 and contracts[0]["valid"] else []
        entry = owner_at(text_rva + hits[0]) if len(hits) == 1 else None
        entry_verified = (
            entry is not None and entry[0] == text_rva + hits[0]
        )
        if (
            len(hits) == 1
            and SIGNATURE_KINDS.get(name) == "function_entry"
            and not entry_verified
        ):
            hits = []
        call_rva = ""
        target_rva = ""
        caller_rva = ""
        caller_size = None
        caller_verified = None
        if len(hits) == 1 and SIGNATURE_KINDS.get(name) == "call_site":
            offsets = signature_call_offsets(pattern)
            ordinal = FEATURE_CALL_ORDINALS.get(name, -1)
            call_offset = offsets[ordinal] if 0 <= ordinal < len(offsets) else None
            if call_offset is not None:
                call_position = hits[0] + call_offset
                target = _call_target(text, call_position)
                caller = owner_at(text_rva + hits[0])
                call_owner = owner_at(text_rva + call_position)
                caller_verified = (
                    caller is not None and call_owner is not None
                    and caller[0] == call_owner[0]
                )
                if not caller_verified:
                    hits = []
                elif target is None or not reachability.is_reachable(text_rva + target):
                    hits = []
                else:
                    call_rva = f"0x{text_rva + call_position:X}"
                    target_rva = f"0x{text_rva + target:X}"
                    if caller is not None:
                        caller_rva = f"0x{caller[0]:X}"
                        caller_size = owner_size(caller)
        locations[name] = hits
        feature_anchors[name] = {
            "count": len(hits), "shape_candidates": len(raw_hits),
            "contracts": contracts,
            "kind": SIGNATURE_KINDS.get(name, "signature"),
            "rva": f"0x{text_rva + hits[0]:X}" if len(hits) == 1 else "",
            "entry_reachable": bool(hits) and all(
                reachability.is_reachable(text_rva + position) for position in hits
            ),
            "entry_boundary_verified": (
                entry_verified if SIGNATURE_KINDS.get(name) == "function_entry"
                else None
            ),
            "call_ordinal": FEATURE_CALL_ORDINALS.get(name),
            "hook_rva": call_rva if len(hits) == 1 else "",
            "target_rva": target_rva if len(hits) == 1 else "",
            "caller_function_rva": caller_rva if len(hits) == 1 else "",
            "caller_function_size": caller_size if len(hits) == 1 else None,
            "caller_boundary_verified": (
                caller_verified if len(hits) == 1 else False
                if SIGNATURE_KINDS.get(name) == "call_site" else None
            ),
        }
        if name == "kProceduralNameCallSite" and len(hits) == 1:
            feature_anchors[name]["context_offset"] = _name_context_offset(text, hits[0])
    groups = {
        "survey": ["kGrassPaletteWriterCallSite", "kGrassAltPaletteWriterCallSite", "kWaterSelectionCallSite",
                   "kSystemNameGenerator", "kProceduralNameCallSite", "kGalaxyNameGenerator"],
        "full_preview": [name for name in SIGNATURES if name.startswith("kAppearance")] + ["kSystemNameGenerator", "kProceduralNameCallSite", "kGalaxyNameGenerator"],
        "upload_status": ["discovery_status", "discovery_lookup", "discovery_planet", "kDiscoveryRequestInitialise"],
        "restore_reload": [],
    }
    features = {}
    for name in groups:
        signature_anchors = groups[name]
        missing = [key for key in signature_anchors if feature_anchors[key]["count"] != 1]
        profile_checks = []
        for key in FEATURE_PROFILE_ANCHORS[name]:
            entry = selected["anchors"].get(key, {"count": 0, "rva": ""})
            passed = entry["count"] == 1
            profile_checks.append({
                "name": key,
                "kind": "executable_anchor",
                "status": "unique_match" if passed else "missing_or_ambiguous",
                "count": entry["count"],
                "rva": entry.get("rva", ""),
                "signature_rva": entry.get("signature_rva", ""),
                "target_rva": entry.get("target_rva", ""),
                "caller_function_rva": entry.get("caller_function_rva", ""),
                "caller_boundary_verified": entry.get(
                    "caller_boundary_verified"
                ),
            })
        signature_checks = []
        for key in signature_anchors:
            entry = feature_anchors[key]
            passed = entry["count"] == 1
            signature_checks.append({
                "name": key,
                "kind": "executable_signature_and_contract",
                "status": "unique_match" if passed else "missing_or_ambiguous",
                "count": entry["count"],
                "rva": entry.get("rva", ""),
                "anchor_kind": entry.get("kind", "signature"),
                "entry_boundary_verified": entry.get(
                    "entry_boundary_verified"
                ),
                "hook_rva": entry.get("hook_rva", ""),
                "target_rva": entry.get("target_rva", ""),
                "caller_function_rva": entry.get("caller_function_rva", ""),
                "caller_boundary_verified": entry.get(
                    "caller_boundary_verified"
                ),
                "contracts": entry.get("contracts", []),
            })
        layout_fields = [
            {
                "name": key,
                "value": selected["planet_abi"][key],
                "basis": "profile_constant_not_executable_derived",
                "status": "runtime_contract_pending",
            }
            for key in PROFILE_LAYOUT_FEATURES.get(name, ())
        ]
        if name == "restore_reload":
            ok = selected["capabilities"]["restore_reload"]
            callback_count = selected["anchors"]["restore_ui_action"]["count"]
            if callback_count != 1:
                missing.append("restore_ui_action")
            if not state_hook_ok:
                missing.append("state_change_hook_relocation")
            if not restore_vtable_ok:
                missing.append("restore_constructor_vtable")
        else:
            ok = not missing and selected["capabilities"]["planet_generation"]
        features[name] = {
            "available": ok,
            "state": "static_verified" if ok else "unavailable",
            "reason": "" if ok else "所需函数或偏移未通过唯一匹配检查",
            "failed_checks": missing,
            "offset_checks": profile_checks + signature_checks,
            "layout_fields": layout_fields,
        }
        if name == "survey":
            field_checks = []
            for field, requirements in FIELD_ANCHOR_REQUIREMENTS.items():
                checks = []
                for key in requirements:
                    signature_entry = feature_anchors.get(key)
                    if signature_entry is not None:
                        count = signature_entry["count"]
                        kind = "executable_signature"
                    else:
                        profile_entry = selected["anchors"].get(key, {"count": 0})
                        count = profile_entry["count"]
                        kind = "executable_anchor"
                    checks.append({"name": key, "kind": kind, "count": count, "available": count == 1})
                passed = all(item["available"] for item in checks)
                field_checks.append({"field": field, "available": passed, "anchors": checks})
                if not passed:
                    missing.append(f"field:{field}")
            features[name]["field_checks"] = field_checks
            ok = ok and all(item["available"] for item in field_checks)
            features[name]["available"] = ok
            features[name]["failed_checks"] = missing
        if name == "restore_reload" and callback_count != 1:
            features[name]["reason"] = (
                f"手动重载恢复点入口匹配到 {callback_count} 处，无法唯一确认"
            )
    if not features["survey"]["available"]:
        for name in ("full_preview",):
            features[name].update(available=False, state="unavailable", reason="目标星球基础信息所需函数未通过检查")
    # Match the native discovery resolver's call target and instruction layout.
    if features["upload_status"]["available"]:
        pos = locations["discovery_status"][0]
        ok = (text[pos+0x17:pos+0x1a] == bytes.fromhex("48 8B 0D") and
              text[pos+0x20:pos+0x23] == bytes.fromhex("48 81 C1") and
              _call_target(text, pos+0x2f) == locations["discovery_lookup"][0])
        if not ok:
            features["upload_status"].update(available=False, state="unavailable", reason="上传状态查询调用关系或数据偏移不匹配")
    upload_relation_ok = bool(
        features["upload_status"]["available"]
        and feature_anchors["discovery_status"]["count"] == 1
        and feature_anchors["discovery_lookup"]["count"] == 1
    )
    features["upload_status"]["offset_checks"].append({
        "name": "discovery_query_call_relationship",
        "kind": "instruction_relationship",
        "status": "verified" if upload_relation_ok else "unavailable",
        "detail": (
            "状态入口到查询入口的直接调用与请求字段位移已核对"
            if upload_relation_ok else "上传查询入口关系或请求字段位移未通过核对"
        ),
    })
    restore_layout_ok = (
        selected["restore_offsets"].get("layout") in {
            "verified_instruction_immediates", "constructor",
        }
        and type(selected["restore_offsets"].get("save_kind")) is int
        and type(selected["restore_offsets"].get("pending")) is int
    )
    for field in ("pending", "save_kind"):
        value = selected["restore_offsets"].get(field)
        features["restore_reload"]["offset_checks"].append({
            "name": f"restore_{field}_member",
            "kind": "executable_instruction_immediate",
            "status": "verified" if restore_layout_ok else "unavailable",
            "value": value,
        })
    selected["features"] = features
    selected["feature_anchors"] = feature_anchors
    selected["capabilities"].update({name: item["available"] for name, item in features.items()})
    entry_path = {
        "protected": reachability.protected,
        "protected_entry_rva": f"0x{reachability.entry_rva:X}",
        "effective_entry_rva": f"0x{reachability.effective_entry_rva:X}",
        "reachable_functions": len(reachability.reachable_functions),
        "synthetic_functions": len(reachability.synthetic_functions),
        "code_ranges": len(reachability.code_ranges),
        "scanned_code_bytes": reachability.stats["code_bytes"],
        "instruction_count": reachability.stats["instructions"],
        "data_tables_scanned": reachability.stats["data_scans"],
        "truncated": reachability.truncated,
        "elapsed_seconds": round(reachability.elapsed_seconds, 3),
    }
    return {
        "schema_version": SCHEMA_VERSION,
        "sha256": executable_digest(path),
        **game_version_identity(path),
        "file_size": path.stat().st_size,
        "path": str(path),
        "entry_path": entry_path,
        "native_anchor_resolution": build_native_anchor_resolution(
            reachability, text, text_rva
        ),
        **selected,
    }


def calibration_contract_digest() -> str:
    """Bind approvals to resolver rules, independently of the game's identity."""
    contracts = {
        "revision": CALIBRATION_CONTRACT_REVISION,
        "schema": SCHEMA_VERSION,
        "profiles": [asdict(profile) for profile in PROFILES],
        "features": SIGNATURES,
        "restore_prepare": RESTORE_PREPARE_CURRENT,
        "native_extra_signatures": NATIVE_EXTRA_SIGNATURES,
        "field_anchor_requirements": FIELD_ANCHOR_REQUIREMENTS,
        "entry_resolution_format": 1,
    }
    encoded = json.dumps(contracts, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class CompatibilityStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> dict[str, Any]:
        try:
            value = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"schema_version": SCHEMA_VERSION, "builds": {}}
        if (not isinstance(value, dict)
                or value.get("schema_version") != SCHEMA_VERSION
                or value.get("contract_digest") != calibration_contract_digest()
                or not isinstance(value.get("builds"), dict)):
            return {"schema_version": SCHEMA_VERSION, "builds": {}}
        return value

    def package_for(self, digest: str) -> str | None:
        item = self.entry_for(digest)
        if not isinstance(item, dict) or not item.get("runtime_verified"):
            return None
        package = str(item.get("package") or "")
        if package not in {profile.package for profile in PROFILES}:
            return None
        return package

    def entry_for(self, digest: str) -> dict[str, Any] | None:
        item = self.load()["builds"].get(digest)
        return item if isinstance(item, dict) else None

    def save_verified(self, inspection: dict[str, Any], runtime_evidence: dict[str, Any]) -> None:
        value = self.load()
        value["contract_digest"] = calibration_contract_digest()
        value["builds"][inspection["sha256"]] = {
            **inspection,
            "runtime_verified": True,
            "runtime_evidence": runtime_evidence,
            "calibrated_at": int(time.time()),
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(self.path)

    def invalidate(self, digest: str) -> None:
        value = self.load()
        if digest not in value["builds"]:
            return
        value["builds"].pop(digest)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(self.path)
