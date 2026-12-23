from __future__ import annotations

"""安全编辑 NMS Steam 恢复点槽。

使用明确栏位的偶数编号文件对，绝不写入自动存档。旧测试接口默认第一栏位；
用户操作必须通过框架中的显式存档选择检查。
"""

import hashlib
import json
import os
import shutil
import struct
import tempfile
import threading
import time
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import Stellarry_GNAT.integrations.nms_save_codec as codec


RESTORE_DATA_NAME = "save2.hg"
RESTORE_META_NAME = "mf_save2.hg"
EXPECTED_RESTORE_STORAGE_SLOT = 3
STEAM_ID64_ACCOUNT_BASE = 76561197960265728
_LOCK = threading.RLock()


@dataclass(frozen=True)
class RestoreSelection:
    directory: Path
    slot: int

    def __post_init__(self):
        restore_names(self.slot)
        object.__setattr__(self, "directory", Path(self.directory).expanduser().resolve())


def _selection(directory: Path | RestoreSelection) -> RestoreSelection:
    return directory if isinstance(directory, RestoreSelection) else RestoreSelection(directory, 1)


def restore_names(slot: int) -> tuple[str, str]:
    if isinstance(slot, bool) or not isinstance(slot, int) or not 1 <= slot <= 15:
        raise codec.SaveCodecError("请选择有效的游戏存档（1–15）")
    return f"save{slot * 2}.hg", f"mf_save{slot * 2}.hg"


def list_restore_slots(directory: Path | str) -> list[dict[str, Any]]:
    root = Path(directory).expanduser().resolve()
    rows = []
    for slot in range(1, 16):
        name, _ = restore_names(slot)
        if not (root / name).is_file():
            continue
        row = {"slot": slot, "name": f"未命名存档 {slot}", "file": name, "available": False}
        try:
            selection = RestoreSelection(root, slot)
            _, _, data, manifest, stat, _ = _read_stable_pair(selection)
            save, _ = _decode(data, manifest, slot)
            base = save.get(codec.KEY_BASE_CONTEXT) or save.get("BaseContext") or {}
            common = save.get("<h0") or save.get("CommonStateData") or {}
            title = next((value.strip() for context in (common, save, base)
                          if isinstance(context, dict)
                          for key in ("SaveName", "Pk4")
                          if isinstance((value := context.get(key)), str) and value.strip()), "")
            row.update(name=str(title).strip() if title else row["name"], available=True, modified=stat.st_mtime)
        except (OSError, ValueError, RuntimeError, TypeError, AttributeError) as error:
            row["error"] = str(error)
        rows.append(row)
    return rows


def _steam_save_root() -> Path:
    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata) / "HelloGames" / "NMS"
    return Path.home() / "AppData" / "Roaming" / "HelloGames" / "NMS"


def is_restore_point_directory(directory: Path) -> bool:
    directory = Path(directory).expanduser()
    return (
        directory.is_dir()
        and any((directory / data).is_file() and (directory / meta).is_file()
                for data, meta in (restore_names(slot) for slot in range(1, 16)))
    )


def active_steam_id64() -> int | None:
    """Return the Steam account currently selected by the desktop client."""
    if os.name != "nt":
        return None
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Valve\Steam\ActiveProcess",
        ) as key:
            account_id = int(winreg.QueryValueEx(key, "ActiveUser")[0])
    except (OSError, TypeError, ValueError):
        return None
    if account_id <= 0:
        return None
    return STEAM_ID64_ACCOUNT_BASE + account_id


def discover_active_save_directory() -> Path | None:
    """Resolve the save directory owned by the currently active Steam user."""
    steam_id64 = active_steam_id64()
    if steam_id64 is None:
        return None
    candidate = (_steam_save_root() / f"st_{steam_id64}").resolve()
    return candidate if is_restore_point_directory(candidate) else None


def discover_default_save_directory() -> Path:
    """Choose the active Steam account, then fall back to recent save activity."""
    root = _steam_save_root()
    active = discover_active_save_directory()
    if active is not None:
        return active
    candidates = [
        path for path in root.glob("st_*")
        if is_restore_point_directory(path)
    ] if root.is_dir() else []
    if candidates:
        # Do not rank by save2 alone: a previous failed jump can make an
        # inactive profile's restore point look newer than the account the
        # running game actually owns.  The automatic slot records live game
        # activity and is therefore the safer fallback when Steam is absent.
        def activity(path: Path) -> int:
            stamps = []
            for name in ("save.hg", "mf_save.hg", RESTORE_DATA_NAME, RESTORE_META_NAME):
                candidate = path / name
                if candidate.is_file():
                    stamps.append(candidate.stat().st_mtime_ns)
            return max(stamps, default=0)

        return max(
            candidates,
            key=activity,
        ).resolve()
    # Keep the platform default deterministic even before NMS creates a save.
    return (root / "st_76561198655627636").resolve()


