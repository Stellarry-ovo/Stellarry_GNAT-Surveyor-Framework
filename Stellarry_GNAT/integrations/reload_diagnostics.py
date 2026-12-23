"""Per-request reload diagnostics for the native restore-point reload path.

The tool can observe three points that must not be conflated:
1. the native reload request has been submitted;
2. the game has returned to APPVIEW (operable);
3. the game's main save contains the requested destination.

This module records those points per request and classifies the final state.
It never retries a reload.  A timeout is recorded as "未确认到达".
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from . import nms_save_codec as codec

TZ = timezone(timedelta(hours=8))
SCHEMA = "stellarry-gnat-reload-diagnostic-v1"


def now_iso() -> str:
    return datetime.now(TZ).isoformat(timespec="milliseconds")


def _portal_from_galactic(gal: dict) -> str:
    return (
        f"{int(gal['jsv']) & 0xF:X}"
        f"{int(gal['vby']) & 0xFFF:03X}"
        f"{int(gal['IyE']) & 0xFF:02X}"
        f"{int(gal['uXE']) & 0xFFF:03X}"
        f"{int(gal['dZj']) & 0xFFF:03X}"
    )


def main_save_name(slot: int) -> str:
    return "save.hg" if int(slot) == 1 else f"save{int(slot) * 2 - 1}.hg"


def _find(node, key, depth=0):
    if depth > 6:
        return None
    if isinstance(node, dict):
        if key in node:
            return node[key]
        for value in node.values():
            found = _find(value, key, depth + 1)
            if found is not None:
                return found
    return None


def read_main_save(directory: Path, slot: int) -> dict[str, Any] | None:
    path = Path(directory) / main_save_name(slot)
    meta_path = path.with_name("mf_" + path.name)
    try:
        data = path.read_bytes()
        meta = meta_path.read_bytes()
        decoded = codec.decrypt_steam_meta(meta)
        save = codec.parse_save_json(codec.decompress_save(data))
        ua = _find(save, codec.KEY_UNIVERSE_ADDRESS)
        spawn = _find(save, codec.KEY_SPAWN_STATE)
        gal = ua.get(codec.KEY_GALACTIC_ADDRESS) if isinstance(ua, dict) else None
        return {
            "file": path.name,
            "observed_at": now_iso(),
            "mtime_ns": path.stat().st_mtime_ns,
            "sha256": hashlib.sha256(data).hexdigest().upper(),
            "reality": ua.get(codec.KEY_REALITY_INDEX) if isinstance(ua, dict) else None,
            "raw_jsv": int(gal["jsv"]) if isinstance(gal, dict) else None,
            "portal": _portal_from_galactic(gal) if isinstance(gal, dict) else None,
            "position": spawn.get(codec.KEY_PLAYER_POSITION) if isinstance(spawn, dict) else None,
        }
    except (OSError, ValueError, TypeError, KeyError):
        return None


def _distance(a, b) -> float:
    return sum((float(x) - float(y)) ** 2 for x, y in zip(a[:3], b[:3])) ** 0.5


def classify_reload(
    *,
    reload_submitted: bool,
    appview_observed: bool,
    observations: list[dict[str, Any]],
    requested_portal: str,
    requested_position: tuple[float, float, float] | None,
    timed_out: bool,
    position_tolerance: float = 5000.0,
) -> tuple[str, str]:
    """Return (status, detail); status is arrived/unconfirmed/failed."""
    for observation in observations:
        if observation.get("portal") != requested_portal:
            continue
        if requested_position and observation.get("position"):
            try:
                if _distance(requested_position, observation["position"]) > position_tolerance:
                    continue
            except (TypeError, ValueError):
                continue
        return "arrived", "主存档已写入请求目标"
    if not reload_submitted:
        return "failed", "重载请求未提交"
    if timed_out:
        return "unconfirmed", "未确认到达（超时）；游戏未返回目标主存档"
    return "pending", "已提交，等待游戏回到可操作状态并写目标主存档"


@dataclass
class ReloadDiagnostic:
    request_id: str
    game_pid: int
    save_slot: int
    portal: str
    galaxy_index: int
    requested_position: list[float]
    directory: Path
    stages: dict[str, str] = field(default_factory=dict)
    observations: list[dict[str, Any]] = field(default_factory=list)
    bridge_events: list[dict[str, str]] = field(default_factory=list)
    final_status: str = "pending"
    final_detail: str = "请求已创建"
    created_at: str = field(default_factory=now_iso)
    updated_at: str = field(default_factory=now_iso)

    @classmethod
    def create(cls, *, game_pid: int, save_slot: int, portal: str, galaxy_index: int,
               requested_position, directory: Path) -> "ReloadDiagnostic":
        request_id = f"{int(game_pid)}-{int(time.time_ns())}-{uuid.uuid4().hex[:8]}"
        item = cls(request_id=request_id, game_pid=int(game_pid), save_slot=int(save_slot),
                   portal=str(portal), galaxy_index=int(galaxy_index),
                   requested_position=[float(v) for v in requested_position[:3]],
                   directory=Path(directory))
        item.mark("request_created")
        item.write()
        return item

    def path(self) -> Path:
        return self.directory / "reload_diagnostics" / f"{self.request_id}.json"

    def mark(self, stage: str) -> None:
        self.stages.setdefault(stage, now_iso())
        self.updated_at = now_iso()
        self.write()

    def add_observation(self, observation: dict[str, Any]) -> None:
        self.observations.append(observation)
        self.updated_at = now_iso()
        self.write()

    def add_bridge_lines(self, lines: list[str]) -> None:
        for line in lines:
            self.bridge_events.append({"at": now_iso(), "line": line})
        self.updated_at = now_iso()
        self.write()

    def finish(self, status: str, detail: str) -> None:
        self.final_status = status
        self.final_detail = detail
        self.updated_at = now_iso()
        self.write()

    def evaluate(self, *, reload_submitted: bool, appview_observed: bool,
                 timed_out: bool) -> tuple[str, str]:
        return classify_reload(
            reload_submitted=reload_submitted,
            appview_observed=appview_observed,
            observations=self.observations,
            requested_portal=self.portal,
            requested_position=tuple(self.requested_position),
            timed_out=timed_out,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": SCHEMA,
            "request_id": self.request_id,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "game_pid": self.game_pid,
            "save_slot": self.save_slot,
            "portal": self.portal,
            "galaxy_index": self.galaxy_index,
            "requested_position": self.requested_position,
            "stages": self.stages,
            "final_status": self.final_status,
            "final_detail": self.final_detail,
            "observations": self.observations,
            "bridge_events": self.bridge_events,
            "auto_retry": False,
        }

    def write(self) -> None:
        path = self.path()
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2),
                             encoding="utf-8")
        temporary.replace(path)


def monitor_reload(
    diagnostic: ReloadDiagnostic,
    *,
    runtime_directory: Path,
    save_directory: Path,
    bridge_log_name: str = "nms170268_bridge.log",
    timeout: float = 120.0,
    poll_interval: float = 0.5,
    bridge_offset: int | None = None,
) -> None:
    """Background monitor; records stages and never resubmits.

    ``bridge_offset`` must be captured before submitting the reload so the
    APPLOCALLOAD/APPVIEW lines written during submission are not skipped.
    """
    bridge_path = Path(runtime_directory) / bridge_log_name
    try:
        offset = (int(bridge_offset) if bridge_offset is not None
                  else (bridge_path.stat().st_size if bridge_path.is_file() else 0))
    except OSError:
        offset = 0
    deadline = time.monotonic() + max(1.0, float(timeout))
    appview = False
    last: dict[str, Any] | None = None
    seen_sha: set[str] = set()
    while time.monotonic() < deadline:
        if bridge_path.is_file():
            try:
                text = bridge_path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                text = ""
            new = text[offset:]
            if new:
                offset = len(text)
                lines = [line.strip() for line in new.splitlines() if line.strip()]
                if lines:
                    diagnostic.add_bridge_lines(lines[-200:])
                for line in lines:
                    if "application state change; state=APPVIEW" in line:
                        if not appview:
                            diagnostic.mark("appview_observed")
                        appview = True
                        break
        observation = read_main_save(save_directory, diagnostic.save_slot)
        if observation and observation["sha256"] not in seen_sha:
            seen_sha.add(observation["sha256"])
            last = observation
            diagnostic.add_observation(observation)
        status, detail = diagnostic.evaluate(
            reload_submitted=True, appview_observed=appview, timed_out=False)
        if status == "arrived":
            diagnostic.mark("main_save_target_observed")
            diagnostic.finish(status, detail)
            return
        time.sleep(max(0.05, poll_interval))
    status, detail = diagnostic.evaluate(
        reload_submitted=True, appview_observed=appview, timed_out=True)
    diagnostic.finish(status, detail)
