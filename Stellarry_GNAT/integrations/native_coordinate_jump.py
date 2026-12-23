from __future__ import annotations

"""Single-stage near-surface jump using the scanner's validated radius map."""

import math
import os
import tempfile
import threading
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .game_session import GameSession, RestoreReloadTimeout
from .reload_diagnostics import ReloadDiagnostic, monitor_reload
from .restore_point_service import (
    RestoreSelection,
    rewrite_restore_point,
    rollback_restore_point,
    wait_for_restore_point_commit,
)


PLANET_RADIUS_BY_SIZE = {0: 130048.0, 1: 98304.0, 2: 64512.0, 3: 15360.0}
_VALIDATED_DIRECTION = (74836.7734375, 11705.4296875, -106190.25)
_SURFACE_DIRECTION_SEEDS = (
    _VALIDATED_DIRECTION,
    (-74836.7734375, -11705.4296875, 106190.25),
    (1.0, 1.0, 1.0),
    (-1.0, 1.0, 1.0),
    (1.0, -1.0, 1.0),
    (1.0, 1.0, -1.0),
    (-1.0, -1.0, 1.0),
    (-1.0, 1.0, -1.0),
)


def _unit_direction(candidate_index: int = 0) -> tuple[float, float, float]:
    try:
        seed = _SURFACE_DIRECTION_SEEDS[int(candidate_index)]
    except (IndexError, ValueError) as error:
        raise ValueError("地表候选方向索引无效") from error
    length = math.sqrt(sum(value * value for value in seed))
    return tuple(value / length for value in seed)  # type: ignore[return-value]


def atmospheric_candidate(
    center: tuple[float, float, float] | list[float],
    planet_size: int,
    candidate_index: int = 0,
) -> tuple[float, float, float]:
    """复用扫描器验证过的半径与方向，生成近地表恢复点坐标。"""
    if len(center) != 3:
        raise ValueError("行星中心必须正好包含 x/y/z")
    size = int(planet_size)
    if size not in PLANET_RADIUS_BY_SIZE:
        raise ValueError(f"PlanetSize {size} 不属于已验证的可登陆行星范围")
    direction = _unit_direction(candidate_index)
    radius = PLANET_RADIUS_BY_SIZE[size] + 400.0
    return tuple(float(center[i]) + direction[i] * radius for i in range(3))


def _validate_reload_submission(reload: dict[str, Any]) -> dict[str, Any]:
    confirmation = reload.get("native_confirmation")
    if (not isinstance(confirmation, dict) or
            confirmation.get("submitted") is not True or
            confirmation.get("load_kind") != "restore_point" or
            int(confirmation.get("save_kind", -1)) != 1):
        raise RuntimeError("游戏未确认接收原生恢复点重载")
    return confirmation




def _diagnostic_directory(session: GameSession) -> Path:
    path = getattr(getattr(session, "compatibility", None), "path", None)
    if isinstance(path, (str, os.PathLike)):
        return Path(path).parent
    return Path(tempfile.gettempdir()) / "stellarry-gnat-diagnostics"


def _session_pid(session: GameSession) -> int:
    try:
        return int(getattr(session, "pid", 0) or 0)
    except (TypeError, ValueError, AttributeError):
        return 0


def _bridge_log_offset(session: GameSession) -> tuple[Path | None, int | None]:
    runtime = getattr(session, "active_runtime", None)
    if not isinstance(runtime, (str, os.PathLike)):
        return None, None
    runtime_path = Path(runtime)
    bridge_path = runtime_path / "nms170268_bridge.log"
    try:
        return runtime_path, (bridge_path.stat().st_size if bridge_path.is_file() else 0)
    except OSError:
        return runtime_path, 0


def _start_reload_monitor(session: GameSession, diagnostic, selection: RestoreSelection,
                          load_timeout: float, bridge_offset: int | None) -> None:
    runtime = getattr(session, "active_runtime", None)
    if not isinstance(runtime, (str, os.PathLike)):
        return
    threading.Thread(
        target=monitor_reload,
        kwargs={
            "diagnostic": diagnostic,
            "runtime_directory": Path(runtime),
            "save_directory": selection.directory,
            "timeout": max(30.0, min(300.0, float(load_timeout))),
            "bridge_offset": bridge_offset,
        },
        daemon=True,
        name=f"reload-diagnostic-{diagnostic.request_id}",
    ).start()


