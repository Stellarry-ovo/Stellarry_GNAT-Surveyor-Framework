from Stellarry_GNAT.user_data.database import SurveyDatabase
from Stellarry_GNAT.web.server_core import State
from types import SimpleNamespace
from unittest.mock import Mock
import sqlite3
import pytest


def rows():
    return [dict(portal=f"{slot+1}00100000001", slot=slot, planet_size=2,
                 position=dict(x=1,y=2,z=3), generation=dict(grade=grade, score=100))
            for slot, grade in enumerate(("A", "S", "A"))]


def test_single_delete_and_rescan_preserve_siblings_and_other_galaxies(tmp_path):
    db = SurveyDatabase(tmp_path / "test.db")
    try:
        for galaxy in (0,7):
            assert db.reserve(galaxy, "000100000001")
            db.commit(galaxy, "000100000001", rows())
        row = db.recent(galaxy_index=0)[0]
        assert db.delete_records(0, result_id=row["id"], portal="BAD") == 0
        assert not db.reserve(0, "000100000001")
        assert db.delete_records(0, result_id=row["id"], portal=row["portal"]) == 1
        assert db.stats(0)["planets"] == 2
        assert db.stats(7)["planets"] == 3
        assert db.reserve(0, "000100000001")
        db.commit(0, "000100000001", rows())
        assert db.stats(0)["planets"] == 3
        assert len({r["portal"] for r in db.recent(galaxy_index=0)}) == 3
    finally:
        db.close()


def test_grade_deletion_matches_displayed_detail_grade_and_keeps_other_data(tmp_path):
    db = SurveyDatabase(tmp_path / "test.db")
    try:
        assert db.reserve(0,"000100000001")
        db.commit(0,"000100000001", rows())
        first = next(row for row in db.recent() if row["portal"][0] == "1")
        db.upgrade_detail(first["id"], dict(grade="S", score=110))
        assert db.delete_records(0, grade="A") == 1
        assert {r["generation"]["grade"] for r in db.recent()} == {"S"}
        assert db.reserve(0,"000100000001")
        assert db.delete_records(0, grade="missing") == 0
    finally:
        db.close()


def test_failed_deletion_rolls_back_reservation_release(tmp_path):
    db = SurveyDatabase(tmp_path / "test.db")
    try:
        db.reserve(0,"000100000001")
        db.commit(0,"000100000001",rows())
        db._connection.execute("CREATE TRIGGER fail_delete BEFORE DELETE ON planets BEGIN SELECT RAISE(ABORT,'test'); END")
        with pytest.raises(sqlite3.IntegrityError):
            db.delete_records(0, grade="A")
        assert db.stats(0)["planets"] == 3
        assert not db.reserve(0,"000100000001")
    finally:
        db.close()


def test_delete_rejects_stale_database_and_pending_writer(tmp_path):
    db = SurveyDatabase(tmp_path / "test.db")
    try:
        db.reserve(0,"000100000001")
        db.commit(0,"000100000001",rows())
        state = SimpleNamespace(database=db,
            scanner=SimpleNamespace(state=SimpleNamespace(snapshot=lambda:dict(running=False)),
                                    _writer_thread=Mock(is_alive=Mock(return_value=True))),
            secondary_progress=dict(running=False),settings=dict(grade_scheme=[dict(name="A")]))
        value = dict(database_path=str(tmp_path / "other.db"), galaxy=1, mode="grade", grade="A")
        with pytest.raises(RuntimeError, match="数据库已切换"):
            State._delete_results_locked(state,value)
        value["database_path"] = str(db.path)
        with pytest.raises(RuntimeError, match="最后一批写入"):
            State._delete_results_locked(state,value)
        assert db.stats(0)["planets"] == 3
    finally:
        db.close()
