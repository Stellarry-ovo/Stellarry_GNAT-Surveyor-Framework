"""Keep published examples aligned with the actual template readers."""
import json
import re
from pathlib import Path

from Stellarry_GNAT.framework.template_registry import FrameworkRegistry
from Stellarry_GNAT.framework.secondary_filters import load_secondary_filter

ROOT = Path(__file__).resolve().parents[1] / 'docs'


def test_chinese_documentation_examples(tmp_path):
    text = (ROOT / "评分版本与筛选器模板制作教程.txt").read_text(encoding="utf-8-sig")
    registry = FrameworkRegistry(tmp_path / "builtins", tmp_path / "imported")
    for kind, start, end in [
        ("scoring", "类型=评分版本", "评分模板规则："),
        ("filter", "类型=筛选器", "筛选模板规则："),
    ]:
        example = start + text.split(start, 1)[1].split(end, 1)[0]
        path = tmp_path / f"{kind}.txt"
        path.write_text(example.strip(), encoding="utf-8")
        registry.validate_file(path, kind)
    simple = re.search(r"类型：二次筛选器\n.*?\n评分>=110", text, re.S).group()
    combined = re.search(r"类型：二次筛选器\n编号：secondary.yellow.green.*?\n草色族=Yellow,草色族=Green；评分>=110", text, re.S).group()
    for index, example in enumerate([simple, combined]):
        path = tmp_path / f"secondary{index}.txt"
        path.write_text(example, encoding="utf-8")
        load_secondary_filter(path, scoring_profile="v2.0", primary_filter="universal.no_filter")


def test_json_documentation_examples(tmp_path):
    text = (ROOT / "JSON评分版本与筛选器制作教程.txt").read_text(encoding="utf-8-sig")
    registry = FrameworkRegistry(tmp_path / "builtins", tmp_path / "imported")
    count = 0
    for match in re.finditer(r"(?m)^\{\s*\n\s*\"schema\"", text):
        data, _ = json.JSONDecoder().raw_decode(text[match.start():])
        path = tmp_path / f"example{count}.json"
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        if data["schema"] == "stellarry-gnat-secondary-filter-v1":
            load_secondary_filter(path, scoring_profile="v2.0", primary_filter="universal.no_filter")
        else:
            registry.validate_file(path, "scoring" if "scoring" in data["schema"] else "filter")
        count += 1
    assert count == 5


def test_release_instructions_are_current():
    for filename in ["README.md", "详细使用说明.txt"]:
        text = (ROOT / filename).read_text(encoding="utf-8-sig")
        assert "Stellarry_GNAT.runtime.exe" not in text
        assert "仅作兼容" not in text
        assert "开始二次筛选" in text
        assert "Nromal" in text


def test_license_and_usage_notice_are_linked_from_readme():
    root = Path(__file__).resolve().parents[1]
    readme = (root / "docs" / "README.md").read_text(encoding="utf-8-sig")
    assert "[LICENSE](LICENSE)" in readme
    assert "[USE_NOICE.md](USE_NOICE.md)" in readme
    assert (root / "LICENSE").is_file()
    assert (root / "USE_NOICE.md").is_file()
    assert (root / "docs" / "LICENSE").is_file()
    assert (root / "docs" / "USE_NOICE.md").is_file()


def test_source_release_excludes_local_assistant_and_internal_notes():
    root = Path(__file__).resolve().parents[1]
    script = (root / "tools" / "package_source_release.ps1").read_text(
        encoding="utf-8-sig"
    )
    for marker in (
        "AGENTS.md", "CLAUDE.md", "GEMINI.md", "COPILOT.md", "SKILL.md",
        ".cursorrules", ".codex", ".claude", ".cursor", "prompts",
        "handoff", "_tmp", "docs/当前版本.*审计",
    ):
        assert marker in script
