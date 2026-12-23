from __future__ import annotations

from bisect import bisect_right
from collections import defaultdict, deque
from dataclasses import dataclass
import os
from pathlib import Path
import struct
import time
from typing import Iterable, Mapping

import capstone
import pefile


MAX_FUNCTIONS = 300_000
MAX_CODE_BYTES = 160_000_000
MAX_DATA_SCANS = 500_000
MAX_DATA_WINDOW = 0x40000
PROTECTED_HEADER_SIZE = 0xF0
PROTECTED_HEADER_MAGIC = 0xC0DEC0DF
POINTER_SECTIONS = frozenset({b".rdata", b".data", b"_RDATA"})


@dataclass(frozen=True)
class ProtectedEntry:
    protected_entry_rva: int
    effective_entry_rva: int
    image_base: int
    protected: bool
    magic: int = 0
    bind_rva: int = 0
    bind_size: int = 0


@dataclass(frozen=True)
class FunctionTable:
    """Logical x64 functions, merging UNW_FLAG_CHAININFO continuation chunks."""

    segments: tuple[tuple[int, int, int], ...]
    chunk_map: Mapping[int, tuple[tuple[int, int], ...]]
    starts: tuple[int, ...]

    def owner(self, address: int) -> tuple[int, int] | None:
        low, high = 0, len(self.segments)
        while low < high:
            middle = (low + high) // 2
            begin, end, _root = self.segments[middle]
            if address < begin:
                high = middle
            elif address >= end:
                low = middle + 1
            else:
                return self.segments[middle][2], end
        return None

    def owner_root(self, address: int) -> int | None:
        found = self.owner(address)
        return found[0] if found else None


class CodeSearchIndex:
    """Search only bytes belonging to functions reachable from the EXE entry."""

    separator = b"\xCC" * 64

    def __init__(self, image: bytes, ranges: Iterable[tuple[int, int]]) -> None:
        buffer = bytearray()
        segments: list[tuple[int, int, int]] = []
        for begin, end in ranges:
            if begin < 0 or end <= begin or end > len(image):
                continue
            buffer_start = len(buffer)
            buffer.extend(image[begin:end])
            segments.append((buffer_start, len(buffer), begin))
            buffer.extend(self.separator)
        self.buffer = bytes(buffer)
        self.segments = segments
        self.buffer_starts = [item[0] for item in segments]

    def find(self, signature: str) -> list[int]:
        pattern, mask = _pattern(signature)
        needle, needle_offset = _best_fixed_needle(pattern, mask)
        if not needle:
            return []
        results: list[int] = []
        cursor = 0
        limit = len(self.buffer)
        while True:
            found = self.buffer.find(needle, cursor)
            if found < 0:
                break
            cursor = found + 1
            start = found - needle_offset
            if start < 0 or start + len(pattern) > limit:
                continue
            index = bisect_right(self.buffer_starts, start) - 1
            if index < 0:
                continue
            buffer_begin, buffer_end, original_begin = self.segments[index]
            if start < buffer_begin or start + len(pattern) > buffer_end:
                continue
            if _matches_at(self.buffer, start, pattern, mask):
                results.append(original_begin + (start - buffer_begin))
        return sorted(set(results))


@dataclass(frozen=True)
class ReachabilityReport:
    entry_rva: int
    effective_entry_rva: int
    protected: bool
    functions: FunctionTable
    reachable_functions: frozenset[int]
    synthetic_functions: frozenset[int]
    parent_of: Mapping[int, int | None]
    data_starts: frozenset[int]
    code_ranges: tuple[tuple[int, int], ...]
    search_index: CodeSearchIndex
    stats: Mapping[str, int]
    truncated: bool
    elapsed_seconds: float

    def path_for(self, address: int) -> tuple[int, ...]:
        root = address if address in self.parent_of else self.functions.owner_root(address)
        if root is None or root not in self.parent_of:
            return ()
        path = [root]
        seen = {root}
        while self.parent_of[root] is not None:
            parent = self.parent_of[root]
            if parent in seen:
                break
            seen.add(parent)
            path.append(parent)
            root = parent
        path.reverse()
        return tuple(path)

    def is_reachable(self, address: int) -> bool:
        if address in self.parent_of:
            return True
        root = self.functions.owner_root(address)
        return root is not None and root in self.parent_of

    def matches(self, signature: str) -> list[int]:
        return self.search_index.find(signature)


