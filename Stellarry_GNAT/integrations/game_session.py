from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from ctypes import wintypes
from pathlib import Path
from typing import Any

from .version_calibration import CompatibilityStore, executable_digest, inspect_executable
from .calibration_contracts import validate_record_layout
from .calibration_progress import advance
from ..data.runtime_detail_projection import enrich_runtime_result
from .upload_status import verified_result

try:
    import orjson as _fast_json
except ImportError:  # pragma: no cover - optional acceleration
    _fast_json = None


def _read_json(path: Path) -> Any:
    """Read a runtime response with a fast parser when it is available.

    The native bridge writes complete JSON documents.  Keeping the fallback
    parser makes source builds portable while avoiding an unnecessary
    bytes->text->Python JSON round trip in the survey hot path.
    """
    payload = path.read_bytes()
    if _fast_json is not None:
        return _fast_json.loads(payload)
    return json.loads(payload)


SUPPORTED_BUILDS = {
    "10BE6135ADD3A33D8F0B7068FC7DCE6A28F4813EF67A9C65572FEF5A5CD264F4": "v645",
    "6213BED7F859766D4064DE704BE25F119F84449FA13D78A3E40E162364A552AD": "v179292",
}
PORTAL_RE = re.compile(r"^[0-9A-F]{12}$")
MAX_DISCOVERY_REQUEST_FILES = 128
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
TH32CS_SNAPPROCESS = 0x00000002
TH32CS_SNAPMODULE = 0x00000008
TH32CS_SNAPMODULE32 = 0x00000010
PROCESS_VM_READ = 0x0010
SEE_MASK_NOCLOSEPROCESS = 0x00000040
SW_HIDE = 0
WAIT_OBJECT_0 = 0
WAIT_TIMEOUT = 258
class RestoreReloadTimeout(TimeoutError):
    def __init__(self, message: str, *, request_consumed: bool) -> None:
        super().__init__(message)
        self.request_consumed = request_consumed


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD), ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", wintypes.LONG),
        ("dwFlags", wintypes.DWORD), ("szExeFile", wintypes.WCHAR * 260),
    ]


class MODULEENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD), ("th32ModuleID", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD), ("GlblcntUsage", wintypes.DWORD),
        ("ProccntUsage", wintypes.DWORD), ("modBaseAddr", ctypes.POINTER(ctypes.c_ubyte)),
        ("modBaseSize", wintypes.DWORD), ("hModule", wintypes.HMODULE),
        ("szModule", wintypes.WCHAR * 256), ("szExePath", wintypes.WCHAR * 260),
    ]


class SHELLEXECUTEINFOW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD), ("fMask", wintypes.ULONG),
        ("hwnd", wintypes.HWND), ("lpVerb", wintypes.LPCWSTR),
        ("lpFile", wintypes.LPCWSTR), ("lpParameters", wintypes.LPCWSTR),
        ("lpDirectory", wintypes.LPCWSTR), ("nShow", ctypes.c_int),
        ("hInstApp", wintypes.HINSTANCE), ("lpIDList", ctypes.c_void_p),
        ("lpClass", wintypes.LPCWSTR), ("hkeyClass", wintypes.HKEY),
        ("dwHotKey", wintypes.DWORD), ("hIconOrMonitor", wintypes.HANDLE),
        ("hProcess", wintypes.HANDLE),
    ]


def _loader_access_denied(completed: subprocess.CompletedProcess[str]) -> bool:
    output = f"{completed.stdout or ''}\n{completed.stderr or ''}".casefold()
    return "openprocess failed: 5" in output


def _run_loader_elevated(loader: Path, pid: int, dll: Path, cwd: Path) -> None:
    """Retry only the one-shot bridge loader at high integrity.

    The main UI remains at the user's normal integrity level.  Windows shows
    its standard UAC consent prompt, and cancellation is reported explicitly.
    """
    if os.name != "nt":
        raise RuntimeError("游戏以更高权限运行，当前平台无法请求加载权限")
    shell = ctypes.WinDLL("shell32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    shell.ShellExecuteExW.argtypes = [ctypes.POINTER(SHELLEXECUTEINFOW)]
    shell.ShellExecuteExW.restype = wintypes.BOOL
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel.GetExitCodeProcess.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    parameters = subprocess.list2cmdline([
        "--pid", str(int(pid)), "--dll", str(dll.resolve()),
    ])
    info = SHELLEXECUTEINFOW()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = SEE_MASK_NOCLOSEPROCESS
    info.lpVerb = "runas"
    info.lpFile = str(loader.resolve())
    info.lpParameters = parameters
    info.lpDirectory = str(cwd.resolve())
    info.nShow = SW_HIDE
    if not shell.ShellExecuteExW(ctypes.byref(info)):
        error = ctypes.get_last_error()
        if error == 1223:
            raise RuntimeError(
                "游戏以管理员权限运行，但用户取消了 Windows 权限确认"
            )
        raise RuntimeError(f"无法请求游戏组件加载权限（Windows 错误 {error}）")
    try:
        wait = kernel.WaitForSingleObject(info.hProcess, 20000)
        if wait == WAIT_TIMEOUT:
            raise RuntimeError("管理员权限加载游戏组件超时")
        if wait != WAIT_OBJECT_0:
            raise RuntimeError(f"等待管理员权限加载助手失败（Windows 状态 {wait}）")
        exit_code = wintypes.DWORD()
        if not kernel.GetExitCodeProcess(info.hProcess, ctypes.byref(exit_code)):
            raise RuntimeError(
                f"无法读取管理员权限加载结果（Windows 错误 {ctypes.get_last_error()}）"
            )
        if exit_code.value != 0:
            raise RuntimeError(
                "管理员权限加载仍被拒绝；请确认安全软件未阻止本工具访问 NMS.exe"
            )
    finally:
        if info.hProcess:
            kernel.CloseHandle(info.hProcess)


def _selected_path(pid: int) -> Path | None:
    """Query only the selected process; never cache liveness or switch PIDs."""
    if not 0 < pid <= 0xffffffff:
        return None
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)
    ]
    handle = kernel.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return None
    try:
        size = wintypes.DWORD(32768)
        buffer = ctypes.create_unicode_buffer(size.value)
        if kernel.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
            path = Path(buffer.value)
            if path.name.casefold() == "nms.exe":
                return path
        return None
    finally:
        kernel.CloseHandle(handle)


def _process_paths() -> list[tuple[int, Path]]:
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    snapshot = kernel.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snapshot == wintypes.HANDLE(-1).value:
        return []
    result: list[tuple[int, Path]] = []
    entry = PROCESSENTRY32W()
    entry.dwSize = ctypes.sizeof(entry)
    try:
        ok = kernel.Process32FirstW(snapshot, ctypes.byref(entry))
        while ok:
            if entry.szExeFile.casefold() == "nms.exe":
                handle = kernel.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, entry.th32ProcessID)
                if handle:
                    try:
                        size = wintypes.DWORD(32768)
                        buffer = ctypes.create_unicode_buffer(size.value)
                        if kernel.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
                            result.append((int(entry.th32ProcessID), Path(buffer.value)))
                    finally:
                        kernel.CloseHandle(handle)
            ok = kernel.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel.CloseHandle(snapshot)
    return result


def _digest(path: Path) -> str:
    return executable_digest(path)


def _is_runtime_module(name: str) -> bool:
    name = name.casefold()
    return name == "surveyor_runtime.dll" or (
        name.startswith("surveyor_runtime_") and name.endswith(".dll")
    )


def _process_modules(pid: int) -> list[tuple[int, int, str, Path]]:
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    snapshot = kernel.CreateToolhelp32Snapshot(
        TH32CS_SNAPMODULE | TH32CS_SNAPMODULE32, int(pid)
    )
    if snapshot == wintypes.HANDLE(-1).value:
        return []
    result: list[tuple[int, int, str, Path]] = []
    entry = MODULEENTRY32W()
    entry.dwSize = ctypes.sizeof(entry)
    try:
        ok = kernel.Module32FirstW(snapshot, ctypes.byref(entry))
        while ok:
            base = ctypes.cast(entry.modBaseAddr, ctypes.c_void_p).value or 0
            result.append((int(base), int(entry.modBaseSize), entry.szModule, Path(entry.szExePath)))
            ok = kernel.Module32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel.CloseHandle(snapshot)
    return result


