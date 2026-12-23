"""Instruction-level contracts shared by static calibration and regression tests.

Displacements are extracted only after the instruction shape is established.
An in-range address alone is never proof of a compatible object layout.
"""
from __future__ import annotations

import struct
import math
import re
from .function_signatures import SIGNATURES


FEATURE_CALL_ORDINALS = {
    "kProceduralNameCallSite": 0,
    "kAppearanceArrayReleaseCall": 0,
    "kGrassPaletteWriterCallSite": 0,
    "kGrassAltPaletteWriterCallSite": 0,
    "kWaterSelectionCallSite": 0,
}


def signature_call_offsets(signature: str) -> list[int]:
    """Return byte offsets for direct calls encoded in the signature."""
    return [
        index for index, token in enumerate(signature.split())
        if token.upper() == "E8"
    ]


def pe_pointer_at_rva(payload: bytes, rva: int) -> int | None:
    """Read a PE32+ absolute pointer as an RVA without mapping executable code."""
    try:
        if payload[:2] != b"MZ":
            return None
        pe = struct.unpack_from("<I", payload, 0x3C)[0]
        if payload[pe:pe + 4] != b"PE\0\0":
            return None
        count = struct.unpack_from("<H", payload, pe + 6)[0]
        optional_size = struct.unpack_from("<H", payload, pe + 20)[0]
        if optional_size < 32 or struct.unpack_from("<H", payload, pe + 24)[0] != 0x20B:
            return None
        image_base = struct.unpack_from("<Q", payload, pe + 48)[0]
        sections = pe + 24 + optional_size
        for index in range(count):
            entry = sections + index * 40
            virtual, raw_size, raw = struct.unpack_from("<III", payload, entry + 12)
            if virtual <= rva and rva + 8 <= virtual + raw_size:
                offset = raw + rva - virtual
                if offset + 8 > len(payload):
                    return None
                pointer = struct.unpack_from("<Q", payload, offset)[0]
                return pointer - image_base if pointer >= image_base else None
    except (struct.error, OverflowError):
        return None
    return None


def direct_call(text: bytes, position: int) -> int | None:
    if position < 0 or position + 5 > len(text) or text[position] != 0xE8:
        return None
    target = position + 5 + struct.unpack_from("<i", text, position + 1)[0]
    return target if 0 <= target < len(text) else None


def member_offset(text: bytes, position: int, minimum: int, maximum: int,
                  alignment: int = 8) -> int | None:
    if position < 0 or position + 4 > len(text):
        return None
    value = struct.unpack_from("<I", text, position)[0]
    return value if minimum <= value <= maximum and value % alignment == 0 else None


def validate_feature_anchor(name: str, text: bytes, position: int) -> dict:
    """Return a diagnostic contract; callers retain raw candidate counts."""
    result = {"valid": True, "checks": {}}
    if name in FEATURE_CALL_ORDINALS:
        call_offsets = signature_call_offsets(SIGNATURES[name])
        ordinal = FEATURE_CALL_ORDINALS[name]
        call_offset = call_offsets[ordinal] if ordinal < len(call_offsets) else None
        target = (
            direct_call(text, position + call_offset)
            if call_offset is not None else None
        )
        result["checks"]["call_target_in_text"] = target is not None
        result["call_ordinal"] = ordinal
        result["call_offset"] = call_offset
        result["target_offset"] = target
    if name == "kProceduralNameCallSite":
        offset = member_offset(text, position + 14, 0x100, 0x10000)
        result["checks"]["context_member"] = offset is not None
        result["context_offset"] = offset
    elif name == "kAppearanceCatalogueRoot":
        offset = member_offset(text, position + 13, 0x10000, 0x1000000)
        result["checks"]["catalogue_member"] = offset is not None
        result["context_offset"] = offset
    elif name == "kAppearanceCatalogueTable":
        offset = member_offset(text, position + 8, 0x100, 0x1000000)
        result["checks"]["table_member"] = offset is not None
        result["table_offset"] = offset
    result["valid"] = all(result["checks"].values())
    return result


def validate_record_layout(item: dict) -> None:
    """Reject stable but malformed results before recording runtime success."""
    for axis in ("x", "y", "z"):
        value = item.get(axis)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise RuntimeError(f"运行时 ABI 校验失败：星球坐标 {axis} 无效")
    for key, size in (("record_hex", 0x170),):
        value = item.get(key)
        if not isinstance(value, str) or len(value) != size * 2 or not re.fullmatch(r"[0-9a-fA-F]+", value):
            raise RuntimeError(f"运行时 ABI 校验失败：{key} 长度或编码不符")
    for suffix, stride in (("20", 0x20), ("10", 0x10)):
        count, value = item.get(f"array_{suffix}_count"), item.get(f"array_{suffix}_hex")
        if (isinstance(count, bool) or not isinstance(count, int) or not 0 <= count <= 4096
                or not isinstance(value, str) or len(value) != count * stride * 2
                or re.fullmatch(r"[0-9a-fA-F]*", value) is None):
            raise RuntimeError(f"运行时 ABI 校验失败：array_{suffix} 数量与记录长度不符")