def _pattern(signature: str) -> tuple[bytes, bytes]:
    data = bytearray()
    mask = bytearray()
    for token in signature.split():
        if token in {"?", "??"}:
            data.append(0)
            mask.append(0)
        else:
            data.append(int(token, 16))
            mask.append(0xFF)
    return bytes(data), bytes(mask)


def _best_fixed_needle(pattern: bytes, mask: bytes) -> tuple[bytes, int]:
    best_start = 0
    best_length = 0
    current_start = 0
    current_length = 0
    for index, value in enumerate(mask):
        if value:
            if current_length == 0:
                current_start = index
            current_length += 1
            if current_length > best_length:
                best_start = current_start
                best_length = current_length
        else:
            current_length = 0
    if best_length == 0:
        return b"", 0
    return pattern[best_start:best_start + best_length], best_start


def _matches_at(data: bytes, position: int, pattern: bytes, mask: bytes) -> bool:
    if position < 0 or position + len(pattern) > len(data):
        return False
    for index, wanted in enumerate(pattern):
        if mask[index] and data[position + index] != wanted:
            return False
    return True


def _primary_root(
    begin: int, records: Mapping[int, tuple[int, int]], image: bytes
) -> int:
    seen: set[int] = set()
    current = begin
    while current not in seen:
        seen.add(current)
        record = records.get(current)
        if record is None:
            return begin
        _end, unwind = record
        if ((image[unwind] >> 3) & 4) == 0:
            return current
        count = image[unwind + 2]
        parent = struct.unpack_from(
            "<III", image, unwind + 4 + ((count + 1) & ~1) * 2
        )[0]
        if parent not in records:
            return begin
        current = parent
    raise ValueError("EXE 的链式 unwind 信息存在循环，无法构建函数边界")


def build_function_table(pe: pefile.PE, image: bytes) -> FunctionTable:
    directory = pe.OPTIONAL_HEADER.DATA_DIRECTORY[3]
    rva = int(directory.VirtualAddress)
    size = int(directory.Size)
    image_size = int(pe.OPTIONAL_HEADER.SizeOfImage)
    if not rva or size < 12 or size % 12 or rva + size > image_size:
        raise ValueError("游戏 EXE 缺少 x64 异常函数表，无法构建入口调用路径")
    records: dict[int, tuple[int, int]] = {}
    for offset in range(rva, rva + size, 12):
        begin, end, unwind = struct.unpack_from("<III", image, offset)
        if begin < end <= image_size and 0 < unwind < image_size:
            records[int(begin)] = (int(end), int(unwind))
    if not records:
        raise ValueError("游戏 EXE 的 x64 异常函数表为空")
    segments = [
        (begin, end, _primary_root(begin, records, image))
        for begin, (end, _unwind) in records.items()
    ]
    segments.sort()
    chunks: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for begin, end, root in segments:
        chunks[root].append((begin, end))
    chunk_map = {root: tuple(sorted(items)) for root, items in chunks.items()}
    return FunctionTable(
        segments=tuple(segments),
        chunk_map=chunk_map,
        starts=tuple(begin for begin, _end, _root in segments),
    )


def read_protected_entry(
    pe: pefile.PE, image: bytes, functions: FunctionTable
) -> ProtectedEntry:
    image_base = int(pe.OPTIONAL_HEADER.ImageBase)
    entry_rva = int(pe.OPTIONAL_HEADER.AddressOfEntryPoint)
    if entry_rva < PROTECTED_HEADER_SIZE:
        return ProtectedEntry(entry_rva, entry_rva, image_base, False)
    raw = struct.unpack_from(
        "<60I", image, entry_rva - PROTECTED_HEADER_SIZE
    )
    decoded = [raw[0]]
    for index in range(1, len(raw)):
        decoded.append(raw[index] ^ raw[index - 1])
    if decoded[1] != PROTECTED_HEADER_MAGIC:
        return ProtectedEntry(entry_rva, entry_rva, image_base, False)
    preferred = decoded[2] | (decoded[3] << 32)
    stored_entry = decoded[4]
    bind_offset = decoded[6]
    bind_size = decoded[7]
    oep_rva = decoded[8]
    image_size = int(pe.OPTIONAL_HEADER.SizeOfImage)
    executable_ranges = [
        (int(section.VirtualAddress),
         int(section.VirtualAddress + max(section.Misc_VirtualSize, section.SizeOfRawData)))
        for section in pe.sections
        if int(section.Characteristics) & 0x20000000
    ]
    bind_rva = entry_rva - int(bind_offset)
    valid = (
        preferred == image_base
        and stored_entry == entry_rva
        and bind_offset > 0
        and bind_size > 0
        and bind_rva >= 0
        and bind_rva + int(bind_size) <= image_size
        and any(begin <= oep_rva < end for begin, end in executable_ranges)
        and functions.owner_root(int(oep_rva)) == int(oep_rva)
    )
    if not valid:
        raise ValueError("游戏保护入口头校验失败，拒绝按未经验证的入口校准")
    return ProtectedEntry(
        protected_entry_rva=entry_rva,
        effective_entry_rva=int(oep_rva),
        image_base=image_base,
        protected=True,
        magic=decoded[1],
        bind_rva=int(bind_rva),
        bind_size=int(bind_size),
    )


