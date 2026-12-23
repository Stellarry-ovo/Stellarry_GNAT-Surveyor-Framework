import threading
from unittest.mock import Mock
import pytest
from Stellarry_GNAT.integrations.game_session import GameSession


def test_partial_calibration_keeps_independent_features(tmp_path):
    session = GameSession(tmp_path)
    session.feature_status = Mock(return_value={
        "survey": {"available": True},
        "restore_reload": {"available": False, "reason": "偏移不匹配"}})
    session.require_feature("survey")
    with pytest.raises(RuntimeError, match="偏移不匹配"):
        session.ensure_restore_ready()
    with pytest.raises(RuntimeError):
        session.require_feature("full_preview")


def test_calibration_bypass_is_thread_local(tmp_path):
    session = GameSession(tmp_path)
    session.feature_status = Mock(return_value={})
    session._calibration_thread = threading.get_ident()
    session.require_feature("survey")
    result = []
    def worker():
        try: session.require_feature("survey")
        except RuntimeError: result.append(True)
    thread = threading.Thread(target=worker)
    thread.start()
    thread.join()
    assert result == [True]


def test_failed_preview_does_not_disable_survey_or_upload(tmp_path):
    session = GameSession(tmp_path)
    game = tmp_path / "NMS.exe"
    game.write_bytes(b"test")
    session._locate_unchecked = Mock(return_value=(1, game))
    from Stellarry_GNAT.integrations.game_session import _digest
    digest = _digest(game)
    names = ("survey", "full_preview", "upload_status", "restore_reload")
    session.compatibility.save_verified({"sha256": digest,
        "features": {name: {"available": True} for name in names}}, {})
    session.disable_failed_feature("full_preview", TimeoutError("预览超时"))
    features = session.compatibility.entry_for(digest)["features"]
    assert not features["full_preview"]["available"]
    assert all(features[name]["available"] for name in names if name != "full_preview")
    session.disable_failed_feature("survey", RuntimeError("基础数据失效"))
    features = session.compatibility.entry_for(digest)["features"]
    assert features["upload_status"]["available"]
    # Survey failure blocks position lookup, while independently verified
    # restore-point reload remains available.
    assert not features["survey"]["available"]
    assert features["restore_reload"]["available"]


def test_restore_request_cannot_bypass_calibration(tmp_path):
    session = GameSession(tmp_path)
    session.feature_status = Mock(return_value={})
    session._current_pid = Mock()
    with pytest.raises(RuntimeError, match="恢复点传送不可用"):
        session.request_restore_reload("1092FC199985", 0, (0., 0., 0.))
    session._current_pid.assert_not_called()


def test_runtime_calibration_saves_only_the_explicitly_selected_pid():
    from Stellarry_GNAT.web.server_core import State

    state = object.__new__(State)
    state.scanner = Mock()
    state.scanner.state.snapshot.return_value = {"running": False}
    state.settings = {"game_process_pid": 0}
    state.save_settings = Mock()
    state.session = Mock()
    state.session.calibrate_current_version.return_value = {
        "status": "calibrated",
        "capabilities": {"restore_reload": True},
        "anchors": {"restore_ui_action": {"count": 1}},
        "features": {"restore_reload": {"available": True}},
        "version_label": "游戏内部版本 187408",
    }

    result = State.calibrate_game_version(state, 29844)

    state.save_settings.assert_called_once_with({"game_process_pid": 29844})
    state.session.calibrate_current_version.assert_called_once_with()
    assert result["state"] == "ok"
    assert result["features"]["restore_reload"]["available"]


@pytest.mark.parametrize("pid", [0, -1, True, "29844"])
def test_runtime_calibration_rejects_invalid_pid_without_saving(pid):
    from Stellarry_GNAT.web.server_core import State

    state = object.__new__(State)
    state.scanner = Mock()
    state.scanner.state.snapshot.return_value = {"running": False}
    state.settings = {"game_process_pid": 0}
    state.save_settings = Mock()
    state.session = Mock()

    with pytest.raises(ValueError, match="PID"):
        State.calibrate_game_version(state, pid)

    state.save_settings.assert_not_called()
    state.session.calibrate_current_version.assert_not_called()


@pytest.mark.parametrize("known", [True, False])
@pytest.mark.parametrize("available,capability,anchors_ok,expected", [
    (False, True, True, False),
    (True, False, True, False),
    (True, True, False, False),
    (True, True, True, True),
])
def test_prepare_respects_restore_gate_for_known_and_calibrated_builds(
        tmp_path, monkeypatch, known, available, capability, anchors_ok, expected):
    from Stellarry_GNAT.integrations import game_session as module
    session = GameSession(tmp_path)
    game = tmp_path / "NMS.exe"
    game.write_bytes(b"fixture")
    digest = module._digest(game)
    package = "adaptive_v7x_36c0"
    monkeypatch.setattr(module, "SUPPORTED_BUILDS", {digest: package} if known else {})
    session._locate_unchecked = Mock(return_value=(123, game))
    session._prepare_package = Mock(return_value=123)
    session.feature_status = Mock(return_value={
        "restore_reload": {"available": available},
        "survey": {"available": True},
    })
    session.compatibility.save_verified({
        "sha256": digest, "package": package,
        "capabilities": {"restore_reload": capability},
        "anchors": {name: {"count": 1 if anchors_ok else 0} for name in (
            "restore_ui_action", "restore_options_prepare", "state_change")},
    }, {})
    assert session.prepare() == 123
    assert session._prepare_package.call_args.kwargs["restore_enabled"] is expected


def test_known_build_without_approval_does_not_install_restore_hook(tmp_path, monkeypatch):
    from Stellarry_GNAT.integrations import game_session as module
    session = GameSession(tmp_path)
    game = tmp_path / "NMS.exe"
    game.write_bytes(b"fixture")
    monkeypatch.setattr(module, "SUPPORTED_BUILDS", {
        module._digest(game): "adaptive_v7x_36c0"})
    session._locate_unchecked = Mock(return_value=(123, game))
    session._prepare_package = Mock(return_value=123)
    assert session.prepare() == 123
    assert session._prepare_package.call_args.kwargs["restore_enabled"] is False
