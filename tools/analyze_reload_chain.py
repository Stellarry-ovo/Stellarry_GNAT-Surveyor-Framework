from __future__ import annotations

import argparse
import re
import struct
from pathlib import Path

import pefile
from capstone import CS_ARCH_X86, CS_MODE_64, Cs


PATTERNS = {
    "manual_restore_ui_action": (
        "48 83 EC 48 48 8B 0D ?? ?? ?? ?? 33 D2 "
        "48 81 C1 20 90 84 00 C6 05 ?? ?? ?? ?? 00 E8 ?? ?? ?? ?? "
        "45 33 C9 48 8D 15 ?? ?? ?? ?? 41 B8 E8 03 00 00"
    ),
}


def compile_pattern(value: str) -> tuple[bytes, bytes]:
    data = bytearray()
    mask = bytearray()
    for token in value.split():
        if token == "??":
            data.append(0)
            mask.append(0)
        else:
            data.append(int(token, 16))
            mask.append(0xFF)
    return bytes(data), bytes(mask)


def find_all(data: bytes, pattern: bytes, mask: bytes) -> list[int]:
    expression = b"".join(
        re.escape(bytes((value,))) if keep else b"."
        for value, keep in zip(pattern, mask)
    )
    return [match.start() for match in re.finditer(expression, data, re.DOTALL)]


def relative_target(image_base: int, section_rva: int, data: bytes, offset: int) -> int:
    displacement = struct.unpack_from("<i", data, offset + 1)[0]
    return image_base + section_rva + offset + 5 + displacement


def disassemble(md: Cs, pe: pefile.PE, address: int, size: int = 192) -> None:
    image_base = int(pe.OPTIONAL_HEADER.ImageBase)
    rva = address - image_base
    offset = pe.get_offset_from_rva(rva)
    code = pe.__data__[offset:offset + size]
    for instruction in md.disasm(code, address):
        print(f"  {instruction.address:016X}  {instruction.mnemonic:8} {instruction.op_str}")
        if instruction.mnemonic == "ret":
            break


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("executable", type=Path)
    args = parser.parse_args()
    pe = pefile.PE(str(args.executable), fast_load=True)
    image_base = int(pe.OPTIONAL_HEADER.ImageBase)
    text = next(section for section in pe.sections
                if section.Name.rstrip(b"\0") == b".text")
    text_data = text.get_data()
    text_rva = int(text.VirtualAddress)
    md = Cs(CS_ARCH_X86, CS_MODE_64)

    for value in (0x2FEB90, 0x2FEB94, 0x318970, 0x318974):
        encoded = struct.pack("<I", value)
        hits = [match.start() for match in re.finditer(re.escape(encoded), text_data)]
        rendered = ", ".join(
            f"{image_base + text_rva + hit:016X}" for hit in hits[:24]
        )
        print(f"immediate {value:#x}: {len(hits)} hit(s) {rendered}")

    targets: set[int] = set()
    for name, source in PATTERNS.items():
        pattern, mask = compile_pattern(source)
        matches = find_all(text_data, pattern, mask)
        print(f"{name}: {len(matches)} match(es)")
        for match in matches:
            address = image_base + text_rva + match
            print(f"match VA={address:016X} RVA={address - image_base:08X}")
            for instruction in md.disasm(text_data[match:match + 128], address):
                print(f"  {instruction.address:016X}  {instruction.mnemonic:8} {instruction.op_str}")
                if instruction.mnemonic == "call" and instruction.bytes[0] == 0xE8:
                    target = relative_target(
                        image_base, text_rva, text_data,
                        match + instruction.address - address,
                    )
                    targets.add(target)
                    print(f"    -> direct target VA={target:016X} RVA={target - image_base:08X}")
                if instruction.mnemonic == "ret":
                    break

    for target in sorted(targets):
        print(f"\nTARGET VA={target:016X} RVA={target - image_base:08X}")
        disassemble(md, pe, target)


if __name__ == "__main__":
    main()
