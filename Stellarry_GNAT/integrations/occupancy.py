from __future__ import annotations

import ctypes
import re
import threading
from pathlib import Path


SUFFIX_RE = re.compile(r"^[0-9A-F]{8}$")
_LOCK = threading.Lock()
_FUNCTION = None


def _function():
    global _FUNCTION
    with _LOCK:
        if _FUNCTION is None:
            library_path = Path(__file__).resolve().parents[2] / "native_runtime" / "surveyor_occupancy.dll"
            if not library_path.is_file():
                raise RuntimeError("坐标校验组件不完整")
            library = ctypes.WinDLL(str(library_path))
            function = library.survey_region_system_count
            function.argtypes = (ctypes.c_uint32, ctypes.c_uint32)
            function.restype = ctypes.c_uint32
            _FUNCTION = function
        return _FUNCTION


def system_count(region_suffix: str, galaxy_index: int) -> int:
    suffix = str(region_suffix).upper()
    galaxy = int(galaxy_index)
    if not SUFFIX_RE.fullmatch(suffix):
        raise ValueError("空间区域坐标无效")
    if not 0 <= galaxy <= 255:
        raise ValueError("周目索引必须在 0–255 之间")
    count = int(_function()(int(suffix, 16), galaxy))
    if not 0 <= count <= 0x300:
        raise RuntimeError("坐标校验组件返回了无效结果")
    return count
