"""Per-request progress. No calibration internals are sent to the progress UI."""
from contextvars import ContextVar
import ctypes
import sys


_current = ContextVar("calibration_progress", default=None)


def advance(percent: int) -> None:
    status = _current.get()
    if status is not None:
        status["percent"] = max(status["percent"], min(99, percent))


def run_calibration(session, status):
    token = _current.set(status)
    try:
        advance(2)
        session.compute_device = compatible_device()
        advance(5)
        return session.calibrate_current_version()
    finally:
        _current.reset(token)


def compute_driver():
    return ctypes.WinDLL("nvcuda.dll", winmode=0x800)  # System32 only


def compatible_device():
    """A compatible driver alone does not enable accelerated generation."""
    if sys.platform != "win32":
        return None
    try:
        driver = compute_driver()
        count = ctypes.c_int()
        if driver.cuInit(0) or driver.cuDeviceGetCount(ctypes.byref(count)):
            return None
        for ordinal in range(count.value):
            device, major, minor = ctypes.c_int(), ctypes.c_int(), ctypes.c_int()
            if driver.cuDeviceGet(ctypes.byref(device), ordinal):
                continue
            if driver.cuDeviceComputeCapability(ctypes.byref(major), ctypes.byref(minor), device):
                continue
            if (major.value, minor.value) in {(7, 5), (8, 6), (8, 9), (12, 0)}:
                return ordinal
    except (AttributeError, OSError, ctypes.ArgumentError):
        pass
    return None
