from __future__ import annotations

import ctypes
import os
import time
from ctypes import wintypes
from dataclasses import asdict, dataclass


class MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", wintypes.DWORD), ("dwMemoryLoad", wintypes.DWORD),
        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


class PROCESS_MEMORY_COUNTERS_EX(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t),
        ("PrivateUsage", ctypes.c_size_t),
    ]


@dataclass(frozen=True)
class ResourceSnapshot:
    captured_at: float
    cpu_percent: float
    logical_cpus: int
    memory_total: int
    memory_available: int
    game_running: bool
    game_responding: bool
    game_working_set: int

    def json(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class RuntimePolicy:
    batch_size: int
    queue_depth: int
    candidate_workers: int
    pressure: str
    reserved_for_game: int = 0
    multithreading: bool = False

    def json(self) -> dict:
        return asdict(self)


def _filetime(value: wintypes.FILETIME) -> int:
    return (int(value.dwHighDateTime) << 32) | int(value.dwLowDateTime)


class ResourceMonitor:
    def __init__(self, game_pid: int) -> None:
        self.game_pid = int(game_pid)
        self._last_times: tuple[int, int] | None = None

    def _cpu_percent(self) -> float:
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)

        def read() -> tuple[int, int]:
            idle = wintypes.FILETIME()
            system_kernel = wintypes.FILETIME()
            user = wintypes.FILETIME()
            if not kernel.GetSystemTimes(ctypes.byref(idle), ctypes.byref(system_kernel), ctypes.byref(user)):
                return 0, 0
            return _filetime(idle), _filetime(system_kernel) + _filetime(user)

        current = read()
        if self._last_times is None:
            self._last_times = current
            time.sleep(0.08)
            current = read()
        previous = self._last_times
        self._last_times = current
        total = current[1] - previous[1]
        idle = current[0] - previous[0]
        return round(max(0.0, min(100.0, (1.0 - idle / total) * 100.0)), 2) if total else 0.0

    def _game_state(self) -> tuple[bool, bool, int]:
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        psapi = ctypes.WinDLL("psapi", use_last_error=True)
        handle = kernel.OpenProcess(0x0410, False, self.game_pid)
        if not handle:
            return False, False, 0
        counters = PROCESS_MEMORY_COUNTERS_EX()
        counters.cb = ctypes.sizeof(counters)
        working_set = 0
        if psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
            working_set = int(counters.WorkingSetSize)
        responding = True
        found_window = False
        callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        @callback_type
        def visit(window, _parameter):
            nonlocal responding, found_window
            pid = wintypes.DWORD()
            ctypes.windll.user32.GetWindowThreadProcessId(window, ctypes.byref(pid))
            if int(pid.value) == self.game_pid and ctypes.windll.user32.IsWindowVisible(window):
                found_window = True
                responding = not bool(ctypes.windll.user32.IsHungAppWindow(window))
                return False
            return True

        ctypes.windll.user32.EnumWindows(visit, 0)
        kernel.CloseHandle(handle)
        return True, responding if found_window else True, working_set

    def snapshot(self) -> ResourceSnapshot:
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        memory = MEMORYSTATUSEX()
        memory.dwLength = ctypes.sizeof(memory)
        if not kernel.GlobalMemoryStatusEx(ctypes.byref(memory)):
            raise OSError(ctypes.get_last_error(), "无法读取系统内存状态")
        running, responding, working_set = self._game_state()
        return ResourceSnapshot(
            captured_at=time.time(), cpu_percent=self._cpu_percent(),
            logical_cpus=max(1, int(os.cpu_count() or 1)),
            memory_total=int(memory.ullTotalPhys), memory_available=int(memory.ullAvailPhys),
            game_running=running, game_responding=responding,
            game_working_set=working_set,
        )


def candidate_worker_capacity(logical_cpus: int, enabled: bool) -> int:
    logical = max(1, int(logical_cpus))
    if not enabled:
        return 1
    reserved = max(4, (logical + 2) // 3)
    return max(1, min(8, (logical - reserved) // 2))


def choose_policy(snapshot: ResourceSnapshot, multithreading: bool = True) -> RuntimePolicy:
    logical = max(1, int(snapshot.logical_cpus))
    capacity = candidate_worker_capacity(logical, multithreading)
    reserved = max(0, logical - capacity) if multithreading else max(0, logical - 1)
    ratio = snapshot.memory_available / max(1, snapshot.memory_total)
    if (not snapshot.game_running or not snapshot.game_responding or
            snapshot.cpu_percent >= 92.0 or snapshot.memory_available < 2 * 1024**3 or ratio < 0.08):
        return RuntimePolicy(1, 2, 1, "high", reserved, bool(multithreading))
    if snapshot.cpu_percent >= 80.0 or snapshot.memory_available < 4 * 1024**3 or ratio < 0.15:
        workers = min(2, capacity)
        return RuntimePolicy(2, max(4, workers * 2), workers, "medium", reserved, bool(multithreading))
    workers = capacity
    return RuntimePolicy(min(8, max(4, workers)), max(8, workers * 3), workers,
                         "normal", reserved, bool(multithreading))
