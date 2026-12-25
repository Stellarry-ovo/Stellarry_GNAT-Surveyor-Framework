import struct
import json
import ast
from pathlib import Path

import pytest

from Stellarry_GNAT.integrations.calibration_contracts import (
    FEATURE_CALL_ORDINALS, direct_call, signature_call_offsets,
    validate_feature_anchor, validate_record_layout, pe_pointer_at_rva,
)
from Stellarry_GNAT.integrations.function_signatures import SIGNATURES, SIGNATURE_KINDS
from Stellarry_GNAT.integrations.version_calibration import (
    PROFILES, _compile_pattern, _matches, _runtime_function_ranges,
)


def materialize(name):
    pattern, mask = _compile_pattern(SIGNATURES[name])
    return bytearray(v if mask[i] else 0 for i, v in enumerate(pattern)) + bytearray(256)


@pytest.mark.parametrize("offset", [0x44330, 0x44370, 0x48000])
def test_catalogue_member_moves_without_changing_call_contract(offset):
    data = materialize("kAppearanceCatalogueTable")
    struct.pack_into("<I", data, 8, offset)
    assert _matches(bytes(data), SIGNATURES["kAppearanceCatalogueTable"]) == [0]
    result = validate_feature_anchor("kAppearanceCatalogueTable", bytes(data), 0)
    assert result["valid"] and result["table_offset"] == offset


@pytest.mark.parametrize("offset", [0, 0x44331, 0x1000008, 0xFFFFFFFF])
def test_invalid_catalogue_offsets_fail_closed(offset):
    data = materialize("kAppearanceCatalogueTable")
    struct.pack_into("<I", data, 8, offset)
    assert not validate_feature_anchor("kAppearanceCatalogueTable", bytes(data), 0)["valid"]


@pytest.mark.parametrize("name,ordinal", FEATURE_CALL_ORDINALS.items())
def test_calls_may_relocate_but_must_remain_in_text(name, ordinal):
    data = materialize(name)
    if name == "kProceduralNameCallSite":
        struct.pack_into("<I", data, 14, 0xD10)
    call_offset = signature_call_offsets(SIGNATURES[name])[ordinal]
    for target in (0, 100, len(data) - 1):
        struct.pack_into("<i", data, call_offset + 1, target - call_offset - 5)
        result = validate_feature_anchor(name, bytes(data), 0)
        assert result["valid"]
        assert result["call_ordinal"] == ordinal
        assert result["call_offset"] == call_offset
    for target in (-1, len(data), 0x100000):
        struct.pack_into("<i", data, call_offset + 1, target - call_offset - 5)
        assert not validate_feature_anchor(name, bytes(data), 0)["valid"]


def test_truncated_call_is_not_accepted():
    assert direct_call(b"\xe8\x00\x00", 0) is None
    assert direct_call(b"\xe8\x00\x00\x00\x00", -1) is None


def test_every_signature_has_a_resolution_kind():
    assert set(SIGNATURE_KINDS) == set(SIGNATURES)
    assert all(kind in {
        "function_entry", "call_site", "instruction_anchor", "callable_signature",
    } for kind in SIGNATURE_KINDS.values())


def test_live_resolver_is_not_blocked_by_a_version_specific_exe_size():
    source = (
        Path(__file__).parents[1]
        / "native_runtime" / "source" / "game_runtime" / "bridge.cpp"
    ).read_text(encoding="utf-8")
    assert "kExpectedExecutableFileSize" not in source
    assert "kLocalExecutableFileSize" not in source
    assert "live signature and ABI validation" in source


def test_entry_resolution_table_is_included_in_distribution_packages():
    root = Path(__file__).parents[1]
    protection_source = (
        root / "tools" / "advanced_protection.py"
    ).read_text(encoding="utf-8")
    runtime_files = set()
    for node in ast.parse(protection_source).body:
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id == "RUNTIME_FILES"
        ):
            runtime_files = set(ast.literal_eval(node.value))
            break
    source_packager = (
        root / "tools" / "package_source_release.ps1"
    ).read_text(encoding="utf-8-sig")
    protected_builder = (
        root / "tools" / "build_tauri_protected.ps1"
    ).read_text(encoding="utf-8-sig")
    assert "entry_resolution.txt" in runtime_files
    assert '"entry_resolution.txt"' in source_packager
    assert (
        "Stellarry_GNAT星球勘测器v8.4.2-Framework.zip"
        in protected_builder
    )
    assert "capstone/lib/capstone.dll" in protected_builder
    assert (
        "Stellarry_GNAT星球勘测器v8.4.2-Framework_Source.zip"
        in source_packager
    )