class GameSession:
    def __init__(self, root: Path, game_executable: Path | None = None,
                 compatibility_path: Path | None = None,
                 selected_pid: int | None = None) -> None:
        self.root = root
        self.runtime = root / "native_runtime"
        self.game_executable = game_executable
        self.selected_pid = int(selected_pid) if selected_pid else None
        self.pid: int | None = None
        self._calibration_thread = None
        self._feature_cache_key = None
        self._feature_cache = {}
        self.active_runtime = self.runtime
        # Set below once the active native bridge is inspected. The batch path
        # is an optional acceleration; older calibrated bridges keep using the
        # single-request protocol.
        self.batch_survey_available = False
        self._survey_lock = threading.Lock()
        self.last_survey_timing = {}
        self._discovery_lock = threading.Lock()
        self._discovery_cache: dict[str, dict[str, Any]] = {}
        self.compatibility = CompatibilityStore(
            compatibility_path or root / "user_data" / "runtime_compatibility.json"
        )
        self.runtime.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def available_processes() -> list[dict[str, Any]]:
        return [
            {"pid": pid, "path": str(path)}
            for pid, path in _process_paths()
        ]

    def _locate_unchecked(self) -> tuple[int, Path]:
        if self.selected_pid is None:
            raise RuntimeError("请先在设置中选择游戏进程（PID），避免连接到错误的游戏实例")
        if self.pid == self.selected_pid:
            path = _selected_path(self.pid)
            if path is None or (self.game_executable and path.resolve() != self.game_executable.resolve()):
                raise RuntimeError("所选游戏进程已退出或路径不匹配；请刷新进程列表并重新选择")
            return self.pid, path
        candidates = _process_paths()
        candidates = [(pid, path) for pid, path in candidates if pid == self.selected_pid]
        if self.game_executable:
            target = self.game_executable.resolve()
            candidates = [(pid, path) for pid, path in candidates if path.resolve() == target]
        if not candidates:
            raise RuntimeError("所选游戏进程已退出或路径不匹配；请刷新进程列表并重新选择")
        if len(candidates) != 1:
            raise RuntimeError("所选 PID 对应多个游戏实例，请刷新进程列表后重试")
        return candidates[0]

    def _package_name(self, path: Path) -> str | None:
        digest = _digest(path)
        return SUPPORTED_BUILDS.get(digest) or self.compatibility.package_for(digest)

    def locate(self) -> tuple[int, Path]:
        pid, path = self._locate_unchecked()
        if self._package_name(path) is None:
            raise RuntimeError("当前游戏版本不受支持")
        return pid, path

    def prepare(self) -> int:
        pid, path = self._locate_unchecked()
        digest = _digest(path)
        package_name = SUPPORTED_BUILDS.get(digest) or self.compatibility.package_for(digest)
        if package_name is None:
            raise RuntimeError("当前游戏版本不受支持")
        if not package_name:
            raise RuntimeError("当前游戏版本尚未完成校准")
        package = self.runtime / package_name
        entry = self.compatibility.entry_for(digest) or {}
        features = self.feature_status()
        # A known executable selects a package, not permission to re-enable a
        # failed restore hook. Use the same current-rule/component checks as
        # the UI gate, even when preparing the bridge for an unrelated survey.
        anchors = entry.get("anchors") or {}
        restore_enabled = bool(
            features.get("restore_reload", {}).get("available")
            and entry.get("capabilities", {}).get("restore_reload")
            and all(
                (anchors.get(name) or {}).get("count") == 1
                for name in ("restore_ui_action", "restore_options_prepare", "state_change")
            )
        )
        generation_enabled = bool(
            features.get("survey", {}).get("available")
            and entry.get("capabilities", {}).get(
                "planet_generation", features.get("survey", {}).get("available")
            )
        )
        upload_enabled = bool(
            features.get("upload_status", {}).get("available")
            and entry.get("capabilities", {}).get("upload_status")
        )
        return self._prepare_package(
            pid, package, restore_enabled=restore_enabled,
            generation_enabled=generation_enabled, upload_enabled=upload_enabled,
            executable_path=path, digest=digest,
        )

    def ensure_restore_ready(self) -> None:
        self.require_feature("restore_reload")
        prepared_pid = self.prepare()
        if not self._restore_bridge_ready(self.active_runtime):
            raise RuntimeError("当前游戏组件未装载原生恢复点重载入口；请重新校准游戏版本")
        pid, path = self._locate_unchecked()
        if pid != prepared_pid:
            raise RuntimeError("校验期间游戏进程发生变化，请重新选择游戏进程")
        entry = self.compatibility.entry_for(_digest(path)) or {}
        observed = self._restore_layout_evidence(self.active_runtime)
        if not observed or not self._restore_evidence_matches(entry.get("restore_offsets") or {}, observed):
            raise RuntimeError("当前游戏进程的恢复点布局与已保存的校准结果不一致，请重新校准游戏版本")

    def _current_pid(self) -> int:
        """Resolve the live game PID for every operation and reattach after restart."""
        if self.selected_pid is None:
            self.pid = None
            self.active_runtime = self.runtime
            raise RuntimeError("请先在设置中选择游戏进程（PID）")
        path = _selected_path(self.selected_pid)
        if path is not None and self.game_executable and path.resolve() != self.game_executable.resolve():
            path = None
        if path is not None and self.pid == self.selected_pid:
            return self.selected_pid
        if self.pid is not None:
            self.pid = None
            self.active_runtime = self.runtime
        if path is None:
            raise RuntimeError("所选游戏进程已退出或路径不匹配；请刷新进程列表并重新选择")
        return self.prepare()

    def feature_status(self) -> dict[str, Any]:
        names = ("survey", "full_preview", "upload_status", "restore_reload")
        try:
            _pid, path = self._locate_unchecked()
            stat = path.stat()
            cache_stat = self.compatibility.path.stat() if self.compatibility.path.exists() else None
            components = tuple((str(item), item.stat().st_size, item.stat().st_mtime_ns)
                               for item in sorted(self.runtime.glob("*/surveyor_runtime.dll")))
            key = (_pid, str(path), stat.st_size, stat.st_mtime_ns, cache_stat.st_mtime_ns if cache_stat else 0, components)
            if key == self._feature_cache_key:
                return self._feature_cache
            entry = self.compatibility.entry_for(_digest(path)) or {}
            features = entry.get("features", {}) if entry.get("runtime_verified") else {}
            component = self.runtime / str(entry.get("package", "")) / "surveyor_runtime.dll"
            if features and (not component.is_file() or entry.get("runtime_digest") != _digest(component)):
                features = {}
            self._feature_cache_key = key
        except (RuntimeError, OSError):
            self._feature_cache_key = None
            features = {}
        self._feature_cache = {name: features.get(name, {"available": False, "state": "unverified", "reason": "请启动游戏并执行版本校准"}) for name in names}
        return self._feature_cache

    def require_feature(self, name: str) -> None:
        if self._calibration_thread == threading.get_ident():
            return
        item = self.feature_status().get(name, {})
        if not item.get("available"):
            labels = {"survey": "勘测", "full_preview": "完整信息预览", "upload_status": "上传状态查询", "restore_reload": "恢复点传送"}
            raise RuntimeError(f"{labels.get(name, name)}不可用：{item.get('reason') or '该功能尚未通过版本校准'}")

    def disable_failed_feature(self, name: str, error: Exception) -> None:
        if self._calibration_thread == threading.get_ident():
            return
        try:
            _pid, path = self._locate_unchecked()
            entry = self.compatibility.entry_for(_digest(path))
            if not entry:
                return
            affected = ("survey", "full_preview") if name == "survey" else (name,)
            for feature in affected:
                entry.setdefault("features", {})[feature] = {
                    "available": False, "state": "unavailable",
                    "reason": f"运行时检查失败：{error}；请重新校准游戏版本",
                }
                entry.setdefault("capabilities", {})[feature] = False
            self.compatibility.save_verified(entry, entry.get("runtime_evidence", {}))
        except (RuntimeError, OSError):
            pass
        finally:
            self._feature_cache_key = None

    def _dispatcher_directory(self, pid: int, executable_path: Path, digest: str) -> Path | None:
        modules = _process_modules(pid)
        # A new UI/server object may be created while the bridge is already
        # loaded. Module enumeration is the authoritative guard against a
        # second injection; the patched game-state entry is only a fallback
        # for older bridge filenames.
        loaded = next(
            (
                item for item in modules
                if _is_runtime_module(item[2])
                and item[3].parent.is_dir()
            ),
            None,
        )
        if loaded is not None:
            return loaded[3].parent
        main = next((item for item in modules if item[3].resolve() == executable_path.resolve()), None)
        entry = self.compatibility.entry_for(digest) or {}
        value = ((entry.get("anchors") or {}).get("game_state_update") or {}).get("rva", "")
        try:
            rva = int(str(value), 16)
        except (TypeError, ValueError):
            return None
        if main is None:
            return None
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = kernel.OpenProcess(
            PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_VM_READ, False, int(pid)
        )
        if not handle:
            return None
        code = (ctypes.c_ubyte * 12)()
        read = ctypes.c_size_t()
        try:
            ok = kernel.ReadProcessMemory(
                handle, ctypes.c_void_p(main[0] + int(rva)),
                code, ctypes.sizeof(code), ctypes.byref(read),
            )
        finally:
            kernel.CloseHandle(handle)
        payload = bytes(code[:read.value]) if ok else b""
        if len(payload) != 12 or payload[:2] != b"\x48\xB8" or payload[10:] != b"\xFF\xE0":
            return None
        target = int.from_bytes(payload[2:10], "little")
        owner = next(
            (item for item in modules
             if item[0] <= target < item[0] + item[1]
             and item[2].casefold().startswith("surveyor_runtime_")),
            None,
        )
        return owner[3].parent if owner and owner[3].parent.is_dir() else None

    @staticmethod
    def _restore_layout_evidence(directory: Path) -> dict[str, Any] | None:
        try:
            startup_log = (directory / "nms170268_bridge.log").open("rb")
            with startup_log:
                evidence = startup_log.read(64 * 1024)
        except OSError:
            return None
        matches = re.findall(
            rb"restore layout verified; source=(live-executable-instructions|live-executable-constructor); "
            rb"save_kind_offset=0x([0-9a-fA-F]+); pending_offset=0x([0-9a-fA-F]+)",
            evidence,
        )
        if len(matches) != 1:
            return None
        source, save_kind_raw, pending_raw = matches[0]
        save_kind, pending = int(save_kind_raw, 16), int(pending_raw, 16)
        if (
            save_kind != pending + 4
            or pending <= 0x10000
            or pending >= 0x1000000
            or pending % 4
        ):
            return None
        return {
            "source": source.decode("ascii"),
            "save_kind_offset": save_kind,
            "pending_offset": pending,
        }

    @staticmethod
    def _restore_evidence_matches(expected: dict, observed: dict) -> bool:
        sources = {"constructor": "live-executable-constructor",
                   "verified_instruction_immediates": "live-executable-instructions"}
        return (expected.get("layout") in sources
                and sources[expected["layout"]] == observed.get("source")
                and all(type(expected.get(key)) is int
                        and expected[key] == observed.get(key + "_offset")
                        for key in ("save_kind", "pending")))

    @staticmethod
    def _restore_bridge_ready(directory: Path) -> bool:
        try:
            startup_log = (directory / "nms170268_bridge.log").open("rb")
            with startup_log:
                evidence = startup_log.read(64 * 1024)
        except OSError:
            return False
        return GameSession._restore_layout_evidence(directory) is not None and all(marker in evidence for marker in (
            b"manual restore UI action resolved",
            b"state change probe installed",
            b"game state probe installed",
        ))

    def _prepare_package(self, pid: int, package: Path, *, restore_enabled: bool,
                         generation_enabled: bool = True,
                         upload_enabled: bool = False,
                         executable_path: Path | None = None, digest: str = "",
                         fresh_calibration: bool = False,
                         anchor_resolution: str | None = None) -> int:
        if not fresh_calibration and self.pid == pid and self.active_runtime == package:
            return pid
        source_dll = package / "surveyor_runtime.dll"
        source_loader = package / "surveyor_host.exe"
        if not source_dll.is_file() or not source_loader.is_file():
            raise FileNotFoundError("勘测组件不完整")
        binary = source_dll.read_bytes()
        if (generation_enabled and b"planet positions generator resolved" not in binary or
                b"runtime mutation disabled at compile time" in binary):
            raise RuntimeError("勘测组件构建时未启用游戏运行时调用")
        if executable_path is not None and digest:
            if fresh_calibration:
                modules = _process_modules(pid)
                if not modules or not any(
                    module_path.resolve() == executable_path.resolve()
                    for _base, _size, _name, module_path in modules
                ):
                    raise RuntimeError("无法枚举所选游戏进程的模块，已取消本轮校准以避免重复装载组件")
            dispatcher = self._dispatcher_directory(pid, executable_path, digest)
            if dispatcher is not None:
                if fresh_calibration:
                    raise RuntimeError(
                        "当前游戏进程已经装载勘测组件；为确保重新解析入口且不重复安装 hook，"
                        "请完全退出并重新启动游戏后再校准"
                    )
                loaded = next((path for _base, _size, name, path in _process_modules(pid)
                               if _is_runtime_module(name)), None)
                if loaded is not None and _digest(loaded) != _digest(source_dll):
                    raise RuntimeError("游戏中已加载旧版勘测组件，请重启游戏后再试")
                self.batch_survey_available = (
                    b"survey-native-bridge.batch-v1" in
                    (loaded.read_bytes() if loaded is not None else binary)
                )
                generation_marker = dispatcher / "nms170671_planet_positions.enable"
                if generation_enabled:
                    generation_marker.write_text("read-only-survey\n", encoding="ascii")
                else:
                    generation_marker.unlink(missing_ok=True)
                discovery_marker = dispatcher / "nms170671_discovery.enable"
                if upload_enabled:
                    discovery_marker.write_text("online-system-status\n", encoding="ascii")
                else:
                    discovery_marker.unlink(missing_ok=True)
                # Coordinate jumps now reuse the scanner-validated planet-size
                # radius mapping and do not call the game's positioning raycast.
                # Do not install this unrelated hook into the loading path.
                (dispatcher / "nms170671_surface_resolve.enable").unlink(missing_ok=True)
                restore_marker = dispatcher / "nms170671_restore_reload.enable"
                player_state_marker = dispatcher / "nms170671_player_state_load_probe.enable"
                spawn_state_marker = dispatcher / "nms170671_spawn_state_consumer_probe.enable"
                if restore_enabled:
                    restore_marker.write_text("restore-point-only\n", encoding="ascii")
                else:
                    restore_marker.unlink(missing_ok=True)
                player_state_marker.unlink(missing_ok=True)
                spawn_state_marker.unlink(missing_ok=True)
                self.pid = pid
                self.active_runtime = dispatcher
                return pid

        resolution_path = package / "entry_resolution.txt"
        if anchor_resolution is not None:
            temporary_resolution = package / "entry_resolution.tmp"
            temporary_resolution.write_text(anchor_resolution, encoding="ascii")
            temporary_resolution.replace(resolution_path)
        elif executable_path is not None and digest and not resolution_path.is_file():
            raise RuntimeError(
                "缺少当前版本的入口锚点解析表；请重新校准游戏版本后再准备勘测组件"
            )

        # LoadLibraryW is unreliable for the injected bridge when its on-disk
        # path contains non-ASCII project-directory components.  Keep the
        # immutable packaged binaries in the application tree, but stage the
        # live bridge, markers, IPC files and log in a short per-profile ASCII
        # path.  The loaded module is also how a later GameSession discovers
        # and reuses the active dispatcher after a UI restart.
        source_package = package
        stage_root = Path(tempfile.gettempdir()) / "StellarryGNATSurveyorRuntime"
        package = stage_root / re.sub(r"[^A-Za-z0-9_.-]", "_", source_package.name)
        package.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source_dll, package / "surveyor_runtime.dll")
        shutil.copy2(source_loader, package / "surveyor_host.exe")
        if resolution_path.is_file():
            shutil.copy2(resolution_path, package / "entry_resolution.txt")
        elif executable_path is not None and digest:
            raise RuntimeError("入口锚点解析表未能写入运行时目录")

        # Requests belong to one injected game process.  Never replay a
        # previous process's online work after a crash or normal restart.
        for directory_name in ("discovery_requests", "discovery_responses"):
            directory = package / directory_name
            if directory.is_dir():
                for stale_request in directory.glob("*.json"):
                    stale_request.unlink(missing_ok=True)

        for stale in package.glob("surveyor_runtime_*_*.dll"):
            try:
                stale.unlink()
            except OSError:
                pass
        marker = package / "nms170671_planet_positions.enable"
        if generation_enabled:
            marker.write_text("read-only-survey\n", encoding="ascii")
        else:
            marker.unlink(missing_ok=True)
        discovery_marker = package / "nms170671_discovery.enable"
        if upload_enabled:
            discovery_marker.write_text("online-system-status\n", encoding="ascii")
        else:
            discovery_marker.unlink(missing_ok=True)
        # The single-stage restore jump supplies a scanner-derived near-surface
        # position.  Keeping the old marker would install an unused hook in a
        # load-critical game function.
        (package / "nms170671_surface_resolve.enable").unlink(missing_ok=True)
        restore_marker = package / "nms170671_restore_reload.enable"
        player_state_marker = package / "nms170671_player_state_load_probe.enable"
        spawn_state_marker = package / "nms170671_spawn_state_consumer_probe.enable"
        if restore_enabled:
            restore_marker.write_text("restore-point-only\n", encoding="ascii")
        else:
            restore_marker.unlink(missing_ok=True)
        player_state_marker.unlink(missing_ok=True)
        spawn_state_marker.unlink(missing_ok=True)
        source = package / "surveyor_runtime.dll"
        loader = package / "surveyor_host.exe"
        loaded = package / f"surveyor_runtime_{pid}_{time.time_ns()}.dll"
        shutil.copy2(source, loaded)
        bridge_log = package / "nms170268_bridge.log"
        bridge_log.unlink(missing_ok=True)
        startup = subprocess.STARTUPINFO()
        startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        completed = subprocess.run(
            [str(loader), "--pid", str(pid), "--dll", str(loaded)],
            cwd=package, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=20, startupinfo=startup,
            creationflags=subprocess.CREATE_NO_WINDOW, check=False,
        )
        if completed.returncode:
            if _loader_access_denied(completed):
                _run_loader_elevated(loader, pid, loaded, package)
            else:
                raise RuntimeError(
                    "游戏组件加载失败：" + (completed.stdout + completed.stderr).strip()
                )
        deadline = time.monotonic() + 20.0
        while time.monotonic() < deadline:
            try:
                log_text = bridge_log.read_text(encoding="utf-8", errors="replace")
            except FileNotFoundError:
                log_text = ""
            if generation_enabled and "planet positions generator resolved" in log_text:
                break
            if generation_enabled and "planet positions generator disabled" in log_text:
                raise RuntimeError("游戏组件未能解析当前版本的星球生成函数")
            if not generation_enabled and restore_enabled and self._restore_bridge_ready(package):
                break
            if not generation_enabled and restore_enabled and (
                "manual restore disabled:" in log_text
                or "manual restore UI action resolver failed:" in log_text
            ):
                raise RuntimeError("恢复点传送入口未能从当前游戏版本独立解析")
            if "runtime mutation disabled at compile time" in log_text:
                raise RuntimeError("勘测组件构建时未启用游戏运行时调用")
            time.sleep(0.05)
        else:
            raise TimeoutError("游戏组件加载后未能及时进入可用状态")
        self.pid = pid
        self.active_runtime = package
        self.batch_survey_available = (
            b"survey-native-bridge.batch-v1" in binary
        )
        return pid

    @staticmethod
    def _stable_positions(result: dict[str, Any]) -> list[dict[str, Any]]:
        fields = (
            "slot", "planet_size", "x", "y", "z", "record_hex",
            "array_20_count", "array_20_hex", "array_10_count", "array_10_hex",
        )
        return [{name: item.get(name) for name in fields} for item in result.get("positions", [])]

    def calibrate_current_version(self) -> dict[str, Any]:
        self._calibration_thread = threading.get_ident()
        try:
            return self._calibrate_current_version()
        finally:
            self._calibration_thread = None

    def _calibrate_current_version(self) -> dict[str, Any]:
        with self._survey_lock:
            pid, path = self._locate_unchecked()
            advance(8)
            digest = _digest(path)
            advance(12)
            known_package = SUPPORTED_BUILDS.get(digest)
            self._feature_cache_key = None
            inspection = inspect_executable(path)
            advance(73)
            native_anchor_resolution = inspection.pop(
                "native_anchor_resolution", ""
            )
            package_name = known_package or str(inspection["package"])
            package = self.runtime / package_name
            if not package.is_dir():
                raise RuntimeError("缺少与检测结果匹配的运行时校准组件")
            component_digest = _digest(package / "surveyor_runtime.dll")
            inspection["runtime_digest"] = component_digest
            calibration_id = uuid.uuid4().hex
            calibration_started_ns = time.time_ns()
            evidence: dict[str, Any] = {
                "calibration_id": calibration_id,
                "selected_pid": pid,
                "executable_sha256": digest,
                "runtime_component_sha256": component_digest,
                "started_at_ns": calibration_started_ns,
                "planet_abi_verified": False,
                "feature_runs": {},
            }
            features = inspection["features"]
            try:
                self._prepare_package(
                    pid, package,
                    restore_enabled=bool(inspection["capabilities"]["restore_reload"]),
                    generation_enabled=bool(inspection["capabilities"]["planet_generation"]),
                    upload_enabled=bool(
                        features.get("upload_status", {}).get("available")
                    ),
                    executable_path=path, digest=digest,
                    fresh_calibration=True,
                    anchor_resolution=native_anchor_resolution,
                )
            except (OSError, RuntimeError) as error:
                for item in features.values():
                    if item["available"]:
                        item.update(available=False, state="unverified",
                                    reason=f"运行时检查未执行，组件准备失败：{error}")
                for capability in inspection.get("capabilities", {}):
                    inspection["capabilities"][capability] = False
                for name, item in features.items():
                    evidence["feature_runs"][name] = {
                        "status": "unverified",
                        "reason": item.get("reason", "运行时组件准备失败"),
                    }
                return {
                    **inspection, "status": "preparation_failed",
                    "calibration_id": calibration_id, "selected_pid": pid,
                    "evidence": evidence,
                }

            self._assert_calibration_target(pid, path, digest)
            evidence["runtime_log_sha256"] = ""
            evidence["runtime_log_mtime_ns"] = 0
            log_path = self.active_runtime / "nms170268_bridge.log"
            advance(80)
            if inspection["capabilities"]["planet_generation"]:
                try:
                    evidence.update(self._verify_generation_calibration())
                    evidence["feature_runs"]["survey"] = {"status": "verified"}
                    evidence["feature_runs"]["full_preview"] = {"status": "pending"}
                    for name in ("survey", "full_preview"):
                        for field in features[name].get("layout_fields", []):
                            field["status"] = "runtime_output_contract_passed"
                        features[name]["layout_contract"] = {
                            "status": "runtime_output_contract_passed",
                            "validated_with": "two deterministic native generation responses",
                            "limitations": (
                                "验证了固定布局下的输出结构与关联约束；"
                                "这些成员偏移不是从 EXE 指令逐项反汇编提取的"
                            ),
                        }
                except Exception as error:
                    inspection["capabilities"]["planet_generation"] = False
                    evidence["planet_abi_error"] = str(error)
                    for name in ("survey", "full_preview"):
                        evidence["feature_runs"][name] = {
                            "status": "failed", "reason": str(error),
                        }
                    for name in ("survey", "full_preview"):
                        for field in features[name].get("layout_fields", []):
                            field["status"] = "runtime_output_contract_failed"
                        features[name].update(
                            available=False, reason=str(error),
                            layout_contract={
                                "status": "runtime_output_contract_failed",
                                "validated_with": "two deterministic native generation responses",
                            },
                        )
            else:
                for name in ("survey", "full_preview"):
                    features[name].update(
                        available=False,
                        reason="本轮 EXE 入口检查未通过星球生成所需签名",
                    )
                    evidence["feature_runs"][name] = {
                        "status": "failed",
                        "reason": features[name]["reason"],
                    }
            try:
                log_bytes = log_path.read_bytes()
                log = log_bytes.decode("utf-8", errors="replace")
                evidence["runtime_log_sha256"] = hashlib.sha256(log_bytes).hexdigest()
                evidence["runtime_log_mtime_ns"] = log_path.stat().st_mtime_ns
            except OSError:
                log = ""
            advance(87)
            if features["restore_reload"]["available"]:
                restore_layout = self._restore_layout_evidence(self.active_runtime)
                if restore_layout is None or not self._restore_bridge_ready(self.active_runtime):
                    features["restore_reload"].update(
                        available=False,
                        reason="恢复点布局未通过当前游戏运行时独立校准",
                    )
                    evidence["feature_runs"]["restore_reload"] = {
                        "status": "failed", "reason": features["restore_reload"]["reason"],
                    }
                elif not self._restore_evidence_matches(inspection.get("restore_offsets", {}), restore_layout):
                    features["restore_reload"].update(
                        available=False, reason="游戏文件与运行时报告的恢复点布局不一致",
                    )
                    evidence["feature_runs"]["restore_reload"] = {
                        "status": "failed", "reason": features["restore_reload"]["reason"],
                    }
                else:
                    evidence["restore_layout"] = restore_layout
                    evidence["feature_runs"]["restore_reload"] = {"status": "verified"}
            if features["upload_status"]["available"] and "Discovery UI record status resolved" not in log:
                features["upload_status"].update(available=False, reason="本轮运行时日志未证明上传状态入口已解析")
                evidence["feature_runs"]["upload_status"] = {
                    "status": "failed", "reason": features["upload_status"]["reason"],
                }
            if features["upload_status"]["available"]:
                try:
                    status = self._request_upload_status("0092FC199985", 0, force_fresh=True, timeout=5.0)
                    if status.get("evidence") != "NATIVE_DISCOVERY_UI_RECORD":
                        raise RuntimeError("上传状态未返回有效的游戏发现记录响应")
                    evidence["upload_query_verified"] = True
                    evidence["feature_runs"]["upload_status"] = {"status": "verified"}
                except Exception as error:
                    features["upload_status"].update(available=False, reason=str(error))
                    evidence["feature_runs"]["upload_status"] = {
                        "status": "failed", "reason": str(error),
                    }
            advance(93)
            if features["full_preview"]["available"]:
                try:
                    full = self._survey_system_locked("1092FC199985", 0, 60.0, None,
                        appearance_preview_diagnostic=True, object_preview_diagnostic=True)
                    self._validate_calibration_result(full)
                    evidence["full_preview_verified"] = True
                    evidence["feature_runs"]["full_preview"] = {"status": "verified"}
                except Exception as error:
                    features["full_preview"].update(available=False, reason=str(error))
                    evidence["feature_runs"]["full_preview"] = {
                        "status": "failed", "reason": str(error),
                    }
            for name, item in features.items():
                evidence["feature_runs"].setdefault(name, {
                    "status": "unavailable",
                    "reason": item.get("reason", "该功能未通过本轮检查"),
                })
            self._assert_calibration_target(pid, path, digest)
            try:
                final_log = log_path.read_bytes()
                evidence["runtime_log_sha256"] = hashlib.sha256(final_log).hexdigest()
                evidence["runtime_log_mtime_ns"] = log_path.stat().st_mtime_ns
            except OSError:
                evidence["runtime_log_sha256"] = ""
                evidence["runtime_log_mtime_ns"] = 0
            if evidence["runtime_log_mtime_ns"] < calibration_started_ns:
                raise RuntimeError("运行时日志时间早于本轮校准，拒绝接受历史日志作为证据")
            for name, item in features.items():
                item["state"] = "verified" if item["available"] else "unavailable"
                item["calibration_id"] = calibration_id
                item["calibration_status"] = evidence["feature_runs"][name]["status"]
                inspection["capabilities"][name] = item["available"]
            advance(98)
            self.compatibility.save_verified(inspection, evidence)
            return {
                "status": "calibrated",
                "calibration_id": calibration_id,
                "selected_pid": pid,
                "sha256": digest,
                "product_version": inspection["product_version"],
                "steam_build_id": inspection.get("steam_build_id", ""),
                "version_label": inspection.get("version_label", ""),
                "profile": inspection["profile"],
                "capabilities": inspection["capabilities"],
                "features": inspection.get("features", {}),
                "anchors": inspection["anchors"],
                "feature_anchors": inspection.get("feature_anchors", {}),
                "restore_offsets": inspection.get("restore_offsets", {}),
                "evidence": evidence,
            }

    def _assert_calibration_target(self, expected_pid: int, expected_path: Path,
                                   expected_digest: str) -> None:
        current_pid, current_path = self._locate_unchecked()
        if current_pid != expected_pid or current_path.resolve() != expected_path.resolve():
            raise RuntimeError("校准期间所选游戏进程或 EXE 路径发生变化，本轮结果已作废")
        if _digest(current_path) != expected_digest:
            raise RuntimeError("校准期间游戏 EXE 内容发生变化，本轮结果已作废")

    def _verify_generation_calibration(self) -> dict[str, Any]:
        first = self._survey_system_locked("1092FC199985", 0, 15.0, None)
        second = self._survey_system_locked("1092FC199985", 0, 15.0, None)
        self._validate_calibration_result(first)
        self._validate_calibration_result(second)
        first_positions = self._stable_positions(first)
        second_positions = self._stable_positions(second)
        if first_positions != second_positions:
            raise RuntimeError("两次游戏运行时结果不一致；基础生成校准未通过")
        if not first_positions:
            raise RuntimeError("游戏运行时没有返回可验证的星球；基础生成校准未通过")
        return {
            "deterministic_runs": 2,
            "portal": "1092FC199985",
            "galaxy_index": 0,
            "planet_count": len(first_positions),
            "planet_abi_verified": True,
            "descriptor_schema_verified": True,
            "descriptor_runtime_calls_observed": any(
                bool(item.get("descriptor_calls"))
                for item in first.get("positions", [])
            ),
            "water_selection_schema_verified": True,
        }

    @staticmethod
    def _validate_calibration_result(result: dict[str, Any]) -> None:
        if int(result.get("schema_version", 0)) < 3:
            raise RuntimeError("运行时 ABI 校验失败：返回结构版本低于 3")
        positions = result.get("positions")
        if result.get("system_sun_count") not in (1, 2, 3):
            raise RuntimeError("运行时 ABI 校验失败：原生恒星数量不在 1..3 范围内")
        if result.get("system_sun_count_status") != "CURRENT_GAME_NATIVE_BASE_SELECTION":
            raise RuntimeError("运行时 ABI 校验失败：恒星数量并非来自当前游戏原生基础选择")
        if result.get("system_sun_count_runtime_final") not in (1, 2, 3):
            raise RuntimeError("运行时 ABI 校验失败：上下文恒星数量不在 1..3 范围内")
        if result.get("system_sun_count_runtime_status") != "CURRENT_GAME_NATIVE_CONTEXT_RESULT":
            raise RuntimeError("运行时 ABI 校验失败：缺少原生上下文恒星数量")
        if not isinstance(result.get("system_sun_count_context_override"), bool):
            raise RuntimeError("运行时 ABI 校验失败：缺少恒星数量上下文覆盖标记")
        if not isinstance(positions, list) or not 1 <= len(positions) <= 16:
            raise RuntimeError("运行时 ABI 校验失败：星球数量不合法")
        GameSession._validate_generation_batches(result, positions)
        descriptor_arrays = 0
        for index, item in enumerate(positions):
            if not isinstance(item, dict):
                raise RuntimeError(f"运行时 ABI 校验失败：星球 {index} 不是有效记录")
            validate_record_layout(item)
            if not isinstance(item.get("runtime_semantic_available"), bool):
                raise RuntimeError(f"运行时 ABI 校验失败：星球 {index} 缺少语义可用标记")
            calls = item.get("descriptor_calls")
            if not isinstance(calls, list):
                raise RuntimeError(f"运行时 ABI 校验失败：星球 {index} 缺少 Descriptor 调用数组")
            descriptor_arrays += 1
            for call in calls:
                if not isinstance(call, dict) or not isinstance(call.get("tokens_hex"), str):
                    raise RuntimeError(f"运行时 ABI 校验失败：星球 {index} 的 Descriptor 记录不完整")
            water_available = item.get("water_selection_available")
            if not isinstance(water_available, bool):
                raise RuntimeError(f"运行时 ABI 校验失败：星球 {index} 缺少水体选择状态")
            if water_available:
                if not isinstance(item.get("water_candidate_count"), int):
                    raise RuntimeError(f"运行时 ABI 校验失败：星球 {index} 的水体候选数无效")
                if not isinstance(item.get("water_selected_index"), int):
                    raise RuntimeError(f"运行时 ABI 校验失败：星球 {index} 的水体选择索引无效")
                record = item.get("water_selected_record_hex")
                if not isinstance(record, str) or len(record) != 0x80 * 2:
                    raise RuntimeError(f"运行时 ABI 校验失败：星球 {index} 的水体记录不完整")
        if descriptor_arrays != len(positions):
            raise RuntimeError("运行时 ABI 校验失败：Descriptor 覆盖不完整")

    @staticmethod
    def _validate_generation_batches(
        result: dict[str, Any], positions: list[dict[str, Any]],
    ) -> None:
        ordinary = result.get("planet_count")
        prime = result.get("prime_planet_count")
        if (
            not isinstance(ordinary, int) or isinstance(ordinary, bool)
            or not isinstance(prime, int) or isinstance(prime, bool)
            or ordinary < 0 or prime < 0 or ordinary + prime != len(positions)
        ):
            raise RuntimeError("运行时 ABI 校验失败：两生成批次计数与天体数不一致")
        parent_available = False
        for index, item in enumerate(positions):
            expected_prime = index >= ordinary
            partial = item.get("runtime_stage") == "CATEGORY_REJECTED"
            if item.get("slot") != index:
                raise RuntimeError(f"运行时 ABI 校验失败：天体 {index} 槽位顺序异常")
            if item.get("is_prime") is not expected_prime:
                raise RuntimeError(f"运行时 ABI 校验失败：天体 {index} Prime 批次位异常")
            if not partial and item.get("generation_prime") is not expected_prime:
                raise RuntimeError(f"运行时 ABI 校验失败：天体 {index} 生成上下文 Prime 位异常")
            size = item.get("planet_size")
            if not isinstance(size, int) or isinstance(size, bool) or not 0 <= size <= 4:
                raise RuntimeError(f"运行时 ABI 校验失败：天体 {index} 体型无效")
            if index in (0, ordinary):
                parent_available = False
            if size == 3 and not parent_available:
                raise RuntimeError(f"运行时 ABI 校验失败：卫星 {index} 没有同批次父天体")
            if size != 3:
                parent_available = True
            if not partial and item.get("grass_palette_available") is not True:
                raise RuntimeError(f"运行时 ABI 校验失败：天体 {index} 缺少 Grass 原生写入")
            if not partial and item.get("grass_alt_palette_available") is not True:
                raise RuntimeError(f"运行时 ABI 校验失败：天体 {index} 缺少 GrassAlt 原生写入")

    def _finish_survey_result(
        self, portal: str, result: dict[str, Any],
        execution_plan: dict[str, Any] | None,
        diagnostic_capture: bool = False,
        appearance_preview_diagnostic: bool = False,
        object_preview_diagnostic: bool = False,
    ) -> dict[str, Any]:
        if result.get("error"):
            if result.get("error") == "INVALID_REQUEST":
                raise RuntimeError("游戏拒绝了无效的勘测请求")
            raise RuntimeError(f"游戏未能生成坐标 {portal} 的完整信息")
        if result.get("portal") != portal:
            raise RuntimeError("游戏返回的坐标与请求不一致")
        if int(result.get("schema_version", 0)) < 3:
            raise RuntimeError("游戏返回的数据结构版本过旧")
        positions = result.get("positions")
        if not isinstance(positions, list) or not positions:
            raise RuntimeError("游戏没有返回有效星球信息")
        self._validate_generation_batches(result, positions)
        if execution_plan is not None:
            if result.get("execution_plan_sha256") != execution_plan.get("sha256"):
                raise RuntimeError("游戏返回的分阶段计划与当前筛选计划不一致")
        for item in positions:
            if item.get("runtime_stage") == "SCORE_REJECTED":
                if (not execution_plan or not execution_plan.get("survey_bounds_v1")
                        or item.get("full_detail_generated") is not False):
                    raise RuntimeError("游戏返回的评分早退状态无效")
                continue
            if item.get("runtime_stage") == "CATEGORY_REJECTED":
                if item.get("full_detail_generated") is not False:
                    raise RuntimeError("游戏返回的类别早退状态无效")
                continue
            record = item.get("record_hex", "")
            array_20 = item.get("array_20_hex", "")
            array_10 = item.get("array_10_hex", "")
            if not isinstance(record, str) or len(record) != 0x170 * 2:
                raise RuntimeError("游戏返回的星球固定数据不完整")
            if record[0x100 * 2:0x120 * 2] != "0" * (0x20 * 2):
                raise RuntimeError("游戏返回的星球固定数据仍含临时引用")
            if (not isinstance(array_20, str) or
                    len(array_20) != int(item.get("array_20_count", -1)) * 0x20 * 2):
                raise RuntimeError("游戏返回的第一组星球数据不完整")
            if (not isinstance(array_10, str) or
                    len(array_10) != int(item.get("array_10_count", -1)) * 0x10 * 2):
                raise RuntimeError("游戏返回的第二组星球数据不完整")
        gates = () if (
            appearance_preview_diagnostic or object_preview_diagnostic or
            diagnostic_capture
        ) else ((execution_plan or {}).get("pre_score_gates", ()))
        return enrich_runtime_result(result, early_gates=gates)

    def survey_system(self, system_portal: str, galaxy_index: int, timeout: float = 10.0,
                      cancel: threading.Event | None = None,
                      diagnostic_capture: bool = False,
                      execution_plan: dict[str, Any] | None = None,
                      appearance_preview_diagnostic: bool = False,
                      object_preview_diagnostic: bool = False,
                      include_appearance: bool = False) -> dict[str, Any]:
        self.require_feature("full_preview" if include_appearance else "survey")
        with self._survey_lock:
            try:
                return self._survey_system_locked(
                    system_portal, galaxy_index, timeout, cancel, diagnostic_capture,
                    execution_plan,
                    appearance_preview_diagnostic or include_appearance,
                    object_preview_diagnostic or include_appearance,
                )
            except (RuntimeError, TimeoutError) as error:
                self.disable_failed_feature("full_preview" if include_appearance else "survey", error)
                raise

    def survey_systems(
        self, system_portals: list[str], galaxy_index: int,
        timeout: float | None = None,
        cancel: threading.Event | None = None,
        execution_plan: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        try:
            return self._survey_systems_locked(
                system_portals, galaxy_index, timeout, cancel, execution_plan,
            )
        except (RuntimeError, TimeoutError) as error:
            self.disable_failed_feature("survey", error)
            raise

    def _survey_systems_locked(
        self, system_portals: list[str], galaxy_index: int,
        timeout: float | None = None,
        cancel: threading.Event | None = None,
        execution_plan: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Query several systems in one native game-thread batch.

        The native runtime processes items serially on the game-state thread
        with a per-frame work budget. Results stay in request order, and every
        response still passes the same ABI and plan validation as a single
        query. Callers must fall back to :meth:`survey_system` when
        ``batch_survey_available`` is false.
        """
        systems = list(system_portals)
        if not systems:
            return []
        if not self.batch_survey_available:
            raise NotImplementedError("当前游戏组件不支持批量勘测协议")
        self.require_feature("survey")
        normalized: list[str] = []
        for system_portal in systems:
            portal = "1" + str(system_portal).upper()[1:]
            if not PORTAL_RE.fullmatch(portal):
                raise ValueError("无效的传送门地址")
            normalized.append(portal)
        if execution_plan is not None:
            if execution_plan.get("schema") != "stellarry-gnat-runtime-stage-plan-v1":
                raise ValueError("运行时分阶段计划格式无效")
        with self._survey_lock:
            self._current_pid()
            request = self.active_runtime / "generate_planet_positions_batch_request.json"
            response = self.active_runtime / "generate_planet_positions_batch_response.json"
            request.unlink(missing_ok=True)
            response.unlink(missing_ok=True)
            batch_id = uuid.uuid4().hex
            payload: dict[str, Any] = {
                "schema_version": 1, "batch_id": batch_id,
                "galaxy_index": int(galaxy_index), "portals": normalized,
                "diagnostic_capture": False,
                "appearance_preview_diagnostic": False,
                "object_preview_diagnostic": False,
            }
            if execution_plan is not None:
                payload["execution_plan"] = execution_plan
            encoded = (
                _fast_json.dumps(payload) if _fast_json is not None
                else json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            )
            temporary = request.with_suffix(".json.tmp")
            temporary.write_bytes(encoded)
            temporary.replace(request)
            if timeout is None:
                timeout = max(10.0, 2.0 + 0.35 * len(systems))
            sent = time.perf_counter()
            deadline = time.monotonic() + float(timeout)
            while time.monotonic() < deadline:
                if cancel is not None and cancel.is_set():
                    # The native side may already own the batch. Leave the
                    # request for release_survey_dispatch to clear safely.
                    raise InterruptedError("勘测已停止")
                if not request.exists() and response.is_file():
                    received = time.perf_counter()
                    result = _read_json(response)
                    response.unlink(missing_ok=True)
                    if result.get("error") == "INVALID_REQUEST":
                        raise RuntimeError("游戏拒绝了无效的勘测请求")
                    if result.get("batch") is not True or result.get("batch_id") != batch_id:
                        raise RuntimeError("游戏返回的批量勘测结果与请求不一致")
                    items = result.get("responses")
                    if not isinstance(items, list) or len(items) != len(normalized):
                        raise RuntimeError("游戏返回的批量勘测结果数量不完整")
                    enriched = [
                        self._finish_survey_result(
                            portal, item, execution_plan,
                            diagnostic_capture=False,
                            appearance_preview_diagnostic=False,
                            object_preview_diagnostic=False,
                        )
                        for portal, item in zip(normalized, items)
                    ]
                    self.last_survey_timing = {
                        "wait": received - sent,
                        "decode": time.perf_counter() - received,
                    }
                    return enriched
                elapsed = time.perf_counter() - sent
                time.sleep(0.0005 if elapsed < 0.2 else 0.005)
            request.unlink(missing_ok=True)
            raise TimeoutError("游戏没有及时返回结果")

    def request_system_upload_status(self, system_portal: str, galaxy_index: int) -> dict[str, Any]:
        return self._request_upload_status("0" + str(system_portal).upper()[1:], galaxy_index)

    def request_planet_upload_status(
        self, portal: str, galaxy_index: int, generation: dict[str, Any],
        *, force_fresh: bool = False, timeout: float = 0.0,
    ) -> dict[str, Any]:
        return self._request_upload_status(
            portal, galaxy_index, generation, force_fresh=force_fresh, timeout=timeout,
        )

    def _request_upload_status(
        self, portal: str, galaxy_index: int, generation: dict[str, Any] | None = None,
        *, force_fresh: bool = False, timeout: float = 0.0,
    ) -> dict[str, Any]:
        self.require_feature("upload_status")
        portal = str(portal).upper()
        galaxy_index = int(galaxy_index)
        if not PORTAL_RE.fullmatch(portal) or int(portal[0], 16) > 6 or not 0 <= galaxy_index <= 255:
            raise ValueError("无效的发现记录坐标")
        self._current_pid()
        requests = self.active_runtime / "discovery_requests"
        responses = self.active_runtime / "discovery_responses"
        requests.mkdir(parents=True, exist_ok=True)
        responses.mkdir(parents=True, exist_ok=True)
        key = f"{galaxy_index:03d}_{portal}"
        request, response = requests / f"{key}.json", responses / f"{key}.json"
        pending = {"schema_version": 2, "system_portal": portal,
                   "galaxy_index": galaxy_index, "status": "PENDING_OR_UNAVAILABLE",
                   "query_state": "PENDING"}
        generation = generation or {}
        if portal[0] != "0" and not all(name in generation for name in (
            "input_planet_seed", "input_discovery_variant", "input_planet_class",
        )):
            return {**pending, "query_state": "KEY_UNAVAILABLE"}
        with self._discovery_lock:
            if response.is_file():
                try:
                    value = verified_result(_read_json(response))
                    if value.get("system_portal") == portal and value.get("galaxy_index") == galaxy_index:
                        self._discovery_cache[key] = value
                except (OSError, ValueError):
                    pass
            cached = self._discovery_cache.get(key)
            if not force_fresh and cached and cached.get("schema_version") == 2:
                return dict(cached)
            if not request.exists() or force_fresh:
                if sum(1 for _ in requests.glob("*.json")) >= MAX_DISCOVERY_REQUEST_FILES and not request.exists():
                    return {**pending, "query_state": "QUEUE_LIMIT"}
                request_id = str(time.time_ns())
                payload = {**pending, "request_id": request_id, "requested_at_ns": time.time_ns()}
                if portal[0] != "0":
                    payload.update(planet_seed=str(generation["input_planet_seed"]),
                                   planet_variant=int(generation["input_discovery_variant"]),
                                   planet_class=int(generation["input_planet_class"]))
                temporary = request.with_suffix(".json.tmp")
                temporary.write_text(json.dumps(payload), encoding="utf-8")
                temporary.replace(request)
            else:
                request_id = str(_read_json(request).get("request_id", ""))
        deadline = time.monotonic() + timeout
        while timeout > 0 and time.monotonic() < deadline:
            with self._discovery_lock:
                if response.is_file():
                    try:
                        incoming = verified_result(_read_json(response))
                        if incoming.get("system_portal") == portal and incoming.get("galaxy_index") == galaxy_index:
                            self._discovery_cache[key] = incoming
                    except (OSError, ValueError):
                        pass
                value = self._discovery_cache.get(key, {})
                if value.get("request_id") == request_id:
                    return dict(value)
            time.sleep(0.05)
        return {**pending, "request_id": request_id,
                "query_state": "TIMEOUT" if timeout > 0 else "PENDING"}

    def poll_system_upload_statuses(self) -> list[dict[str, Any]]:
        responses = self.active_runtime / "discovery_responses"
        if not responses.is_dir():
            return []
        completed = []
        with self._discovery_lock:
            for path in list(responses.glob("*.json")):
                try:
                    value = verified_result(_read_json(path))
                    portal, galaxy = str(value.get("system_portal", "")), int(value.get("galaxy_index", -1))
                    if not PORTAL_RE.fullmatch(portal) or not 0 <= galaxy <= 255:
                        continue
                    self._discovery_cache[f"{galaxy:03d}_{portal}"] = value
                    while len(self._discovery_cache) > 4096:
                        self._discovery_cache.pop(next(iter(self._discovery_cache)))
                    completed.append(value)
                    path.unlink(missing_ok=True)
                except (OSError, ValueError):
                    continue
        return completed

    def cached_planet_upload_status(self, portal: str, galaxy_index: int) -> dict[str, Any]:
        with self._discovery_lock:
            return dict(self._discovery_cache.get(f"{galaxy_index:03d}_{portal}", {}))

    def cancel_pending_discovery_requests(self) -> None:
        """Cancel queued IPC work; an already-running native request may finish."""
        requests = self.active_runtime / "discovery_requests"
        if not requests.is_dir():
            return
        with self._discovery_lock:
            for path in requests.glob("*.json"):
                path.unlink(missing_ok=True)

    def resolve_surface_position(
        self, position: tuple[float, float, float],
        planet_center: tuple[float, float, float], timeout: float = 20.0,
    ) -> dict[str, Any]:
        """Ask the live game collision path for a standable surface point."""
        self._current_pid()
        if len(position) != 3 or len(planet_center) != 3:
            raise ValueError("地表解析坐标必须正好包含 X、Y、Z")
        request = self.active_runtime / "resolve_surface_position_request.json"
        response = self.active_runtime / "resolve_surface_position_response.json"
        if request.exists():
            request.unlink(missing_ok=True)
        response.unlink(missing_ok=True)
        payload = {
            "schema_version": 1,
            "operation": "resolve_surface_position_read_only",
            "requested_at_ns": time.time_ns(), "pid": int(self.pid or 0),
            "x": float(position[0]), "y": float(position[1]),
            "z": float(position[2]),
            "center_x": float(planet_center[0]),
            "center_y": float(planet_center[1]),
            "center_z": float(planet_center[2]),
        }
        temporary = request.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(payload), encoding="utf-8")
        temporary.replace(request)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if not request.exists() and response.is_file():
                result = _read_json(response)
                response.unlink(missing_ok=True)
                if result.get("source") != "LIVE_NATIVE_RUNTIME":
                    raise RuntimeError("游戏地表响应缺少原生运行时身份")
                return result
            time.sleep(0.05)
        request.unlink(missing_ok=True)
        raise TimeoutError("游戏未在限定时间内返回地表位置")

    def _survey_system_locked(self, system_portal: str, galaxy_index: int, timeout: float,
                              cancel: threading.Event | None,
                              diagnostic_capture: bool = False,
                              execution_plan: dict[str, Any] | None = None,
                              appearance_preview_diagnostic: bool = False,
                              object_preview_diagnostic: bool = False) -> dict[str, Any]:
        portal = "1" + str(system_portal).upper()[1:]
        if not PORTAL_RE.fullmatch(portal):
            raise ValueError("无效的传送门地址")
        pid = self._current_pid()
        request = self.active_runtime / "generate_planet_positions_request.json"
        response = self.active_runtime / "generate_planet_positions_response.json"
        if request.exists():
            request.unlink()
        response.unlink(missing_ok=True)
        payload = {
            "schema_version": 1, "portal": portal,
            "galaxy_index": int(galaxy_index), "requested_at_ns": time.time_ns(),
            "pid": pid, "read_only": True,
            "diagnostic_capture": bool(diagnostic_capture),
            "appearance_preview_diagnostic": bool(appearance_preview_diagnostic),
            "object_preview_diagnostic": bool(object_preview_diagnostic),
        }
        if execution_plan is not None:
            if execution_plan.get("schema") != "stellarry-gnat-runtime-stage-plan-v1":
                raise ValueError("运行时分阶段计划格式无效")
            payload["execution_plan"] = execution_plan
        temporary = request.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(payload), encoding="utf-8")
        temporary.replace(request)
        sent = time.perf_counter()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if cancel is not None and cancel.is_set():
                request.unlink(missing_ok=True)
                raise InterruptedError("勘测已停止")
            if not request.exists() and response.is_file():
                received = time.perf_counter()
                result = _read_json(response)
                response.unlink(missing_ok=True)
                enriched = self._finish_survey_result(
                    portal, result, execution_plan,
                    diagnostic_capture=diagnostic_capture,
                    appearance_preview_diagnostic=appearance_preview_diagnostic,
                    object_preview_diagnostic=object_preview_diagnostic,
                )
                self.last_survey_timing = {"wait": received - sent, "decode": time.perf_counter() - received}
                return enriched
            # Short waits for normal batches, back off for slow or stalled requests.
            elapsed = time.perf_counter() - sent
            time.sleep(0.0005 if elapsed < 0.2 else (0.002 if elapsed < 0.35 else 0.01))
        request.unlink(missing_ok=True)
        raise TimeoutError("游戏没有及时返回结果")

    def release_survey_dispatch(self, timeout: float = 5.0) -> bool:
        """Wait until the game thread confirms that native survey work is idle."""
        request = self.active_runtime / "survey_release_request.json"
        response = self.active_runtime / "survey_release_response.json"
        request.unlink(missing_ok=True)
        response.unlink(missing_ok=True)
        if self.pid is None or not any(pid == self.pid for pid, _path in _process_paths()):
            return True
        payload = {
            "schema_version": 1,
            "requested_at_ns": time.time_ns(),
            "pid": self.pid,
        }
        temporary = request.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(payload), encoding="utf-8")
        temporary.replace(request)
        deadline = time.monotonic() + max(0.1, float(timeout))
        while time.monotonic() < deadline:
            if response.is_file():
                try:
                    value = _read_json(response)
                except (PermissionError, json.JSONDecodeError):
                    # The game may still hold the response while finishing its write.
                    time.sleep(0.01)
                    continue
                response.unlink(missing_ok=True)
                request.unlink(missing_ok=True)
                return value.get("released") is True and value.get("native_idle") is True
            time.sleep(0.01)
        request.unlink(missing_ok=True)
        response.unlink(missing_ok=True)
        return False

    def request_restore_reload(
        self, portal: str, galaxy_index: int,
        player_position: tuple[float, float, float], timeout: float = 60.0,
    ) -> dict[str, Any]:
        self.require_feature("restore_reload")
        pid = self._current_pid()
        request = self.active_runtime / "reload_restore_request.json"
        response = self.active_runtime / "reload_restore_response.json"
        if request.exists():
            request.unlink(missing_ok=True)
        response.unlink(missing_ok=True)
        request_id = f"{pid}-{time.time_ns()}"
        payload = {
            "schema_version": 1, "load_kind": "restore_point",
            "automatic_save": False, "requested_at_ns": time.time_ns(),
            "pid": pid, "request_id": request_id,
            "address": str(portal).upper(), "reality": int(galaxy_index),
            "player_position": [float(value) for value in player_position],
        }
        temporary = request.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        temporary.replace(request)
        deadline = time.monotonic() + timeout
        request_consumed = False
        while time.monotonic() < deadline:
            if not request.exists():
                request_consumed = True
            if response.exists():
                try:
                    confirmation = _read_json(response)
                finally:
                    response.unlink(missing_ok=True)
                if (confirmation.get("submitted") is True and
                        confirmation.get("load_kind") == "restore_point" and
                        int(confirmation.get("save_kind", -1)) == 1):
                    return {
                        "request_consumed": request_consumed,
                        "load_submitted": True,
                        "native_confirmation": confirmation,
                        **payload,
                    }
                error = RuntimeError("游戏返回了无效的恢复点重载提交回执")
                self.disable_failed_feature("restore_reload", error)
                raise error
            time.sleep(0.1)
        request.unlink(missing_ok=True)
        response.unlink(missing_ok=True)
        self.disable_failed_feature("restore_reload", TimeoutError("恢复点请求未返回确认"))
        if request_consumed:
            raise RestoreReloadTimeout(
                "游戏已接收恢复点请求，但未确认新世界加载完成",
                request_consumed=True,
            )
        raise RestoreReloadTimeout(
            "游戏未及时执行重载恢复点；请求占用已释放",
            request_consumed=False,
        )
