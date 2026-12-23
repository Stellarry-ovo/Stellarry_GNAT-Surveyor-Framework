import json
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import Mock

from Stellarry_GNAT.integrations.game_session import GameSession
from Stellarry_GNAT.integrations.upload_status import EVIDENCE, planet_upload_fields, verified_result
from Stellarry_GNAT.user_data.database import SurveyDatabase


def native_result(portal="40ED1FB427E9", galaxy=0, **kwargs):
    return dict(schema_version=2, system_portal=portal, galaxy_index=galaxy,
                evidence=EVIDENCE, status="UPLOADED", query_state="NATIVE_UPLOADED", **kwargs)


def test_success_callback_and_old_cache_cannot_prove_upload():
    assert verified_result(dict(status="UPLOADED", query_state="COMPLETED"))["status"] == "PENDING_OR_UNAVAILABLE"
    value = native_result()
    value["query_state"] = "UPLOAD_PENDING"
    assert verified_result(value)["status"] == "PENDING_OR_UNAVAILABLE"
    assert planet_upload_fields(native_result(), "30ED1FB427E9", 0)["planet_upload_status"] == "PENDING_OR_UNAVAILABLE"
    assert planet_upload_fields(native_result(), "40ED1FB427E9", 7)["planet_upload_status"] == "PENDING_OR_UNAVAILABLE"


def test_planet_update_isolated_and_unknown_replaces_wrong_legacy_claim(tmp_path):
    db = SurveyDatabase(tmp_path / "survey.db")
    try:
        for galaxy in (0, 7):
            db.reserve(galaxy, "00ED1FB427E9")
            db.commit(galaxy, "00ED1FB427E9", [dict(
                portal=f"{slot + 1:X}0ED1FB427E9", slot=slot, planet_size=2,
                position=dict(x=0, y=0, z=0), generation=dict(system_upload_status="UPLOADED"),
            ) for slot in range(4)])
        db.update_planet_upload_status(native_result())
        marked = [r for r in db.recent() if r["generation"].get("planet_upload_status") == "UPLOADED"]
        assert [(r["galaxy"], r["portal"]) for r in marked] == [(1, "40ED1FB427E9")]
        db.update_planet_upload_status(dict(system_portal="40ED1FB427E9", galaxy_index=0, status="UPLOADED"))
        assert not [r for r in db.recent() if r["generation"].get("planet_upload_status") == "UPLOADED"]
    finally:
        db.close()


def test_fresh_query_waits_for_matching_request_and_keeps_planet_key(tmp_path):
    session = GameSession(tmp_path)
    session.feature_status = Mock(return_value={"upload_status": {"available": True}})
    session.active_runtime = tmp_path / "active"
    session._current_pid = Mock(return_value=1234)
    responses = session.active_runtime / "discovery_responses"
    responses.mkdir(parents=True)
    response = responses / "000_40ED1FB427E9.json"
    response.write_text(json.dumps(native_result(request_id="old")))
    failures = []
    def reply():
        try:
            request = session.active_runtime / "discovery_requests" / response.name
            deadline = time.monotonic() + 2
            while not request.exists() and time.monotonic() < deadline:
                time.sleep(.01)
            payload = json.loads(request.read_text())
            assert payload["system_portal"] == "40ED1FB427E9"
            assert payload["planet_variant"] == 3
            result = native_result(request_id=payload["request_id"])
            result.update(status="NOT_UPLOADED", query_state="NATIVE_NOT_UPLOADED")
            temporary = response.with_suffix(".tmp")
            temporary.write_text(json.dumps(result))
            temporary.replace(response)
        except BaseException as error:
            failures.append(error)
    worker = threading.Thread(target=reply)
    worker.start()
    result = session.request_planet_upload_status("40ED1FB427E9", 0, dict(
        input_planet_seed="0x1234", input_discovery_variant=3, input_planet_class=1,
    ), force_fresh=True, timeout=3)
    worker.join()
    assert not failures
    assert result["status"] == "NOT_UPLOADED"
    assert result["request_id"] != "old"