def _merged_ranges(ranges: Iterable[tuple[int, int]]) -> tuple[tuple[int, int], ...]:
    ordered = sorted((begin, end) for begin, end in ranges if end > begin)
    if not ordered:
        return ()
    merged: list[tuple[int, int]] = [ordered[0]]
    for begin, end in ordered[1:]:
        last_begin, last_end = merged[-1]
        if begin <= last_end:
            merged[-1] = (last_begin, max(last_end, end))
        else:
            merged.append((begin, end))
    return tuple(merged)


def trace_entry_paths(path: Path) -> ReachabilityReport:
    from .calibration_progress import advance
    started = time.perf_counter()
    path = Path(path).resolve()
    pe = pefile.PE(data=path.read_bytes(), fast_load=True)
    if pe.FILE_HEADER.Machine != 0x8664 or pe.OPTIONAL_HEADER.Magic != 0x20B:
        raise ValueError("入口追踪仅支持 x64 PE 游戏程序")
    image = pe.get_memory_mapped_image()
    image_size = int(pe.OPTIONAL_HEADER.SizeOfImage)
    functions = build_function_table(pe, image)
    advance(19)
    protected = read_protected_entry(pe, image, functions)
    executable_ranges = [
        (int(section.VirtualAddress),
         int(section.VirtualAddress + max(section.Misc_VirtualSize, section.SizeOfRawData)))
        for section in pe.sections
        if int(section.Characteristics) & 0x20000000
    ]
    pointer_ranges = [
        (int(section.VirtualAddress),
         int(section.VirtualAddress + max(section.Misc_VirtualSize, section.SizeOfRawData)))
        for section in pe.sections
        if bytes(section.Name).rstrip(b"\0") in POINTER_SECTIONS
    ]

    def is_executable(address: int) -> bool:
        return any(begin <= address < end for begin, end in executable_ranges)

    def is_pointer_data(address: int) -> bool:
        return any(begin <= address < end for begin, end in pointer_ranges)

    pending: deque[int] = deque([protected.effective_entry_rva])
    parent_of: dict[int, int | None] = {protected.effective_entry_rva: None}
    decoded: set[int] = set()
    synthetic: set[int] = set()
    seen_data: set[int] = set()
    scanned_chunks: set[tuple[int, int]] = set()
    data_starts: set[int] = set()
    decoder = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_64)
    stats = {"code_bytes": 0, "data_scans": 0, "instructions": 0, "functions": 0}
    truncated = False

    def enqueue(target: int, parent: int) -> None:
        if target < 0 or target >= image_size or not is_executable(target):
            return
        found = functions.owner(target)
        root = found[0] if found else target
        if found is None:
            synthetic.add(root)
        if root not in parent_of:
            parent_of[root] = parent
            pending.append(root)

    def scan_data(target: int, parent: int, depth: int = 0) -> None:
        nonlocal truncated
        if not is_pointer_data(target):
            return
        start = target & ~7
        if start in seen_data:
            return
        if stats["data_scans"] >= MAX_DATA_SCANS:
            truncated = True
            return
        seen_data.add(start)
        data_starts.add(start)
        stats["data_scans"] += 1
        slot = start
        end = min(start + MAX_DATA_WINDOW, image_size)
        hits = 0
        misses = 0
        total = 0
        image_base = int(pe.OPTIONAL_HEADER.ImageBase)
        while slot + 8 <= end:
            value = struct.unpack_from("<Q", image, slot)[0]
            total += 8
            if value and image_base <= value < image_base + image_size:
                rv = value - image_base
                if is_executable(rv):
                    hits += 1
                    misses = 0
                    enqueue(rv, parent)
                else:
                    misses += 1
                    if (
                        hits == 0
                        and depth < 1
                        and total <= 32
                        and is_pointer_data(rv)
                    ):
                        scan_data(rv, parent, depth + 1)
            else:
                misses += 1
            if hits == 0 and total >= 32:
                break
            if hits and misses >= 4:
                break
            if total >= 0x2000 and hits < total // 64:
                break
            slot += 8

    while pending and not truncated:
        function_rva = pending.popleft()
        if function_rva in decoded:
            continue
        if function_rva in functions.chunk_map:
            chunks = functions.chunk_map[function_rva]
        elif function_rva in synthetic:
            section_end = next(
                (end for begin, end in executable_ranges
                 if begin <= function_rva < end),
                None,
            )
            if section_end is None:
                decoded.add(function_rva)
                continue
            chunks = ((function_rva, min(function_rva + 0x400, section_end, image_size)),)
        else:
            decoded.add(function_rva)
            continue
        for begin, end in chunks:
            if (begin, end) in scanned_chunks:
                continue
            scanned_chunks.add((begin, end))
            stats["code_bytes"] += end - begin
            if (
                len(decoded) + len(pending) + len(seen_data) >= MAX_FUNCTIONS
                or stats["code_bytes"] > MAX_CODE_BYTES
            ):
                truncated = True
                break
            data = image[begin:end]
            for address, size, mnemonic, operands in decoder.disasm_lite(data, begin):
                stats["instructions"] += 1
                if mnemonic in {"call", "jmp"}:
                    if operands.startswith("0x"):
                        target = int(operands, 16)
                        if mnemonic == "call" or target != function_rva:
                            enqueue(target, function_rva)
                    continue
                if "rip" not in operands:
                    continue
                if mnemonic != "lea":
                    if not mnemonic.startswith("mov") or "," not in operands:
                        continue
                    if "[" in operands.split(",", 1)[0]:
                        continue
                start = operands.find("[rip")
                if start < 0:
                    continue
                bracket = operands.find("]", start)
                if bracket < 0:
                    continue
                expression = operands[start + 4:bracket].strip()
                try:
                    if expression.startswith("+"):
                        displacement = int(expression[1:].strip(), 16)
                    elif expression.startswith("-"):
                        displacement = -int(expression[1:].strip(), 16)
                    else:
                        displacement = int(expression, 16)
                except ValueError:
                    continue
                target = address + size + displacement
                if is_pointer_data(target):
                    scan_data(target, function_rva)
            if truncated:
                break
        decoded.add(function_rva)
        stats["functions"] = len(decoded)
        if len(decoded) % 256 == 0:
            advance(19 + min(28, 28 * len(decoded) // max(1, len(functions.starts))))
        if os.environ.get("STELLARRY_TRACE_DEBUG") and len(decoded) % 10000 == 0:
            print(
                "entry-trace",
                len(decoded),
                len(pending),
                stats["code_bytes"],
                stats["data_scans"],
                round(time.perf_counter() - started, 2),
                flush=True,
            )

    if os.environ.get("STELLARRY_TRACE_DEBUG"):
        print(
            "entry-trace bfs-done",
            len(decoded),
            len(pending),
            stats["code_bytes"],
            stats["data_scans"],
            round(time.perf_counter() - started, 2),
            flush=True,
        )
    ranges = list(scanned_chunks)
    for root in synthetic:
        if root not in parent_of:
            continue
        section_end = next(
            (end for begin, end in executable_ranges if begin <= root < end),
            None,
        )
        if section_end is not None:
            ranges.append((root, min(root + 0x400, section_end, image_size)))
    code_ranges = _merged_ranges(ranges)
    if os.environ.get("STELLARRY_TRACE_DEBUG"):
        print(
            "entry-trace merged",
            len(code_ranges),
            sum(end - begin for begin, end in code_ranges),
            round(time.perf_counter() - started, 2),
            flush=True,
        )
    search_index = CodeSearchIndex(image, code_ranges)
    if os.environ.get("STELLARRY_TRACE_DEBUG"):
        print(
            "entry-trace indexed",
            len(search_index.buffer),
            round(time.perf_counter() - started, 2),
            flush=True,
        )
    return ReachabilityReport(
        entry_rva=protected.protected_entry_rva,
        effective_entry_rva=protected.effective_entry_rva,
        protected=protected.protected,
        functions=functions,
        reachable_functions=frozenset(decoded),
        synthetic_functions=frozenset(synthetic),
        parent_of=dict(parent_of),
        data_starts=frozenset(data_starts),
        code_ranges=code_ranges,
        search_index=search_index,
        stats=stats,
        truncated=truncated,
        elapsed_seconds=time.perf_counter() - started,
    )
