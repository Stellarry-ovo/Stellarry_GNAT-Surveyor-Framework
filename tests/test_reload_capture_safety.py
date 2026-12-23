from pathlib import Path
from unittest import mock

import pytest

from Stellarry_GNAT.integrations.game_session import GameSession


ROOT = Path(__file__).resolve().parents[1]
BRIDGE = ROOT / "native_runtime/source/game_runtime/bridge.cpp"


def test_reload_suspends_resource_capture_until_native_world_view():
    source = BRIDGE.read_text(encoding="utf-8")
    assert "InterlockedExchange(&g_restore_capture_suspended, 1);\n    g_manual_restore_ui_action();" in source
    view = source.index('if (std::strncmp(state_name, "APPVIEW", sizeof(state_name)) == 0)')
    assert "InterlockedExchange(&g_restore_capture_suspended, 0);" in source[view:view + 430]
    capture = source.index("void capture_descriptor_call(")
    assert "g_restore_capture_suspended" in source[capture:capture + 500]


def test_runtime_strings_check_regions_not_each_character():
    source = BRIDGE.read_text(encoding="utf-8")
    start = source.index("bool copy_runtime_ascii_c_string(")
    end = source.index("bool copy_runtime_filename(", start)
    function = source[start:end]
    assert "current >= checked_region_end" in function
    assert "info.State != MEM_COMMIT" in function
    assert "PAGE_NOACCESS | PAGE_GUARD" in function
    assert "readable_range(address + index, 1)" not in function


def test_production_trace_does_not_process_natural_loading_calls():
    source = BRIDGE.read_text(encoding="utf-8")
    start = source.index("void trace_descriptor_result(")
    end = source.index('extern "C"', start)
    assert "g_active_generation_output == nullptr && g_remote_object_output == nullptr" in source[start:end]


def test_surface_resolution_never_falls_back_to_a_build_specific_player_offset():
    source = BRIDGE.read_text(encoding="utf-8")
    assert "kPlayerRespawnOffset" not in source
    start = source.index("bool consume_surface_resolve_request(")
    end = source.index("bool resolve_manual_restore_ui_action(", start)
    worker = source[start:end]
    assert "captured_respawn == 0" in worker
    assert "no validated runtime-captured player object" in worker
    assert "const std::uintptr_t respawn = captured_respawn;" in worker


@pytest.mark.parametrize("filename", ["surveyor_runtime.dll", "surveyor_runtime_9999_100.dll"])
def test_loaded_component_is_recognized_without_current_pid_in_filename(tmp_path, filename):
    loaded = tmp_path / "live" / filename
    loaded.parent.mkdir()
    loaded.write_bytes(b"test module")
    session = GameSession(tmp_path)
    with mock.patch("Stellarry_GNAT.integrations.game_session._process_modules", return_value=[(0x1000, 0x2000, filename, loaded)]):
        assert session._dispatcher_directory(4242, tmp_path / "NMS.exe", "unknown") == loaded.parent
