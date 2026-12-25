from __future__ import annotations

import os
import json
import threading
import time
from pathlib import Path

from Stellarry_GNAT._runtime.resource_policy import RuntimePolicy
from Stellarry_GNAT.integrations.game_session import GameSession
from Stellarry_GNAT.framework.search.scanner import SurveyScanner
from Stellarry_GNAT.user_data.database import SurveyDatabase


class _BatchSession:
    def __init__(self) -> None:
        self.pid = None
        self.batch_survey_available = True
        self.batches: list[list[str]] = []
        self._timing = {"wait": 0.001, "decode": 0.001}

    @property
    def last_survey_timing(self):
        return dict(self._timing)

    def prepare(self) -> int:
        self.pid = os.getpid()
        return self.pid

    def release_survey_dispatch(self, timeout: float = 5.0) -> bool:
        return True

    def survey_system(self, *_args, **_kwargs):
        raise AssertionError("batch-capable session must not use single survey")

    def survey_systems(self, systems, galaxy_index, **_kwargs):
        self.batches.append(list(systems))
        return [
            {
                "portal": "1" + str(system)[1:],
                "galaxy_index": galaxy_index,
                "positions": [
                    {"slot": slot, "planet_size": 1, "x": 1.0, "y": 2.0, "z": 3.0}
                    for slot in range(2)
                ],
            }
            for system in systems
        ]

    def cached_planet_upload_status(self, _portal, _galaxy):
        return {}

    def cancel_pending_discovery_requests(self):
        return None

    def poll_system_upload_statuses(self):
        return []


def test_scanner_uses_native_batch_and_commits_every_system(tmp_path: Path) -> None:
    database = SurveyDatabase(tmp_path / "survey.db")
    session = _BatchSession()
    scanner = SurveyScanner(database, session, rate_limit=None)
    try:
        scanner.start(1)
        deadline = time.monotonic() + 5.0
        while scanner.state.snapshot()["systems"] < 8 and time.monotonic() < deadline:
            time.sleep(0.005)
        scanner.stop()
        state = scanner.state.snapshot()
        assert state["error"] == ""
        assert state["systems"] >= 8
        assert session.batches
        assert any(len(batch) > 1 for batch in session.batches)
        stats = database.stats(galaxy_index=0)
        assert stats["planets"] == 2 * stats["systems"]
    finally:
        scanner.stop()
        database.close()


def test_native_batch_size_scales_with_resource_pressure() -> None:
    assert SurveyScanner._native_batch_size(RuntimePolicy(4, 8, 1, "normal")) == 8
    assert SurveyScanner._native_batch_size(
        RuntimePolicy(4, 8, 1, "normal"), paced=True) == 2
    assert SurveyScanner._native_batch_size(RuntimePolicy(2, 4, 2, "medium")) == 2
    assert SurveyScanner._native_batch_size(RuntimePolicy(1, 2, 1, "high")) == 1


def test_scanner_batch_registers_each_system_with_rate_limiter(tmp_path: Path) -> None:
    database = SurveyDatabase(tmp_path / "limited.db")
    session = _BatchSession()
    scanner = SurveyScanner(database, session, rate_limit=50)
    try:
        scanner.start(1)
        deadline = time.monotonic() + 3.0
        while scanner.state.snapshot()["systems"] < 2 and time.monotonic() < deadline:
            time.sleep(0.01)
        scanner.stop()
        state = scanner.state.snapshot()
        assert state["error"] == ""
        assert state["systems"] >= 2
    finally:
        scanner.stop()
        database.close()


def test_game_session_batch_protocol_preserves_order_and_normalizes_portals(
    tmp_path: Path, monkeypatch,
) -> None:
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    session = GameSession(tmp_path, compatibility_path=tmp_path / "compatibility.json")
    session.active_runtime = runtime
    session.pid = os.getpid()
    session.batch_survey_available = True
    monkeypatch.setattr(session, "_current_pid", lambda: os.getpid())
    monkeypatch.setattr(
        session, "feature_status",
        lambda: {"survey": {"available": True, "state": "verified", "reason": ""}},
    )
    plan = {
        "schema": "stellarry-gnat-runtime-stage-plan-v1",
        "sha256": "A" * 64,
        "required_fields": ["category", "score_flags"],
        "pre_score_gates": [], "post_score_gates": [],
    }
    request = runtime / "generate_planet_positions_batch_request.json"
    response = runtime / "generate_planet_positions_batch_response.json"
    observed: dict = {}

    def fake_native() -> None:
        deadline = time.monotonic() + 2.0
        while not request.is_file() and time.monotonic() < deadline:
            time.sleep(0.001)
        payload = json.loads(request.read_text(encoding="utf-8"))
        observed.update(payload)
        items = []
        for portal in payload["portals"]:
            items.append({
                "schema_version": 3, "portal": portal,
                "planet_count": 1, "prime_planet_count": 0,
                "system_sun_count": 2,
                "system_sun_count_status": "CURRENT_GAME_NATIVE_BASE_SELECTION",
                "system_sun_count_runtime_final": 2,
                "system_sun_count_runtime_status": "CURRENT_GAME_NATIVE_CONTEXT_RESULT",
                "system_sun_count_context_override": False,
                "execution_plan_sha256": plan["sha256"],
                "positions": [{
                    "slot": 0, "planet_size": 1, "is_prime": False,
                    "x": 1.0, "y": 2.0, "z": 3.0,
                    "runtime_stage": "CATEGORY_REJECTED",
                    "full_detail_generated": False,
                    "biome": 2, "biome_subtype": 1, "descriptor_calls": [],
                }],
            })
        response.write_text(json.dumps({
            "schema_version": 3, "batch": True,
            "batch_id": payload["batch_id"], "responses": items,
        }, ensure_ascii=False), encoding="utf-8")
        request.unlink()

    worker = threading.Thread(target=fake_native, daemon=True)
    worker.start()
    results = session.survey_systems(
        ["000100000001", "000100000002"], 0,
        execution_plan=plan, timeout=2.0,
    )
    worker.join(timeout=1.0)
    assert [item["portal"] for item in results] == [
        "100100000001", "100100000002",
    ]
    assert observed["portals"] == ["100100000001", "100100000002"]
    assert observed["execution_plan"] == plan