DEFAULT_SAVE_DIRECTORY = discover_default_save_directory()


def validate_save_directory(directory: Path | str) -> Path:
    resolved = Path(directory).expanduser().resolve()
    if not is_restore_point_directory(resolved):
        raise codec.SaveCodecError(
            "所选目录不是完整的 NMS Steam 存档目录（缺少 save2.hg 或 mf_save2.hg）"
        )
    return resolved


def resolve_runtime_save_directory(directory: Path | str) -> Path:
    """Use the active Steam profile for a live-game restore operation.

    A manually retained path may belong to another Steam account or an
    inactive installation.  Writing it and then asking the running game to
    reload can appear successful while reloading an entirely different slot.
    """
    active = discover_active_save_directory()
    if active is not None:
        return active
    return validate_save_directory(directory)


@dataclass(frozen=True)
class RestorePointSnapshot:
    portal: str
    galaxy_index: int
    player_position: tuple[float, float, float]
    data_sha256: str
    meta_sha256: str
    storage_slot: int
    data_modified_ns: int
    meta_modified_ns: int


@dataclass(frozen=True)
class RestorePointMutation:
    before: RestorePointSnapshot
    after: RestorePointSnapshot
    backup_directory: str


def rollback_restore_point(
    mutation: RestorePointMutation,
    directory: Path = DEFAULT_SAVE_DIRECTORY,
) -> RestorePointSnapshot:
    """回滚一次尚未被游戏消费的恢复点写入。

    只有当前文件对仍与 ``mutation.after`` 的哈希完全一致时才回滚；若游戏已经
    改写了恢复点，拒绝用旧备份覆盖较新的游戏状态。
    """
    with _LOCK:
        data_path, meta_path, data, meta, data_stat, meta_stat = _read_stable_pair(directory)
        save, decoded_meta = _decode(data, meta, directory.slot if isinstance(directory, RestoreSelection) else 1)
        current = _snapshot(
            save, data, meta, data_stat, meta_stat, decoded_meta.storage_slot
        )
        if (
            current.data_sha256 != mutation.after.data_sha256
            or current.meta_sha256 != mutation.after.meta_sha256
        ):
            raise codec.SaveCodecError(
                "恢复点已被游戏再次写入，拒绝用旧备份覆盖新状态"
            )
        backup = Path(mutation.backup_directory).resolve()
        backup_data = (backup / data_path.name).resolve()
        backup_meta = (backup / meta_path.name).resolve()
        if backup_data.parent != backup or backup_meta.parent != backup:
            raise codec.SaveCodecError("恢复点回滚备份路径越界")
        if not backup_data.is_file() or not backup_meta.is_file():
            raise codec.SaveCodecError("恢复点回滚备份不完整")
        _atomic_replace(meta_path, backup_meta.read_bytes())
        _atomic_replace(data_path, backup_data.read_bytes())
        return inspect_restore_point(directory)


def _pair(directory: Path) -> tuple[Path, Path]:
    selection = _selection(directory)
    directory = selection.directory.resolve()
    data_name, meta_name = restore_names(selection.slot)
    data = (directory / data_name).resolve()
    meta = (directory / meta_name).resolve()
    if data.parent != directory or meta.parent != directory:
        raise codec.SaveCodecError("恢复点路径越出了指定存档目录")
    if data.name.casefold() == "save.hg" or meta.name.casefold() == "mf_save.hg":
        raise codec.SaveCodecError("拒绝修改自动存档槽")
    if not data.is_file() or not meta.is_file():
        raise codec.SaveCodecError(f"找不到完整的 {data_name} / {meta_name} 恢复点文件对")
    return data, meta


def _sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest().upper()


def _read_stable_pair(directory: Path) -> tuple[Path, Path, bytes, bytes, os.stat_result, os.stat_result]:
    data_path, meta_path = _pair(directory)
    data_stat_before = data_path.stat()
    meta_stat_before = meta_path.stat()
    data = data_path.read_bytes()
    meta = meta_path.read_bytes()
    data_stat_after = data_path.stat()
    meta_stat_after = meta_path.stat()
    if (
        data_stat_before.st_mtime_ns != data_stat_after.st_mtime_ns
        or data_stat_before.st_size != data_stat_after.st_size
        or meta_stat_before.st_mtime_ns != meta_stat_after.st_mtime_ns
        or meta_stat_before.st_size != meta_stat_after.st_size
    ):
        raise codec.SaveCodecError("读取期间恢复点文件发生变化，请稍后重试")
    return data_path, meta_path, data, meta, data_stat_after, meta_stat_after


