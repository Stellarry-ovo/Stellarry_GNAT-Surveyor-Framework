"""Read-only address audit; never invokes or modifies the running game."""
from __future__ import annotations

import hashlib
import json
import re
import struct
from pathlib import Path

from Stellarry_GNAT.integrations.version_calibration import _matches


def audit(executable: Path) -> dict:
    data = executable.read_bytes()
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    sections = struct.unpack_from("<H", data, pe + 6)[0]
    optional_size = struct.unpack_from("<H", data, pe + 20)[0]
    section_table = pe + 24 + optional_size
    source = (Path(__file__).resolve().parents[1] / "native_runtime/source/game_runtime/bridge.cpp").read_text(encoding="utf-8")
    signatures = {}
    for name in ("kDescriptorContextHost", "kDescriptorBatch", "kDescriptorSelectorWrapper",
                 "kDescriptorRequestUpdate", "kRoleToSpawnData", "kCreatureFilenameLookup",
                 "kSpawnIndividual", "kDescriptorRecursive", "kLoadModel",
                 "kAppearanceCatalogueRoot", "kAppearanceArrayReleaseCall",
                 "kAppearanceObjectPrepare", "kAppearanceObjectGroup",
                 "kAppearanceStageSeed", "kAppearanceRecordDestroy"):
        match = re.search(r"constexpr char " + name + r"\[\] =\s*(.*?);", source, re.S)
        signatures[name] = " ".join(re.findall(r'"([^"]*)"', match[1]))
    result = {"sha256": hashlib.sha256(data).hexdigest(), "entries": {}, "bounds": {}}
    runtime_functions = []
    for index in range(sections):
        offset = section_table + index * 40
        if data[offset:offset + 8].rstrip(b"\0") == b".pdata":
            virtual_size, _, size, raw = struct.unpack_from("<IIII", data, offset + 8)
            for item in range(raw, raw + min(size, virtual_size) - 11, 12):
                start, end, _ = struct.unpack_from("<III", data, item)
                runtime_functions.append((start, end))
    for index in range(sections):
        offset = section_table + index * 40
        if data[offset:offset + 8].rstrip(b"\0") != b".text":
            continue
        _, rva, size, raw = struct.unpack_from("<IIII", data, offset + 8)
        text = data[raw:raw + size]
        for name, signature in signatures.items():
            result["entries"][name] = [hex(rva + entry) for entry in _matches(text, signature)]
            for match in result["entries"][name]:
                result["bounds"][match] = [hex(end) for start, end in runtime_functions if start == int(match, 16)]
    return result


if __name__ == "__main__":
    import sys
    if len(sys.argv) == 4 and sys.argv[2] == "--calls":
        data = Path(sys.argv[1]).read_bytes()
        pe = struct.unpack_from("<I", data, 0x3C)[0]
        section_table = pe + 24 + struct.unpack_from("<H", data, pe + 20)[0]
        target = int(sys.argv[3], 16)
        calls = []
        for index in range(struct.unpack_from("<H", data, pe + 6)[0]):
            offset = section_table + index * 40
            if data[offset:offset + 8].rstrip(b"\0") != b".text":
                continue
            _, rva, size, raw = struct.unpack_from("<IIII", data, offset + 8)
            code = data[raw:raw + size]
            for match in re.finditer(b"\xe8", code):
                at = match.start()
                if at + 5 <= len(code) and rva + at + 5 + struct.unpack_from("<i", code, at + 1)[0] == target:
                    calls.append(hex(rva + at))
        print(json.dumps({"target": hex(target), "candidate_calls": calls}))
    elif len(sys.argv) == 4:
        import capstone
        data = Path(sys.argv[1]).read_bytes()
        pe = struct.unpack_from("<I", data, 0x3C)[0]
        optional_size = struct.unpack_from("<H", data, pe + 20)[0]
        section_table = pe + 24 + optional_size
        start, end = int(sys.argv[2], 16), int(sys.argv[3], 16)
        for index in range(struct.unpack_from("<H", data, pe + 6)[0]):
            offset = section_table + index * 40
            _, rva, size, raw = struct.unpack_from("<IIII", data, offset + 8)
            if rva <= start < rva + size:
                code = data[raw + start - rva:raw + end - rva]
                engine = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_64)
                print(json.dumps([{ "addr": hex(instruction.address),
                                   "bytes": instruction.bytes.hex(),
                                   "instruction": instruction.mnemonic + " " + instruction.op_str }
                                  for instruction in engine.disasm(code, 0x140000000 + start)]))
                break
    else:
        print(json.dumps(audit(Path(sys.argv[1])), indent=2))