def test_unwind_function_boundaries_are_read_from_current_pe(tmp_path):
    payload = bytearray(0x800)
    pe = 0x80
    payload[:2] = b"MZ"
    struct.pack_into("<I", payload, 0x3C, pe)
    payload[pe:pe + 4] = b"PE\0\0"
    struct.pack_into("<H", payload, pe + 4, 0x8664)
    struct.pack_into("<H", payload, pe + 6, 2)
    struct.pack_into("<H", payload, pe + 20, 0xF0)
    optional = pe + 24
    struct.pack_into("<H", payload, optional, 0x20B)
    struct.pack_into("<I", payload, optional + 56, 0x3000)
    struct.pack_into("<I", payload, optional + 108, 16)
    struct.pack_into("<II", payload, optional + 112 + 3 * 8, 0x2000, 12)
    sections = optional + 0xF0
    payload[sections:sections + 8] = b".text\0\0\0"
    struct.pack_into("<IIII", payload, sections + 8, 0x1000, 0x1000, 0x200, 0x400)
    data_section = sections + 40
    payload[data_section:data_section + 8] = b".pdata\0\0"
    struct.pack_into("<IIII", payload, data_section + 8, 0x100, 0x2000, 0x200, 0x600)
    struct.pack_into("<III", payload, 0x600, 0x1000, 0x1010, 0x2020)
    executable = tmp_path / "NMS.exe"
    executable.write_bytes(payload)
    assert _runtime_function_ranges(executable) == [(0x1000, 0x1010)]


def record():
    return dict(x=1.0, y=2.0, z=3.0, record_hex="00" * 0x170,
                array_20_count=1, array_20_hex="ab" * 0x20,
                array_10_count=0, array_10_hex="")


def test_valid_record_layout():
    validate_record_layout(record())


@pytest.mark.parametrize("change", [
    {"x": float("nan")}, {"y": float("inf")}, {"z": True},
    {"record_hex": "00"}, {"record_hex": "gg" * 0x170},
    {"array_20_count": 2}, {"array_10_count": -1},
    {"array_20_hex": "zz" * 0x20}, {"array_20_count": True},
])
def test_repeatable_invalid_data_does_not_pass_calibration(change):
    with pytest.raises(RuntimeError, match="ABI"):
        validate_record_layout(record() | change)


def test_static_and_native_feature_signatures_stay_identical():
    from tools.audit_calibration_contracts import inventory
    assert all(inventory()["shared_signature_parity"].values())


def test_detour_signatures_cover_the_complete_copied_instruction_prefix():
    from tools.audit_calibration_contracts import HOOK_COPY_WINDOWS, inventory
    report = inventory()
    assert all(
        item["covers_copied_prefix"] and item["native_signature_matches"]
        for item in report["hook_copy_window_contracts"].values()
    )
    profile = PROFILES[0]
    for name, (profile_name, copied_bytes) in HOOK_COPY_WINDOWS.items():
        pattern_text = SIGNATURES.get(name) or profile.signatures[profile_name]
        pattern, _ = _compile_pattern(pattern_text)
        assert len(pattern) >= copied_bytes


def test_vtable_pointer_requires_file_backed_pe_section():
    data = bytearray(0x400)
    data[:2] = b"MZ"
    struct.pack_into("<I", data, 0x3C, 0x80)
    data[0x80:0x84] = b"PE\0\0"
    struct.pack_into("<H", data, 0x86, 1)
    struct.pack_into("<H", data, 0x94, 0xF0)
    struct.pack_into("<H", data, 0x98, 0x20B)
    struct.pack_into("<Q", data, 0xB0, 0x140000000)
    struct.pack_into("<III", data, 0x188 + 12, 0x2000, 0x100, 0x300)
    struct.pack_into("<Q", data, 0x310, 0x140012340)
    assert pe_pointer_at_rva(bytes(data), 0x2010) == 0x12340
    assert pe_pointer_at_rva(bytes(data), 0x20FC) is None
    assert pe_pointer_at_rva(bytes(data[:0x314]), 0x2010) is None
    assert pe_pointer_at_rva(b"", 0) is None


@pytest.mark.parametrize("frame,allocation", [(-0x788, 0x860), (-0x7C8, 0x8A0)])
def test_game_update_stack_frame_changes_preserve_hook_prefix(frame, allocation):
    pattern = PROFILES[0].signatures["game_state_update"]
    data, mask = _compile_pattern(pattern)
    data = bytearray(data)
    # The 20-byte copied hook prefix is fixed. Only instructions beyond it
    # change their stack-local operands; neither is relocated by the hook.
    lea = data.index(bytes.fromhex("48 8D A8"))
    sub = data.index(bytes.fromhex("48 81 EC"))
    assert lea >= 20 and sub >= 20
    struct.pack_into("<i", data, lea + 3, frame)
    struct.pack_into("<I", data, sub + 3, allocation)
    assert _matches(bytes(data), pattern) == [0]
    data[0] = 0x90
    assert _matches(bytes(data), pattern) == []


