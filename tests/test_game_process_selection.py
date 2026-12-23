from pathlib import Path

import pytest

from Stellarry_GNAT.integrations import game_session
from Stellarry_GNAT.integrations.game_session import GameSession


def test_prepared_session_checks_selected_process_without_enumeration(tmp_path, monkeypatch):
    game = tmp_path / "NMS.exe"
    session = GameSession(tmp_path, game_executable=game, selected_pid=123)
    session.pid = 123
    monkeypatch.setattr(game_session, "_process_paths", lambda: pytest.fail("unexpected enumeration"))
    monkeypatch.setattr(game_session, "_selected_path", lambda pid: game if pid == 123 else None)
    assert session._current_pid() == 123
    assert session._locate_unchecked() == (123, game)
    for path in (tmp_path / "other" / "NMS.exe", None):
        monkeypatch.setattr(game_session, "_selected_path", lambda pid: path)
        with pytest.raises(RuntimeError, match="已退出"):
            session._locate_unchecked()
    with pytest.raises(RuntimeError, match="已退出"):
        session._current_pid()
    assert session.pid is None


def test_game_session_requires_an_explicit_process_selection(tmp_path, monkeypatch):
    monkeypatch.setattr(
        game_session,
        "_process_paths",
        lambda: [(101, Path(r"C:\Games\No Man's Sky\Binaries\NMS.exe"))],
    )
    session = GameSession(tmp_path)

    with pytest.raises(RuntimeError, match="选择游戏进程（PID）"):
        session._locate_unchecked()


def test_selected_pid_disambiguates_multiple_game_instances(tmp_path, monkeypatch):
    legacy = Path(r"I:\legacy\v6.45\Binaries\NMS.exe")
    steam = Path(r"J:\Steam\steamapps\common\No Man's Sky\Binaries\NMS.exe")
    monkeypatch.setattr(
        game_session,
        "_process_paths",
        lambda: [(30396, legacy), (29844, steam)],
    )
    session = GameSession(tmp_path, selected_pid=29844)

    assert session._locate_unchecked() == (29844, steam)


def test_selected_pid_must_still_be_running(tmp_path, monkeypatch):
    monkeypatch.setattr(
        game_session,
        "_process_paths",
        lambda: [(101, Path(r"C:\Games\No Man's Sky\Binaries\NMS.exe"))],
    )
    session = GameSession(tmp_path, selected_pid=202)

    with pytest.raises(RuntimeError, match="已退出"):
        session._locate_unchecked()


def test_game_path_constraint_must_match_selected_pid(tmp_path, monkeypatch):
    selected = Path(r"J:\Steam\steamapps\common\No Man's Sky\Binaries\NMS.exe")
    different = Path(r"I:\legacy\v6.45\Binaries\NMS.exe")
    monkeypatch.setattr(game_session, "_process_paths", lambda: [(29844, selected)])
    session = GameSession(tmp_path, game_executable=different, selected_pid=29844)

    with pytest.raises(RuntimeError, match="路径不匹配"):
        session._locate_unchecked()
