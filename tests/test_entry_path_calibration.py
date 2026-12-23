import struct

import pefile

from Stellarry_GNAT.integrations.entry_path_calibration import (
    build_function_table,
    trace_entry_paths,
)


def _minimal_pe(path):
    payload = bytearray(0x800)
    pe_offset = 0x80
    payload[:2] = b"MZ"
    struct.pack_into("<I", payload, 0x3C, pe_offset)
    payload[pe_offset:pe_offset + 4] = b"PE\0\0"
    struct.pack_into("<H", payload, pe_offset + 4, 0x8664)
    struct.pack_into("<H", payload, pe_offset + 6, 2)
    struct.pack_into("<H", payload, pe_offset + 20, 0xF0)
    optional = pe_offset + 24
    struct.pack_into("<H", payload, optional, 0x20B)
    struct.pack_into("<I", payload, optional + 16, 0x1000)
    struct.pack_into("<Q", payload, optional + 24, 0x140000000)
    struct.pack_into("<I", payload, optional + 32, 0x1000)
    struct.pack_into("<I", payload, optional + 36, 0x200)
    struct.pack_into("<I", payload, optional + 56, 0x3000)
    struct.pack_into("<I", payload, optional + 60, 0x400)
    struct.pack_into("<I", payload, optional + 108, 16)
    struct.pack_into("<II", payload, optional + 112 + 3 * 8, 0x2000, 24)

    sections = optional + 0xF0
    payload[sections:sections + 8] = b".text\0\0\0"
    struct.pack_into("<IIII", payload, sections + 8, 0x100, 0x1000, 0x200, 0x400)
    struct.pack_into("<I", payload, sections + 36, 0x60000020)
    data_section = sections + 40
    payload[data_section:data_section + 8] = b".pdata\0\0"
    struct.pack_into("<IIII", payload, data_section + 8, 0x100, 0x2000, 0x200, 0x600)
    struct.pack_into("<I", payload, data_section + 36, 0x40000040)

    payload[0x400:0x406] = bytes.fromhex("E8 0B 00 00 00 C3")
    payload[0x410:0x413] = bytes.fromhex("FF D0 C3")
    struct.pack_into("<III", payload, 0x600, 0x1000, 0x1006, 0x2020)
    struct.pack_into("<III", payload, 0x60C, 0x1010, 0x1013, 0x2028)
    path.write_bytes(payload)
    return path


def test_entry_trace_follows_direct_calls_and_keeps_the_call_path(tmp_path):
    executable = _minimal_pe(tmp_path / "NMS.exe")

    report = trace_entry_paths(executable)

    assert report.entry_rva == 0x1000
    assert report.effective_entry_rva == 0x1000
    assert not report.protected
    assert report.reachable_functions == {0x1000, 0x1010}
    assert report.path_for(0x1010) == (0x1000, 0x1010)


def test_anchor_matching_only_uses_instructions_reached_from_entry(tmp_path):
    executable = _minimal_pe(tmp_path / "NMS.exe")
    report = trace_entry_paths(executable)

    assert report.matches("FF D0") == [0x1010]
    assert report.matches("90 90") == []


def test_nested_chain_info_segments_resolve_to_the_primary_function(tmp_path):
    executable = _minimal_pe(tmp_path / "NMS.exe")
    payload = bytearray(executable.read_bytes())
    struct.pack_into("<III", payload, 0x600, 0x1000, 0x1006, 0x2040)
    struct.pack_into("<III", payload, 0x60C, 0x1006, 0x1010, 0x2044)
    struct.pack_into("<III", payload, 0x618, 0x1010, 0x1013, 0x2054)
    # Primary unwind record, then two chained records where the second points
    # at the first chain segment rather than at the primary directly.
    payload[0x640:0x640 + 36] = bytes([
        0x01, 0x00, 0x00, 0x00,
        0x21, 0x00, 0x00, 0x00, 0x00, 0x10, 0x00, 0x00,
        0x06, 0x10, 0x00, 0x00, 0x40, 0x20, 0x00, 0x00,
        0x21, 0x00, 0x00, 0x00, 0x06, 0x10, 0x00, 0x00,
        0x10, 0x10, 0x00, 0x00, 0x44, 0x20, 0x00, 0x00,
    ])
    # Use the existing two pdata slots above; add a third slot in a larger
    # minimal image by rewriting the directory size.
    optional = 0x80 + 24
    struct.pack_into("<II", payload, optional + 112 + 3 * 8, 0x2000, 36)
    executable.write_bytes(payload)
    pe = pefile.PE(str(executable), fast_load=True)
    table = build_function_table(pe, pe.get_memory_mapped_image())

    assert table.owner(0x1012) == (0x1000, 0x1013)
    assert table.chunk_map[0x1000] == (
        (0x1000, 0x1006), (0x1006, 0x1010), (0x1010, 0x1013),
    )
