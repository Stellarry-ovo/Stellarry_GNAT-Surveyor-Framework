from __future__ import annotations

import struct
from unittest import mock
from pathlib import Path

import pytest

import Stellarry_GNAT.integrations.nms_save_codec as codec
import Stellarry_GNAT.integrations.restore_point_service as service


def _make_restore_pair(directory: Path) -> None:
    save = {
        codec.KEY_BASE_CONTEXT: {
            codec.KEY_PLAYER_STATE: {
                codec.KEY_UNIVERSE_ADDRESS: {
                    codec.KEY_REALITY_INDEX: 7,
                    codec.KEY_GALACTIC_ADDRESS: {
                        codec.KEY_VOXEL_X: 0,
                        codec.KEY_VOXEL_Y: 0,
                        codec.KEY_VOXEL_Z: 0,
                        codec.KEY_SYSTEM_INDEX: 0,
                        codec.KEY_PLANET_INDEX: 0,
                    },
                },
            },
            codec.KEY_SPAWN_STATE: {
                codec.KEY_PLAYER_POSITION: [0.0, 0.0, 0.0, 1.0],
            },
        },
    }
    plain = codec.serialize_save_json(save)
    packed = codec.compress_save(plain)
    manifest = bytearray(0x1B0)
    struct.pack_into("<II", manifest, 0, codec.META_HEADER, 2004)
    struct.pack_into("<II", manifest, 56, len(plain), len(packed))
    (directory / service.RESTORE_DATA_NAME).write_bytes(packed)
    (directory / service.RESTORE_META_NAME).write_bytes(
        codec._encrypt_meta_words(
            bytes(manifest), service.EXPECTED_RESTORE_STORAGE_SLOT,
        )
    )


def test_rewrite_commits_pair_with_one_timestamp_and_stable_reread(
    tmp_path: Path,
) -> None:
    _make_restore_pair(tmp_path)
    mutation = service.rewrite_restore_point(
        "22170CBAE1BC", 7, (101.25, -202.5, 303.75), tmp_path,
    )

    assert mutation.after.data_modified_ns == mutation.after.meta_modified_ns
    committed = service.wait_for_restore_point_commit(
        mutation, tmp_path, settle_seconds=0.02, timeout=1.0,
        poll_interval=0.01,
    )
    assert committed.portal == "22170CBAE1BC"
    assert committed.player_position == (101.25, -202.5, 303.75)


def test_commit_barrier_rejects_a_pair_overwritten_before_reload(
    tmp_path: Path,
) -> None:
    _make_restore_pair(tmp_path)
    mutation = service.rewrite_restore_point(
        "22170CBAE1BC", 7, (101.25, -202.5, 303.75), tmp_path,
    )
    service.rewrite_restore_point(
        "31090BF8A029", 7, (-1.0, -2.0, -3.0), tmp_path,
    )

    with pytest.raises(codec.SaveCodecError, match="取消重载"):
        service.wait_for_restore_point_commit(
            mutation, tmp_path, settle_seconds=0.0, timeout=0.1,
        )


def test_active_steam_account_wins_over_newer_inactive_restore_point(
    tmp_path: Path,
) -> None:
    active = tmp_path / "st_76561199498086578"
    inactive = tmp_path / "st_76561198655627636"
    active.mkdir()
    inactive.mkdir()
    _make_restore_pair(active)
    _make_restore_pair(inactive)
    future = inactive / service.RESTORE_DATA_NAME
    future.touch()

    with mock.patch.object(service, "_steam_save_root", return_value=tmp_path), mock.patch.object(
        service, "active_steam_id64", return_value=76561199498086578,
    ):
        assert service.discover_default_save_directory() == active.resolve()
        assert service.resolve_runtime_save_directory(inactive) == active.resolve()


def test_runtime_save_directory_falls_back_to_selected_path_without_active_steam(
    tmp_path: Path,
) -> None:
    selected = tmp_path / "st_1"
    selected.mkdir()
    _make_restore_pair(selected)
    with mock.patch.object(service, "active_steam_id64", return_value=None):
        assert service.resolve_runtime_save_directory(selected) == selected.resolve()
