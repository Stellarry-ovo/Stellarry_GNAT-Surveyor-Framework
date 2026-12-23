import struct

import pytest

from Stellarry_GNAT.integrations.function_signatures import SIGNATURES
from Stellarry_GNAT.integrations.version_calibration import _matches, _name_context_offset


def name_call(offset, target=64):
    data = bytearray(bytes.fromhex(
        "48 8B 0D 00 00 00 00 4C 8D 45 80 48 81 C1 00 00 00 00 "
        "44 0F 29 84 24 80 3D 00 00 48 8B 56 20 45 33 C9 C6 45 80 00 E8 00 00 00 00"
    ) + b"\x90" * 64)
    struct.pack_into("<I", data, 14, offset)
    struct.pack_into("<i", data, 39, target - 43)
    return bytes(data)


@pytest.mark.parametrize("offset", [0xCD0, 0xD10])
def test_context_is_extracted_for_old_and_current_build(offset):
    data = name_call(offset)
    assert _matches(data, SIGNATURES["kProceduralNameCallSite"]) == [0]
    assert _name_context_offset(data, 0) == offset


@pytest.mark.parametrize("offset", [0, 0xD11, 0x10008, 0xFFFFFFFF])
def test_invalid_displacement_is_rejected(offset):
    assert _name_context_offset(name_call(offset), 0) is None


def test_invalid_call_target_is_rejected():
    assert _name_context_offset(name_call(0xD10, target=500), 0) is None
    assert _name_context_offset(name_call(0xD10)[:42], 0) is None
