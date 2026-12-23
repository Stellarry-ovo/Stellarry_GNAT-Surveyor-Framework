"""Read the live resource catalogue without hooks, calls, or memory writes."""
import ctypes
from ctypes import wintypes
import json
import struct
from pathlib import Path

import capstone

from Stellarry_GNAT.integrations.game_session import _process_modules
from tools.audit_preview_descriptor_entries import audit


def read_catalogue(pid: int, executable: Path) -> dict:
    entries = audit(executable)["entries"]["kRoleToSpawnData"]
    if len(entries) != 1:
        raise RuntimeError("RoleToSpawnData signature must be unique")
    entry = int(entries[0], 16)
    image = executable.read_bytes()
    pe = struct.unpack_from("<I", image, 0x3C)[0]
    section_table = pe + 24 + struct.unpack_from("<H", image, pe + 20)[0]
    code = None
    for index in range(struct.unpack_from("<H", image, pe + 6)[0]):
        offset = section_table + index * 40
        _, rva, size, raw = struct.unpack_from("<IIII", image, offset + 8)
        if rva <= entry < rva + size:
            code = image[raw + entry - rva:raw + entry - rva + 0x50]
            break
    if code is None:
        raise RuntimeError("Entry is outside PE sections")
    engine = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_64)
    engine.detail = True
    instructions = list(engine.disasm(code, entry))
    global_load = next(i for i in instructions if i.mnemonic == "mov" and
                       i.op_str.startswith("rcx, qword ptr [rip +"))
    ecosystem_offset = next(i.operands[1].imm for i in instructions
                            if i.mnemonic == "add" and i.op_str.startswith("rcx,"))
    global_rva = global_load.address + global_load.size + global_load.operands[1].mem.disp
    module = next(m for m in _process_modules(pid)
                  if m[3].resolve() == executable.resolve())
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.ReadProcessMemory.argtypes = [wintypes.HANDLE, ctypes.c_void_p,
                                        ctypes.c_void_p, ctypes.c_size_t,
                                        ctypes.POINTER(ctypes.c_size_t)]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.OpenProcess(0x1000 | 0x10, False, pid)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())

    def read(address: int, size: int) -> bytes:
        buffer = ctypes.create_string_buffer(size)
        count = ctypes.c_size_t()
        if not kernel.ReadProcessMemory(handle, address, buffer, size, ctypes.byref(count)):
            raise ctypes.WinError(ctypes.get_last_error())
        if count.value != size:
            raise RuntimeError("Partial process read")
        return buffer.raw

    def pointer(address: int) -> int:
        return struct.unpack("<Q", read(address, 8))[0]

    def text(pointer_value: int, length: int) -> str:
        if not pointer_value or length <= 0 or length > 4096:
            return ""
        return read(pointer_value, length).split(b"\0", 1)[0].decode("utf-8", "replace")

    try:
        manager = pointer(module[0] + global_rva)
        table = pointer(manager + ecosystem_offset + 0x44330)
        header = read(table, 16)
        rows, count = struct.unpack_from("<QI", header)
        if count > 4096:
            raise RuntimeError("Unreasonable resource count")
        data = read(rows, count * 0x30)
        records = []
        for index in range(count):
            row = data[index * 0x30:(index + 1) * 0x30]
            extra, extra_len = struct.unpack_from("<QI", row)
            filename, filename_len = struct.unpack_from("<QI", row, 0x10)
            records.append({"id": row[0x20:0x30].split(b"\0", 1)[0].decode("ascii", "replace"),
                            "filename": text(filename, filename_len),
                            "extra_filename": text(extra, extra_len),
                            "row_hex": row.hex()})
        return {"pid": pid, "global_rva": hex(global_rva), "records": records}
    finally:
        kernel.CloseHandle(handle)


if __name__ == "__main__":
    import sys
    result = read_catalogue(int(sys.argv[1]), Path(sys.argv[2]))
    output = Path("outputs/preview_descriptor_contract/live_creature_filenames.json")
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"output": str(output), "records": len(result["records"]),
                      "sample": result["records"][:3]}, ensure_ascii=False))
