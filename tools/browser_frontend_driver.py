"""Drive the real Stellarry_GNAT web frontend through Edge DevTools Protocol."""

from __future__ import annotations

import json
import socket
import subprocess
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

import websocket


PROJECT = Path(__file__).resolve().parents[1]
EDGE = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
        server.bind(("127.0.0.1", 0))
        return int(server.getsockname()[1])


class DevToolsPage:
    def __init__(self, port: int) -> None:
        self.port = port
        self._next_id = 0
        self._socket: websocket.WebSocket | None = None

    def connect(self, timeout: float = 15.0) -> None:
        deadline = time.monotonic() + timeout
        target: dict[str, Any] | None = None
        while time.monotonic() < deadline:
            try:
                with urllib.request.urlopen(
                    f"http://127.0.0.1:{self.port}/json", timeout=1.0
                ) as response:
                    rows = json.loads(response.read().decode("utf-8"))
                target = next((row for row in rows if row.get("type") == "page"), None)
                if target and target.get("webSocketDebuggerUrl"):
                    break
            except (OSError, ValueError):
                pass
            time.sleep(0.1)
        if not target:
            raise TimeoutError("Edge DevTools page did not become available")
        self._socket = websocket.create_connection(
            str(target["webSocketDebuggerUrl"]), timeout=10.0, suppress_origin=True
        )

    def call(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        timeout: float = 30.0,
    ) -> dict[str, Any]:
        if self._socket is None:
            raise RuntimeError("DevTools is not connected")
        self._next_id += 1
        command_id = self._next_id
        self._socket.send(json.dumps({"id": command_id, "method": method, "params": params or {}}))
        deadline = time.monotonic() + max(0.001, float(timeout))
        original_timeout = self._socket.gettimeout()
        try:
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError(f"CDP {method} timed out after {timeout:.1f}s")
                self._socket.settimeout(remaining)
                try:
                    message = json.loads(self._socket.recv())
                except websocket.WebSocketTimeoutException as exc:
                    raise TimeoutError(
                        f"CDP {method} timed out after {timeout:.1f}s"
                    ) from exc
                if message.get("id") != command_id:
                    continue
                if "error" in message:
                    raise RuntimeError(f"CDP {method} failed: {message['error']}")
                return dict(message.get("result") or {})
        finally:
            self._socket.settimeout(original_timeout)

    def evaluate(
        self,
        expression: str,
        *,
        await_promise: bool = False,
        timeout: float = 30.0,
    ) -> Any:
        try:
            result = self.call("Runtime.evaluate", {
                "expression": expression,
                "awaitPromise": await_promise,
                "returnByValue": True,
            }, timeout=timeout)
        except TimeoutError as error:
            compact = " ".join(expression.strip().split())[:180]
            raise TimeoutError(
                f"CDP Runtime.evaluate timed out after {timeout:.1f}s; "
                f"expression={compact!r}"
            ) from error
        remote = result.get("result") or {}
        if remote.get("subtype") == "error":
            raise RuntimeError(str(remote.get("description") or "browser evaluation failed"))
        if "exceptionDetails" in result:
            raise RuntimeError(str(result["exceptionDetails"]))
        return remote.get("value")

    def wait_for(self, expression: str, timeout: float = 30.0) -> Any:
        deadline = time.monotonic() + timeout
        last: Any = None
        while time.monotonic() < deadline:
            try:
                last = self.evaluate(expression)
                if last:
                    return last
            except (OSError, RuntimeError, websocket.WebSocketException):
                pass
            time.sleep(0.1)
        raise TimeoutError(f"Browser condition timed out: {expression}; last={last!r}")

    def close(self) -> None:
        if self._socket is not None:
            self._socket.close()
            self._socket = None


PROBE_SCRIPT = r"""
(() => {
  const probe = window.__stellarryGnatEndurance = {
    startedAt: performance.now(), frames: 0, lastFrame: 0, maxFrameGapMs: 0,
    fallbackFrames: 0, gapsOver100Ms: 0, gapsOver500Ms: 0, longTasks: [], errors: [],
    fetchCounts: {}, fetchFailures: [], fetchMaximumMs: 0
  };
  const tick = now => {
    if (probe.lastFrame) {
      const gap = now - probe.lastFrame;
      probe.maxFrameGapMs = Math.max(probe.maxFrameGapMs, gap);
      if (gap > 100) probe.gapsOver100Ms += 1;
      if (gap > 500) probe.gapsOver500Ms += 1;
    }
    probe.lastFrame = now;
    probe.frames += 1;
    requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
  // Headless Edge can suspend compositor rAF when Windows temporarily marks
  // its invisible surface as occluded. Keep an event-loop heartbeat as a
  // fallback so that such compositor suspension is not misreported as a
  // frozen web UI. Real stalls still appear in maxFrameGapMs.
  setInterval(() => {
    const now = performance.now();
    if (!probe.lastFrame || now - probe.lastFrame > 100) {
      if (probe.lastFrame) {
        const gap = now - probe.lastFrame;
        probe.maxFrameGapMs = Math.max(probe.maxFrameGapMs, gap);
        if (gap > 100) probe.gapsOver100Ms += 1;
        if (gap > 500) probe.gapsOver500Ms += 1;
      }
      probe.lastFrame = now;
      probe.frames += 1;
      probe.fallbackFrames += 1;
    }
  }, 50);
  addEventListener('error', event => probe.errors.push(String(event.message || event.error)));
  addEventListener('unhandledrejection', event => probe.errors.push(String(event.reason)));
  try {
    new PerformanceObserver(list => {
      for (const entry of list.getEntries()) {
        probe.longTasks.push({start: entry.startTime, duration: entry.duration});
        if (probe.longTasks.length > 2000) probe.longTasks.shift();
      }
    }).observe({entryTypes: ['longtask']});
  } catch (_) {}
  const originalFetch = window.fetch.bind(window);
  window.fetch = async (...args) => {
    const raw = String(args[0] && args[0].url || args[0] || '');
    const path = raw.split('?')[0];
    probe.fetchCounts[path] = (probe.fetchCounts[path] || 0) + 1;
    const started = performance.now();
    try {
      const response = await originalFetch(...args);
      if (!response.ok) {
        let detail = '';
        try { detail = (await response.clone().text()).slice(0, 800); } catch (_) {}
        probe.fetchFailures.push(`${path}:${response.status}:${detail}`);
      }
      return response;
    } catch (error) {
      probe.fetchFailures.push(`${path}:${String(error)}`);
      throw error;
    } finally {
      probe.fetchMaximumMs = Math.max(probe.fetchMaximumMs, performance.now() - started);
    }
  };
})();
"""