def _context(save: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    base = save.get(codec.KEY_BASE_CONTEXT)
    if not isinstance(base, dict):
        raise codec.SaveCodecError("恢复点缺少 BaseContext")
    player = base.get(codec.KEY_PLAYER_STATE)
    spawn = base.get(codec.KEY_SPAWN_STATE)
    if not isinstance(player, dict) or not isinstance(spawn, dict):
        raise codec.SaveCodecError("恢复点缺少 PlayerStateData 或 SpawnStateData")
    return player, spawn


def _decode(data: bytes, meta: bytes, slot: int = 1) -> tuple[dict[str, Any], codec.SteamMeta]:
    expected = slot * 2 + 1
    decoded_meta = codec.decrypt_steam_meta(meta, preferred_slot=expected)
    if decoded_meta.storage_slot != expected:
        raise codec.SaveCodecError(
            f"所选存档 {slot} 的恢复点密钥应为 {expected}，实际为 {decoded_meta.storage_slot}"
        )
    save = codec.parse_save_json(codec.decompress_save(data))
    return save, decoded_meta


def _snapshot(
    save: dict[str, Any], data: bytes, meta: bytes,
    data_stat: os.stat_result, meta_stat: os.stat_result, storage_slot: int,
) -> RestorePointSnapshot:
    player, spawn = _context(save)
    ua = player.get(codec.KEY_UNIVERSE_ADDRESS)
    if not isinstance(ua, dict) or not isinstance(ua.get(codec.KEY_GALACTIC_ADDRESS), dict):
        raise codec.SaveCodecError("恢复点缺少当前 UniverseAddress")
    galactic = ua[codec.KEY_GALACTIC_ADDRESS]
    portal = (
        f"{(int(galactic[codec.KEY_PLANET_INDEX]) + 1) & 0xF:X}"
        f"{int(galactic[codec.KEY_SYSTEM_INDEX]) & 0xFFF:03X}"
        f"{int(galactic[codec.KEY_VOXEL_Y]) & 0xFF:02X}"
        f"{int(galactic[codec.KEY_VOXEL_Z]) & 0xFFF:03X}"
        f"{int(galactic[codec.KEY_VOXEL_X]) & 0xFFF:03X}"
    )
    position = spawn.get(codec.KEY_PLAYER_POSITION)
    if not isinstance(position, list) or len(position) < 3:
        raise codec.SaveCodecError("恢复点缺少 PlayerPositionInSystem")
    return RestorePointSnapshot(
        portal=portal,
        galaxy_index=int(ua[codec.KEY_REALITY_INDEX]),
        player_position=(float(position[0]), float(position[1]), float(position[2])),
        data_sha256=_sha256(data),
        meta_sha256=_sha256(meta),
        storage_slot=storage_slot,
        data_modified_ns=data_stat.st_mtime_ns,
        meta_modified_ns=meta_stat.st_mtime_ns,
    )


def inspect_restore_point(directory: Path = DEFAULT_SAVE_DIRECTORY) -> RestorePointSnapshot:
    with _LOCK:
        _, _, data, meta, data_stat, meta_stat = _read_stable_pair(directory)
        save, decoded_meta = _decode(data, meta, directory.slot if isinstance(directory, RestoreSelection) else 1)
        return _snapshot(save, data, meta, data_stat, meta_stat, decoded_meta.storage_slot)


def _atomic_replace(path: Path, payload: bytes) -> None:
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".gnat.tmp", dir=path.parent
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _synchronize_pair_write_time(
    data_path: Path, meta_path: Path, write_time_ns: int,
) -> None:
    """Match libNOM.io's final paired-file commit step."""
    stamp = int(write_time_ns)
    for path in (meta_path, data_path):
        stat = path.stat()
        os.utime(path, ns=(stat.st_atime_ns, stamp))


def wait_for_restore_point_commit(
    mutation: RestorePointMutation,
    directory: Path = DEFAULT_SAVE_DIRECTORY,
    *,
    settle_seconds: float = 1.5,
    timeout: float = 8.0,
    poll_interval: float = 0.05,
) -> RestorePointSnapshot:
    """Require a stable semantic reread before asking NMS to reload.

    An immediate read after ``os.replace`` only proves that this process sees
    the new bytes.  The stable window prevents the native reload action from
    racing the game's save watcher/cache and consuming the previous restore
    point.
    """
    required = max(0.0, float(settle_seconds))
    deadline = time.monotonic() + max(required, float(timeout))
    stable_since: float | None = None
    stable_identity: tuple[str, str, int, int] | None = None
    expected = mutation.after
    while True:
        current = inspect_restore_point(directory)
        if (
            current.portal != expected.portal
            or current.galaxy_index != expected.galaxy_index
            or current.player_position != expected.player_position
            or current.data_sha256 != expected.data_sha256
            or current.meta_sha256 != expected.meta_sha256
        ):
            raise codec.SaveCodecError(
                "原生重载前恢复点已被其他写入覆盖，已取消重载"
            )
        identity = (
            current.data_sha256,
            current.meta_sha256,
            current.data_modified_ns,
            current.meta_modified_ns,
        )
        now = time.monotonic()
        if identity != stable_identity:
            stable_identity = identity
            stable_since = now
        if stable_since is not None and now - stable_since >= required:
            return current
        if now >= deadline:
            raise codec.SaveCodecError(
                "恢复点文件对未能在原生重载前稳定落盘，已取消重载"
            )
        time.sleep(max(0.01, float(poll_interval)))


def rewrite_restore_point(
    portal: str,
    galaxy_index: int,
    player_position: tuple[float, float, float] | list[float],
    directory: Path = DEFAULT_SAVE_DIRECTORY,
) -> RestorePointMutation:
    """备份、编辑并语义回读恢复点；绝不接触自动存档。"""
    with _LOCK:
        data_path, meta_path, data, meta, data_stat, meta_stat = _read_stable_pair(directory)
        save, decoded_meta = _decode(data, meta, directory.slot if isinstance(directory, RestoreSelection) else 1)
        before = _snapshot(
            save, data, meta, data_stat, meta_stat, decoded_meta.storage_slot
        )
        address = codec.portal_to_galactic_address(portal, int(galaxy_index))
        codec.set_universe_address(save, address)
        codec.set_restore_player_position(save, player_position)

        plain = codec.serialize_save_json(save)
        packed = codec.compress_save(plain)
        manifest = bytearray(decoded_meta.plain)
        struct.pack_into("<I", manifest, 56, len(plain))
        if len(manifest) >= 0x180:
            struct.pack_into("<I", manifest, 60, len(packed))
        if len(manifest) >= 0x168:
            struct.pack_into("<I", manifest, 356, int(time.time()))
        encrypted_meta = codec._encrypt_meta_words(
            bytes(manifest), decoded_meta.storage_slot
        )

        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        backup = data_path.parent / "Stellarry_GNAT_backups" / stamp
        backup.mkdir(parents=True, exist_ok=False)
        shutil.copy2(data_path, backup / data_path.name)
        shutil.copy2(meta_path, backup / meta_path.name)
        (backup / "mutation.json").write_text(
            json.dumps(
                {
                    "before": asdict(before),
                    "requested": {
                        "portal": portal.upper(),
                        "galaxy_index": int(galaxy_index),
                        "player_position": [float(value) for value in player_position],
                    },
                    "target": "restore_point_only",
                    "data_file": str(data_path),
                    "automatic_save_modified": False,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

        try:
            # 与 libNOM.io 的提交顺序和最终配对时间戳一致。
            _atomic_replace(meta_path, encrypted_meta)
            _atomic_replace(data_path, packed)
            _synchronize_pair_write_time(data_path, meta_path, time.time_ns())
            _, _, verify_data, verify_meta, verify_data_stat, verify_meta_stat = _read_stable_pair(directory)
            verify_save, verify_decoded_meta = _decode(verify_data, verify_meta, directory.slot if isinstance(directory, RestoreSelection) else 1)
            after = _snapshot(
                verify_save,
                verify_data,
                verify_meta,
                verify_data_stat,
                verify_meta_stat,
                verify_decoded_meta.storage_slot,
            )
            expected_portal = portal.upper()
            expected_position = tuple(float(value) for value in player_position)
            if (
                after.portal != expected_portal
                or after.galaxy_index != int(galaxy_index)
                or after.player_position != expected_position
            ):
                raise codec.SaveCodecError("恢复点写入后的语义回读不匹配")
        except BaseException:
            shutil.copy2(backup / data_path.name, data_path)
            shutil.copy2(backup / meta_path.name, meta_path)
            raise
        return RestorePointMutation(before, after, str(backup))
