from pathlib import Path

import pytest

from Stellarry_GNAT.framework.template_registry import (
    FrameworkRegistry,
    TemplateValidationError,
    _FLAG_NAMES,
    score_flag_bit,
)


ROOT = Path(__file__).resolve().parents[1]


def registry(tmp_path: Path) -> FrameworkRegistry:
    return FrameworkRegistry(ROOT / "framework", tmp_path / "user")


def test_builtin_chinese_txt_templates_load(tmp_path: Path) -> None:
    items = registry(tmp_path)
    scoring_ids = {item.id for item in items.list("scoring")}
    assert "v2.0" in scoring_ids
    assert scoring_ids <= {"v1.6.7", "v1.6.8", "v2.0"}
    assert {item.id for item in items.list("filter")} == {"universal.no_filter"}
    assert all(item.path.suffix == (".json" if item.id == "v2.0" else ".txt") for item in items.list("scoring"))
    assert all(item.path.suffix == ".txt" for item in items.list("filter"))


def test_v168_chinese_scoring_applies_flying_worm_penalty(tmp_path: Path) -> None:
    if not (ROOT / "framework/scoring/V1.6.8.txt").is_file():
        pytest.skip("旧评分模板未随发布包分发")
    items = registry(tmp_path)
    base = score_flag_bit("base")
    worm = score_flag_bit("flying_worm")
    assert items.score("v1.6.8", score_flags=base) == (25, "E")
    assert items.score("v1.6.8", score_flags=base | worm) == (-5, "E")


def test_builtin_scoring_profiles_require_every_supported_runtime_fact(tmp_path: Path) -> None:
    if not (ROOT / "framework/scoring/V1.6.7.txt").is_file():
        pytest.skip("旧评分模板未随发布包分发")
    items = registry(tmp_path)
    complete_mask = (1 << len(_FLAG_NAMES)) - 1
    assert items.required_score_flag_mask("v1.6.7") == complete_mask
    assert items.required_score_flag_mask("v1.6.8") == complete_mask


def test_import_and_delete_chinese_filter_txt(tmp_path: Path) -> None:
    source = tmp_path / "测试筛选器.txt"
    source.write_text(
        """类型=筛选器
编号=test.chinese.filter
名称=中文筛选测试
说明=测试范围与评分条件
评分版本=v1.6.8

[条件]
评分>=100
树号仅限=1-3,18,68-70
""",
        encoding="utf-8",
    )
    items = registry(tmp_path)
    imported = items.import_file(source, "filter")
    assert imported.id == "test.chinese.filter"
    assert imported.path.suffix == ".json"
    assert source.is_file()
    assert imported.path.is_file()
    items.delete("filter", imported.id)
    assert not imported.path.exists()
    assert imported.id not in {item.id for item in items.list("filter")}


def test_chinese_template_rejects_unsupported_field(tmp_path: Path) -> None:
    source = tmp_path / "invalid.txt"
    source.write_text(
        """类型=筛选器
编号=test.invalid
名称=无效测试
评分版本=*
[条件]
不存在的字段=1
""",
        encoding="utf-8",
    )
    with pytest.raises(TemplateValidationError, match="不支持筛选字段"):
        registry(tmp_path).import_file(source, "filter")


def test_natural_chinese_filter_expressions(tmp_path: Path) -> None:
    source = tmp_path / "natural.txt"
    source.write_text(
        """类型=筛选器
编号=test.natural
名称=自然中文筛选
评分版本=v1.6.8
[条件]
浮花乐土
白草或黄草黄树
树号(1-3,18,68-70)
评分>=100
""",
        encoding="utf-8",
    )
    item = registry(tmp_path).import_file(source, "filter")
    conditions = item.data["rule"]["all"]
    assert conditions[0] == {"field": "category", "op": "eq", "value": "浮花"}
    assert "any" in conditions[1]
    assert conditions[2]["value"] == [1, 2, 3, 18, 68, 69, 70]


def test_txt_type_must_match_import_target(tmp_path: Path) -> None:
    source = tmp_path / "wrong_type.txt"
    source.write_text(
        "类型=评分版本\n编号=test.wrong\n名称=错误类型\n评分版本=*\n[条件]\n始终通过\n",
        encoding="utf-8",
    )
    with pytest.raises(TemplateValidationError, match="类型"):
        registry(tmp_path).import_file(source, "filter")


def test_chinese_scoring_requires_valid_grades(tmp_path: Path) -> None:
    source = tmp_path / "invalid_score.txt"
    source.write_text(
        """类型=评分版本
编号=test.invalid.score
名称=无效评分
[评分项]
基础分+25
[等级]
S>=100
""",
        encoding="utf-8",
    )
    with pytest.raises(TemplateValidationError, match="2–10"):
        registry(tmp_path).import_file(source, "scoring")
