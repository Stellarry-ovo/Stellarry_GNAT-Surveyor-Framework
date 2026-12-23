"""Tauri desktop service and graceful application lifecycle."""
from __future__ import annotations

import ctypes
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
from http.server import ThreadingHTTPServer


def launch_desktop() -> None:
    root = Path(__file__).resolve().parents[2]
    executable = root / "Stellarry_GNAT.exe"
    if not executable.is_file():
        raise RuntimeError("缺少 Tauri 桌面程序，请先运行 tools/build_tauri_desktop.ps1")
    environment = dict(os.environ, STELLARRY_PROJECT_DIR=str(root),
                       STELLARRY_SURVEYOR_PYTHON=sys.executable)
    subprocess.run([str(executable)], cwd=root, env=environment, check=True)


def serve_desktop_service() -> None:
    from .._runtime.protection_runtime import prepare_payload
    prepare_payload()
    from .server_core import State, Handler, ROOT
    from .background import color_scheme

    state = State(ROOT)
    state.desktop_stop_event = stopped = threading.Event()
    if os.environ.get("STELLARRY_TAURI_SMOKE_REPORT"):
        state.agreement.accept(state.agreement.confirmation)
    handler = type("DesktopHandler", (Handler,), {"state": state})
    servers = [ThreadingHTTPServer(("127.0.0.1", 0), handler) for _ in range(2)]
    for index, server in enumerate(servers):
        threading.Thread(target=server.serve_forever, daemon=True,
                         name=f"surveyor-ui-{index}").start()
    readiness = Path(os.environ["STELLARRY_DESKTOP_READY_FILE"])
    temporary = readiness.with_suffix(".tmp")
    temporary.write_text(json.dumps({
        "url": f"http://127.0.0.1:{servers[0].server_address[1]}/?token={state.token}",
        "control_url": f"http://127.0.0.1:{servers[1].server_address[1]}",
        "token": state.token, "pid": os.getpid(), "host": "tauri",
        "theme": color_scheme(state.settings),
    }), encoding="utf-8")
    temporary.replace(readiness)

    def monitor_parent() -> None:
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
        kernel.OpenProcess.restype = ctypes.c_void_p
        kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = kernel.OpenProcess(0x00100000, False, int(os.environ["STELLARRY_DESKTOP_PARENT_PID"]))
        if not handle:
            stopped.set()
            return
        try:
            while not stopped.is_set():
                if kernel.WaitForSingleObject(handle, 500) == 0:
                    stopped.set()
        finally:
            kernel.CloseHandle(handle)

    def monitor_agreement() -> None:
        while not stopped.wait(0.5):
            status = state.agreement.status()
            if not status["accepted"] and not status["remaining_seconds"]:
                stopped.set()

    threading.Thread(target=monitor_parent, daemon=True, name="desktop-parent-monitor").start()
    threading.Thread(target=monitor_agreement, daemon=True, name="agreement-monitor").start()
    try:
        stopped.wait()
    finally:
        try:
            state.close()
        finally:
            for server in servers:
                server.shutdown()
                server.server_close()
            readiness.unlink(missing_ok=True)