def test_game_update_signature_uses_trailing_opcode_to_disambiguate_common_prologue():
    pattern = PROFILES[0].signatures["game_state_update"]
    data, mask = _compile_pattern(pattern)
    candidate = bytes(v if mask[i] else 0 for i, v in enumerate(data))
    # Many unrelated methods can share the same saved-register prologue.
    # The trailing scalar-load opcode is the additional distinguishing anchor.
    duplicate = bytearray(candidate)
    duplicate[-4:] = bytes.fromhex("F3 0F 11 91")
    text = duplicate + candidate + bytearray(256)
    assert _matches(text, pattern) == [len(duplicate)]


@pytest.mark.parametrize("payload", [[], None, True, 42, "old-cache"])
def test_invalid_cache_root_is_treated_as_uncalibrated(tmp_path, payload):
    from Stellarry_GNAT.integrations.version_calibration import CompatibilityStore
    path = tmp_path / "compatibility.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    assert CompatibilityStore(path).package_for("A" * 64) is None


def test_cache_requires_current_contracts_and_preserves_old_file(tmp_path, monkeypatch):
    from Stellarry_GNAT.integrations import version_calibration as calibration
    path = tmp_path / "compatibility.json"
    store = calibration.CompatibilityStore(path)
    digest = "A" * 64
    store.save_verified({"sha256": digest, "package": PROFILES[0].package}, {})
    assert store.package_for(digest) == PROFILES[0].package
    original = path.read_bytes()
    monkeypatch.setitem(calibration.SIGNATURES, "contract_test", "90 90")
    assert store.package_for(digest) is None
    assert store.entry_for(digest) is None
    assert path.read_bytes() == original
    store.save_verified({"sha256": digest, "package": PROFILES[0].package}, {})
    assert store.package_for(digest) == PROFILES[0].package


def test_pre_fingerprint_approval_requires_recalibration(tmp_path):
    from Stellarry_GNAT.integrations.version_calibration import CompatibilityStore, SCHEMA_VERSION
    path = tmp_path / "compatibility.json"
    path.write_text(json.dumps({
        "schema_version": SCHEMA_VERSION,
        "builds": {"old": {"runtime_verified": True, "package": PROFILES[0].package}},
    }), encoding="utf-8")
    assert CompatibilityStore(path).package_for("old") is None


@pytest.mark.parametrize("offset", [29, 30, 31, 39, 40, 41, 42])
def test_state_hook_rejects_changes_outside_previously_checked_rip_opcodes(offset):
    pattern = PROFILES[0].signatures["state_change"]
    data, _ = _compile_pattern(pattern)
    data = bytearray(data)
    assert _matches(data, pattern) == [0]
    data[offset] ^= 0xFF
    assert _matches(data, pattern) == []


def test_active_profile_layout_matches_native_declarations():
    from tools.audit_calibration_contracts import inventory, PROFILE_LAYOUT_MEMBERS
    report = inventory()
    bindings = report["profile_layout_bindings"]
    assert set(bindings) == set(PROFILE_LAYOUT_MEMBERS)
    assert all(item["in_sync"] and not item["dynamic"] for item in bindings.values())
    classified = [item for item in report["fixed_layout_constants"]
                  if item["classification"] == "active_profile_bound_abi"]
    assert len(classified) == len(PROFILE_LAYOUT_MEMBERS)
    assert all(len(item["references"]) >= 2 for item in classified)

def test_offset_inventory_covers_each_user_facing_game_function():
    from tools.audit_calibration_contracts import inventory, PROFILE_LAYOUT_MEMBERS
    report = inventory()
    coverage = report["feature_offset_coverage"]
    assert set(coverage) == {
        "survey", "full_preview", "upload_status", "restore_reload", "coordinate_jump",
    }
    assert set(coverage["survey"]["layout_fields"]) == set(PROFILE_LAYOUT_MEMBERS.values())
    assert coverage["upload_status"]["signature_anchors"]
    assert coverage["restore_reload"]["layout_fields"] == ["save_kind", "pending"]
    assert all(item["validation_class"] for item in report["fixed_layout_constants"])
    assert all(item["classification"] for item in report["inline_layout_accesses"])


@pytest.mark.parametrize("expression,expected", [
    ("0x170", 0x170),
    ("88", 88),
    ("STELLARRY_GNAT_NMS_CURRENT ? 0x36C0 : 11992", 0x36C0),
    ("sizeof(int)", None),
    ("STELLARRY_GNAT_NMS_CURRENT ? function() : 1", None),
])
def test_layout_literal_parser_does_not_evaluate_expressions(expression, expected):
    from tools.audit_calibration_contracts import current_layout_literal
    assert current_layout_literal(expression) == expected
