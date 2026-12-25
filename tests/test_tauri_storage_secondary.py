import json
import shutil
from pathlib import Path

import pytest

from Stellarry_GNAT.web import server_core
from Stellarry_GNAT.framework.secondary_filters import stored_decision
from Stellarry_GNAT.framework.secondary_filters import load_secondary_filter
from Stellarry_GNAT.framework.template_registry import FrameworkRegistry
from Stellarry_GNAT.user_data.database import SurveyDatabase


def test_secondary_short_circuits_missing_fields():
    rule = {"all": [{"field": "score", "op": "gte", "value": 110},
                    {"field": "lush_hqtree_numbers", "op": "subset", "value": [1, 2]}]}
    assert stored_decision(rule, {"score": 80}) is False
    assert stored_decision(rule, {"score": 120}) is None
    assert stored_decision(rule, {"score": 120, "lush_hqtree_numbers": [1]}) is True


def test_new_chinese_templates_and_canonical_import(tmp_path):
    registry = FrameworkRegistry(tmp_path / "builtins", tmp_path / "imported")
    path = tmp_path / "primary.txt"
    path.write_text("类型：筛选器\n编号：test.primary\n名称：测试一次筛选\n评分版本：*\n条件：\n评分>=110；乐土类型=浮花\n", encoding="utf-8")
    item = registry.import_file(path, "filter")
    assert item.path.suffix == ".json"
    assert item.data["rule"]["all"][0] == {"field": "score", "op": "gte", "value": 110}
    secondary = tmp_path / "secondary.txt"
    secondary.write_text("类型：二次筛选器\n编号：test.secondary\n名称：测试二次筛选\n评分版本：v1.6.8\n一次筛选器：test.primary\n条件：\n评分>=115；标B树号排除：(27-45,57-64)\n", encoding="utf-8")
    loaded = load_secondary_filter(secondary, scoring_profile="v1.6.8", primary_filter="test.primary")
    assert len(loaded.rule["all"][1]["value"]) == 27


def test_migration_secondary_isolation_and_restart(tmp_path, monkeypatch):
    root = tmp_path / "project"
    data = root / "user_data"
    data.mkdir(parents=True)
    original = Path(__file__).resolve().parents[1]
    for kind in ("scoring", "filters"):
        shutil.copytree(original / "framework" / kind, root / "framework_templates" / kind)
    monkeypatch.setattr(server_core, "data_directory", lambda: data)
    monkeypatch.setattr(server_core, "database_path", lambda: data / "survey.db")
    legacy = SurveyDatabase(data / "survey.db")
    rows = [{"portal": f"{slot+1}092FC199985", "slot": slot, "planet_size": 2,
             "position": {"x": 1, "y": 2, "z": 3},
             "generation": {"score": score, "grade": "S", "category": "浮花"}}
            for slot, score in enumerate([80, 120])]
    legacy.reserve(0, "1092FC199985")
    legacy.commit(0, "1092FC199985", rows)
    legacy.close()
    state = server_core.State(root)
    try:
        state.agreement.accept("我已确认并同意协议")
        assert state.settings["language"] == "zh-CN"
        state.save_settings({"language": "en"})
        with pytest.raises(ValueError, match="语言"):
            state.save_settings({"language": "invalid"})
        primary = state.database.path
        assert primary.parts[-2] == "Nromal"
        assert primary.name == "finder.sqlite3"
        assert len(state.database.recent(limit=None)) == 2
        profile = state.settings["scoring_profile"]
        filter_id = state.settings["search_filter"]
        path = tmp_path / "secondary.json"
        path.write_text(json.dumps({"schema": "stellarry-gnat-secondary-filter-v1",
            "id": "test.high", "label": "高分结果", "scoring_profile": profile,
            "primary_filter": filter_id, "rule": {"field": "score", "op": "gte", "value": 110}}), encoding="utf-8")
        result = state.import_secondary_template({"path": str(path)})
        assert result["template"]["id"] == "test.high"
        state.save_settings({"secondary_filter": "test.high", "secondary_enabled": True})
        assert state.database.path.parent.name == "高分结果"
        state.start_secondary_filter()
        state.secondary_thread.join(timeout=10)
        assert not state.secondary_progress["running"]
        assert not state.secondary_progress["error"]
        assert len(state.database.recent(limit=None)) == 1
        assert state.database.recent()[0]["generation"]["score"] == 120
        state.save_settings({"secondary_enabled": False})
        assert state.database.path == primary
        assert len(state.database.recent(limit=None)) == 2
        state.save_settings({"secondary_enabled": True})
    finally:
        state.close()
    resumed = server_core.State(root)
    try:
        resumed.agreement.accept("I agree to the terms")
        assert resumed.settings["language"] == "en"
        assert resumed.settings["secondary_enabled"]
        assert len(resumed.database.recent(limit=None)) == 1
        resumed.delete_secondary_template("test.high")
        assert not resumed.secondary_filters()
        assert resumed.database.path == primary
        assert len(resumed.database.recent(limit=None)) == 2
        assert (data / "survey.db").is_file()
    finally:
        resumed.close()
