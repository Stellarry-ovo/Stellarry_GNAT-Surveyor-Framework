from __future__ import annotations

import hashlib
import ctypes
import os
import socket
import threading
import time
import uuid

try:
    import winreg
except ImportError:
    winreg = None

from ...integrations.occupancy import system_count


PURPLE_FIRST = 0x3E9
PURPLE_COUNT = 0x40


def _smbios_system_uuid() -> bytes:
    """Read the SMBIOS type-1 hardware UUID without spawning system tools."""
    if os.name != "nt":
        return b""
    try:
        provider = int.from_bytes(b"RSMB", "big")
        kernel32 = ctypes.windll.kernel32
        size = int(kernel32.GetSystemFirmwareTable(provider, 0, None, 0))
        if size <= 8 or size > 16 * 1024 * 1024:
            return b""
        buffer = (ctypes.c_ubyte * size)()
        if int(kernel32.GetSystemFirmwareTable(provider, 0, buffer, size)) != size:
            return b""
        raw = bytes(buffer)
        table_size = int.from_bytes(raw[4:8], "little")
        table = raw[8:8 + table_size]
        offset = 0
        while offset + 4 <= len(table):
            structure_type = table[offset]
            structure_length = table[offset + 1]
            if structure_length < 4 or offset + structure_length > len(table):
                break
            if structure_type == 1 and structure_length >= 0x19:
                value = table[offset + 8:offset + 24]
                if len(value) == 16 and value not in (b"\0" * 16, b"\xff" * 16):
                    return value
            strings_end = table.find(b"\0\0", offset + structure_length)
            if strings_end < 0:
                break
            offset = strings_end + 2
    except (AttributeError, OSError, ValueError):
        pass
    return b""


def _system_volume_serial() -> bytes:
    if os.name != "nt":
        return b""
    try:
        root = os.environ.get("SystemDrive", "C:") + "\\"
        serial = ctypes.c_uint32()
        maximum_component = ctypes.c_uint32()
        flags = ctypes.c_uint32()
        ok = ctypes.windll.kernel32.GetVolumeInformationW(
            ctypes.c_wchar_p(root), None, 0, ctypes.byref(serial),
            ctypes.byref(maximum_component), ctypes.byref(flags), None, 0,
        )
        if ok:
            return int(serial.value).to_bytes(4, "little")
    except (AttributeError, OSError, ValueError):
        pass
    return b""


def _hardware_seed() -> bytes:
    """Hash hardware identifiers so raw serials never leave local memory."""
    components = _smbios_system_uuid() + _system_volume_serial()
    if not components:
        components = f"{socket.gethostname()}:{uuid.getnode()}".encode("utf-8")
    return hashlib.blake2b(
        components, digest_size=16, person=b"GNAT-hardware-v1",
    ).digest()


def _device_seed() -> bytes:
    """Mix a stable local machine identifier without exposing its raw value."""
    identifier = ""
    if winreg is not None:
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography") as key:
                identifier = str(winreg.QueryValueEx(key, "MachineGuid")[0])
        except OSError:
            pass
    if not identifier:
        identifier = f"{socket.gethostname()}:{uuid.getnode()}"
    return hashlib.blake2b(identifier.encode("utf-8"), digest_size=16,
                           person=b"GNAT-device-v1").digest()


class TimeAddressGenerator:
    """Generate non-sequential portal systems from changing host time state."""

    def __init__(self) -> None:
        self._counter = 0
        self._lock = threading.Lock()
        self._device = _device_seed()
        self._hardware = _hardware_seed()
        self._session = os.urandom(16)

    def next_system(self, galaxy_index: int = 0) -> str:
        return self.next_batch(galaxy_index, 1)[0]

    def next_batch(self, galaxy_index: int, count: int) -> list[str]:
        galaxy = int(galaxy_index)
        if not 0 <= galaxy <= 255:
            raise ValueError("周目索引必须在 0–255 之间")
        if not 1 <= count <= 256:
            raise ValueError("候选批量必须在 1–256 之间")
        with self._lock:
            first = self._counter
            self._counter += count
            entropy = f"{time.time_ns()}:{time.perf_counter_ns()}:{galaxy}:{first}".encode("ascii")
        batch_seed = hashlib.blake2b(
                                     entropy + self._session + self._device + self._hardware,
                                     digest_size=32, person=b"GNAT-batch-v1").digest()
        return [self._system_from_value(int.from_bytes(
            hashlib.blake2b(batch_seed + index.to_bytes(4, "little"), digest_size=16).digest(),
            "big"), galaxy) for index in range(count)]

    @staticmethod
    def _system_from_value(value: int, galaxy: int) -> str:
        x = (value >> 12) & 0xFFF
        z = (value >> 24) & 0xFFF
        y = (value >> 36) & 0xFF
        if x == z == y == 0:
            x = 1
        suffix = f"{y:02X}{z:03X}{x:03X}"
        legacy_count = system_count(suffix, galaxy)
        selector = (value >> 52) % (legacy_count + PURPLE_COUNT)
        system = selector if selector < legacy_count else (
            PURPLE_FIRST + selector - legacy_count
        )
        return f"0{system:03X}{y:02X}{z:03X}{x:03X}"


def planet_portal(system_portal: str, slot: int) -> str:
    if not 0 <= int(slot) < 6:
        raise ValueError("星球槽位必须在 0–5 之间")
    return f"{int(slot) + 1:X}{system_portal[1:]}"
