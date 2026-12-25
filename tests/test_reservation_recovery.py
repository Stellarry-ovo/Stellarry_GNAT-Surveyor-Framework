from __future__ import annotations

from Stellarry_GNAT.user_data.database import SurveyDatabase


def _planet(portal: str, system: str = "000100000001") -> dict:
    return {
        "portal": portal,
        "slot": 0,
        "planet_size": 1,
        "position": {"x": 1.0, "y": 2.0, "z": 3.0},
        "generation": {"category": "标A"},
    }


def test_incomplete_reservation_is_replayed_and_commit_clears_metadata(tmp_path):
    db = SurveyDatabase(tmp_path / "survey.db")
    try:
        assert db.reserve(
            0,
            "000100000001",
            {"required_fields": ["category"], "sha256": "abc"},
            "random",
        )
        pending = db.pending_systems(0)
        assert len(pending) == 1
        assert pending[0]["system_portal"] == "000100000001"
        assert pending[0]["pending_plan"]["required_fields"] == ["category"]
        assert pending[0]["recovery_source"] == "random"

        db.update_pending_plan(
            0, "000100000001", {"required_fields": ["grass"]}, "recovery",
        )
        pending = db.pending_systems(0)
        assert pending[0]["pending_plan"] == {"required_fields": ["grass"]}
        assert pending[0]["recovery_source"] == "recovery"

        db.commit_batch([(0, "000100000001", [_planet("000100000001")])])
        assert db.pending_systems(0) == []
        row = db.recent(galaxy_index=0, limit=1)[0]
        assert row["portal"] == "000100000001"
    finally:
        db.close()


def test_reserve_many_is_atomic_and_returns_only_new_coordinates(tmp_path):
    db = SurveyDatabase(tmp_path / "survey.db")
    try:
        first = db.reserve_many(
            0,
            ["000100000001", "000100000002", "000100000001"],
            {"required_fields": ["category"]},
        )
        assert first == ["000100000001", "000100000002"]
        second = db.reserve_many(
            0, ["000100000001", "000100000003"],
            {"required_fields": ["category"]},
        )
        assert second == ["000100000003"]
        assert [item["system_portal"] for item in db.pending_systems(0)] == [
            "000100000001", "000100000002", "000100000003",
        ]
    finally:
        db.close()