def jump_to_planet_native(
    session: GameSession, portal: str, galaxy_index: int,
    save_directory: Path | RestoreSelection, *, load_delay: float = 18.0,
    load_timeout: float = 150.0,
    terrain_timeout: float = 90.0,
) -> dict[str, Any]:
    """Generate a scanner-compatible near-surface point and reload it once.

    A per-request diagnostic record is written under user_data/reload_diagnostics.
    The record distinguishes: reload submitted -> game back at APPVIEW -> main
    save contains the requested destination. A background monitor records the
    latter two; it never retries the reload.
    """
    _ = load_delay, terrain_timeout
    selection = save_directory if isinstance(save_directory, RestoreSelection) else RestoreSelection(Path(save_directory), 1)
    diagnostic = ReloadDiagnostic.create(
        game_pid=_session_pid(session),
        save_slot=int(selection.slot),
        portal=str(portal),
        galaxy_index=int(galaxy_index),
        requested_position=(0.0, 0.0, 0.0),
        directory=_diagnostic_directory(session),
    )
    try:
        session.ensure_restore_ready()
        diagnostic.mark("restore_ready")
        generated = session.survey_system(portal, galaxy_index, timeout=20.0)
        diagnostic.mark("survey_done")
        slot = int(portal[0], 16) - 1
        target = next(
            (row for row in generated.get("positions", []) if int(row.get("slot", -1)) == slot),
            None,
        )
        if target is None:
            raise LookupError(f"目标系统没有第 {slot + 1} 颗行星")
        size = int(target["planet_size"])
        center = (float(target["x"]), float(target["y"]), float(target["z"]))
        # Reuse the scanner's Runtime-validated direction and PlanetSize radius
        # map. The +400 offset stays outside nominal terrain while remaining close
        # enough for normal gravity settling; no game raycast is used here.
        final = atmospheric_candidate(center, size)
        diagnostic.requested_position = [float(value) for value in final]
        diagnostic.mark("target_resolved")
        mutation = rewrite_restore_point(portal, galaxy_index, final, selection)
        diagnostic.mark("restore_point_written")
        try:
            committed = wait_for_restore_point_commit(mutation, selection)
            diagnostic.mark("restore_point_committed")
            _, bridge_offset = _bridge_log_offset(session)
            reload_result = session.request_restore_reload(
                portal, galaxy_index, final, timeout=min(120.0, load_timeout),
            )
        except BaseException as error:
            diagnostic.finish("failed", f"reload submit failed: {type(error).__name__}: {error}")
            if not isinstance(error, RestoreReloadTimeout) or not error.request_consumed:
                rollback_restore_point(mutation, selection)
            raise
        submission = _validate_reload_submission(reload_result)
        diagnostic.mark("reload_submitted")
        _start_reload_monitor(session, diagnostic, selection, load_timeout, bridge_offset)
        radius = math.dist(center, final)
        return {
            "schema_version": 1,
            "status": "RUNTIME_NATIVE_SURFACE_RELOAD_COMMITTED",
            "portal": portal, "galaxy_index": galaxy_index,
            "planet_size": size, "planet_center": list(center),
            "surface_position": list(final),
            "surface_radial_distance": radius,
            "surface_altitude_above_nominal": radius - PLANET_RADIUS_BY_SIZE[size],
            "surface_source": "SCANNER_VALIDATED_RADIAL_CANDIDATE",
            "surface_game_raycast_used": False,
            "mutation": asdict(mutation),
            "pre_reload_commit": asdict(committed),
            "reload": reload_result,
            "native_submission": submission, "automatic_save_modified": False,
            "diagnostic_id": diagnostic.request_id,
            "diagnostic_path": str(diagnostic.path()),
            "diagnostic_status": "submitted; 等待游戏回到可操作并写目标主存档",
            "auto_retry": False,
        }
    except BaseException as error:
        if diagnostic.final_status == "pending":
            diagnostic.finish("failed", f"{type(error).__name__}: {error}")
        raise
