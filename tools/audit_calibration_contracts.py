"""Read-only inventory of native layout assumptions and calibration coverage."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re

from Stellarry_GNAT.integrations.function_signatures import SIGNATURES
from Stellarry_GNAT.integrations.version_calibration import (
    FEATURE_PROFILE_ANCHORS,
    FEATURE_SIGNATURE_ANCHORS,
    PROFILE_LAYOUT_FEATURES,
    PROFILES,
    inspect_executable,
)

ROOT = Path(__file__).resolve().parents[1]

HOOK_COPY_WINDOWS = {
    "kGameStateUpdate": ("game_state_update", 20),
    "kApplicationUpdate": ("kApplicationUpdate", 18),
    "kStateChange": ("state_change", 44),
    "kLoadModel": ("load_model", 15),
    "kDescriptorContextHost": ("descriptor_context_host", 19),
    "kDescriptorRecursive": ("descriptor_recursive", 15),
}

PROFILE_LAYOUT_MEMBERS = {
    "kSolarSystemObjectSize": "object_size",
    "kSolarSystemDataPointerOffset": "solar_system_data_pointer_offset",
    "kPlanetCountOffset": "planet_count_offset",
    "kPrimePlanetCountOffset": "prime_planet_count_offset",
    "kGeneratedPlanetRecordOffset": "record_offset",
    "kGeneratedPlanetRecordStride": "record_stride",
    "kPlanetPositionsOffset": "position_offset",
    "kPlanetGenerationInputsOffset": "generation_input_offset",
    "kPlanetGenerationInputStride": "generation_input_stride",
    "kPlanetSizeInGenerationInputOffset": "planet_size_in_generation_input_offset",
    "kHasRingsInGenerationInputOffset": "has_rings_in_generation_input_offset",
    "kPirateSystemInGenerationInputOffset": "pirate_system_in_generation_input_offset",
    "kPrimeInGenerationInputOffset": "prime_in_generation_input_offset",
    "kSolarSystemConflictOffset": "solar_system_conflict_offset",
    "kGeneratedArray20HeaderOffset": "generated_array_20_header_offset",
    "kGeneratedArray10HeaderOffset": "generated_array_10_header_offset",
    "kGeneratedArrayHeaderSize": "generated_array_header_size",
    "kGeneratedArray20ElementSize": "generated_array_20_element_size",
    "kGeneratedArray10ElementSize": "generated_array_10_element_size",
    "kGeneratedArrayMaximumCount": "generated_array_maximum_count",
    "kPlanetPositionCapacity": "planet_position_capacity",
    "kPlanetDataSnapshotSize": "planet_data_snapshot_size",
    "kPlayerStateOffset": "player_state_offset",
    "kLocationOffset": "player_location_offset",
    "kPreviousLocationOffset": "player_previous_location_offset",
    "kSavedSpawnStateOffset": "saved_spawn_state_offset",
    "kBigPosMat34Size": "big_position_matrix_size",
}


def current_layout_literal(expression):
    """Only parse known literal forms; never evaluate arbitrary source code."""
    expression = expression.strip()
    conditional = re.fullmatch(
        r"STELLARRY_GNAT_NMS_CURRENT\s*\?\s*(0x[0-9a-fA-F]+|\d+)\s*:\s*"
        r"(?:0x[0-9a-fA-F]+|\d+)", expression)
    if conditional:
        expression = conditional[1]
    return int(expression, 0) if re.fullmatch(r"0x[0-9a-fA-F]+|\d+", expression) else None


def inventory():
    source = (ROOT / "native_runtime/source/game_runtime/bridge.cpp").read_text("utf-8")
    constants = []
    for match in re.finditer(
        r"(?:constexpr|const)\s+[\w:]+\s+(k\w*(?:Offset|Size|Stride|Bytes|Capacity|MaximumCount))\s*=\s*([^;]+);",
        source,
    ):
        name = match[1]
        if name in PROFILE_LAYOUT_MEMBERS:
            validation_class = "runtime_output_contract_not_executable_derived"
        elif name.endswith("CopiedBytes"):
            validation_class = "hook_prefix_signature_and_instruction_boundary"
        elif name.endswith("CallOffset") or name == "kDescriptorCallOffsets":
            validation_class = "signature_anchored_callsite_delta"
        elif name in {"kReloadSaveKindOffset", "kReloadPendingOffset"}:
            validation_class = "legacy_macro_guarded_fallback"
        elif "FileSize" in name:
            validation_class = "legacy_build_identity_guard"
        else:
            validation_class = "capacity_snapshot_or_bounds"
        constants.append({"name": name, "expression": match[2].strip(),
                          "line": source.count("\n", 0, match.start()) + 1,
                          "classification": (
                              "active_profile_bound_abi"
                              if match[1] in PROFILE_LAYOUT_MEMBERS
                              else "requires_layout_or_hook_validation"),
                          "validation_class": validation_class,
                          "references": [
                              number for number, line in enumerate(source.splitlines(), 1)
                              if re.search(r"\b" + re.escape(match[1]) + r"\b", line)
                          ]})
    layout_bindings = {}
    for item in constants:
        key = PROFILE_LAYOUT_MEMBERS.get(item["name"])
        if key is None:
            continue
        native_value = current_layout_literal(item["expression"])
        layout_bindings[item["name"]] = {
            "profile_member": key,
            "native_current_value": native_value,
            "profile_value": PROFILES[0].planet_abi[key],
            "in_sync": native_value == PROFILES[0].planet_abi[key],
            "dynamic": False,
            "validation_basis": "source_profile_parity_only_not_binary_derived",
        }
    native = {}
    for match in re.finditer(r'constexpr char (k\w+)\[\]\s*=\s*((?:"[^"]*"\s*)+);', source):
        native.setdefault(match[1], []).append(" ".join(
            " ".join(re.findall(r'"([^"]*)"', match[2])).split()))
    parity = {name: pattern in native.get(name, [])
              for name, pattern in SIGNATURES.items() if name.startswith("k")}
    hook_windows = {}
    profile = PROFILES[0]
    for name, (profile_name, copied_bytes) in HOOK_COPY_WINDOWS.items():
        pattern = SIGNATURES.get(name) or profile.signatures.get(profile_name)
        pattern_bytes = len(pattern.split()) if pattern else 0
        hook_windows[name] = {
            "copied_bytes": copied_bytes,
            "signature_bytes": pattern_bytes,
            "covers_copied_prefix": pattern_bytes >= copied_bytes,
            "native_signature_matches": pattern in native.get(name, []),
        }
    base_names = {
        "game_state_update": "kGameStateUpdate",
        "solar_constructor": "kSolarSystemObjectConstructor",
        "generate_solar": "kGenerateSolarSystemFromAddress",
        "solar_destructor": "kSolarSystemObjectDestructor",
        "system_sun_count": "kSystemSunCount",
        "load_model": "kLoadModel",
        "descriptor_context_host": "kDescriptorContextHost",
        "state_change": "kStateChange",
    }
    for profile in PROFILES:
        for key, native_name in base_names.items():
            parity[f"{profile.identifier}:{key}"] = profile.signatures[key] in native.get(native_name, [])
    raw_accesses = []
    direct_offset = re.compile(
        r"(?:copy_semantic_value|memcpy|reinterpret_cast|readable_range)"
        r".*\b(?:data|owner|role|context_bytes|descriptor|item|saved_spawn|"
        r"spawn_state|solar_system_data|planet_data|table|base)\s*\+\s*"
        r"(0x[0-9A-Fa-f]+)"
    )
    for number, line in enumerate(source.splitlines(), 1):
        match = direct_offset.search(line)
        if match:
            raw_accesses.append({
                "line": number,
                "offset": int(match[1], 16),
                "classification": "inline_layout_requires_binary_or_runtime_evidence",
                "code": line.strip(),
            })
    feature_offset_coverage = {
        "survey": {
            "profile_anchors": list(FEATURE_PROFILE_ANCHORS["survey"]),
            "signature_anchors": list(FEATURE_SIGNATURE_ANCHORS["survey"]),
            "layout_fields": list(PROFILE_LAYOUT_FEATURES["survey"]),
            "layout_evidence": "runtime_output_contract_not_independent_member_offset_extraction",
        },
        "full_preview": {
            "profile_anchors": list(FEATURE_PROFILE_ANCHORS["full_preview"]),
            "signature_anchors": list(FEATURE_SIGNATURE_ANCHORS["full_preview"]),
            "layout_fields": list(PROFILE_LAYOUT_FEATURES["full_preview"]),
            "layout_evidence": "runtime_output_contract_not_independent_member_offset_extraction",
        },
        "upload_status": {
            "profile_anchors": [],
            "signature_anchors": list(FEATURE_SIGNATURE_ANCHORS["upload_status"]),
            "layout_fields": [],
            "layout_evidence": "native_request_relationship_and_live_query",
        },
        "restore_reload": {
            "profile_anchors": list(FEATURE_PROFILE_ANCHORS["restore_reload"]),
            "signature_anchors": [],
            "layout_fields": ["save_kind", "pending"],
            "layout_evidence": "executable_immediate_extraction_plus_runtime_cross_check",
        },
        "coordinate_jump": {
            "profile_anchors": [],
            "signature_anchors": [],
            "layout_fields": [],
            "layout_evidence": "composed_from_survey_and_restore_reload",
        },
    }
    return {
        "shared_signature_parity": parity,
        "hook_copy_window_contracts": hook_windows,
        "profile_layout_bindings": layout_bindings,
        "fixed_layout_constants": constants,
        "inline_layout_accesses": raw_accesses,
        "feature_offset_coverage": feature_offset_coverage,
        "limitation": (
            "Inventory is not an ABI proof. Constants include legacy and diagnostic paths. "
            "Profile-layout parity proves the Python and native declarations agree, not that "
            "the current executable uses those layouts. Runtime-derived and executable-backed "
            "layout validation is still required before automatic layout migration."
        ),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--game", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = inventory()
    if args.game:
        report["current_build"] = inspect_executable(args.game)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), "utf-8")
    if not all(report["shared_signature_parity"].values()):
        raise SystemExit("Static/native signatures differ; inspect report.")
    if not all(item["in_sync"] for item in report["profile_layout_bindings"].values()):
        raise SystemExit("Static/native object layout declarations differ; inspect report.")
    print(f"Audit saved: {args.output}")


if __name__ == "__main__":
    main()
