"""Template and database layout shared with the desktop application's branches."""
from __future__ import annotations

import re
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path

from .template_registry import TemplateValidationError

SESSION_NAMESPACE = "game_runtime"


def folder_name(label: str) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", str(label)).strip(" .")
    if not name or name.casefold() in {"con", "prn", "aux", "nul", "normal", "nromal"}:
        raise TemplateValidationError("模板名称不能用作数据库文件夹名称")
    return name


def migrate_templates(root: Path, data: Path) -> None:
    destination = root / "framework" / "imported" / SESSION_NAMESPACE
    framework = root / "framework"
    for source_root, target_root, marker in (
        (framework, framework / SESSION_NAMESPACE, framework / ".legacy-builtins-migrated"),
        (root / "framework_templates", framework / SESSION_NAMESPACE, framework / ".legacy-builtins-migrated"),
        (data / "framework", destination, data / ".legacy-templates-migrated"),
    ):
        if marker.exists():
            continue
        if not source_root.is_dir():
            continue
        if source_root == framework:
            if not (framework / "scoring").is_dir():
                continue
            sources = (item for name in ("scoring", "filters", "examples")
                       for item in (framework / name).rglob("*"))
        else:
            sources = source_root.rglob("*")
        for source in sorted(sources):
            if source.is_symlink():
                raise RuntimeError("模板迁移不支持链接目录")
            if not source.is_file():
                continue
            target = target_root / source.relative_to(source_root)
            if target.exists():
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.touch()


def database_branch(data: Path, registry, profile: str, primary: str,
                    secondary_label: str = "") -> Path:
    score = registry.get("scoring", profile)
    filter_item = registry.get("filter", primary)
    if not filter_item.supports_scoring_profile(profile):
        raise TemplateValidationError("筛选器与评分版本不匹配")
    for kind, item in (("scoring", score), ("filter", filter_item)):
        if any(other.id != item.id and folder_name(other.label).casefold() == folder_name(item.label).casefold()
               and (kind == "scoring" or other.supports_scoring_profile(profile))
               for other in registry.list(kind)):
            raise TemplateValidationError(f"模板名称重复，不能共用数据库目录：{item.label}")
    return (data / SESSION_NAMESPACE / folder_name(score.label) / folder_name(filter_item.label)
            / (folder_name(secondary_label) if secondary_label else "Nromal") / "finder.sqlite3")


def migrate_database(source: Path, target: Path) -> None:
    """Use SQLite backup so committed WAL records are retained as well."""
    if not source.is_file() or target.exists() or source.resolve() == target.resolve():
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    backup = target.parents[4] / "migration_backups" / (source.parent.name + "_survey.sqlite3")
    backup.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".sqlite3.migrating")
    with closing(sqlite3.connect(source)) as existing:
        if not backup.exists():
            with closing(sqlite3.connect(backup)) as snapshot:
                existing.backup(snapshot)
        with closing(sqlite3.connect(temporary)) as destination:
            existing.backup(destination)
    temporary.replace(target)


def migrate_database_partitions(source: Path, data: Path, registry, profile: str, primary: str) -> None:
    if not source.is_file():
        return
    with closing(sqlite3.connect(source)) as existing:
        groups = existing.execute(
            "SELECT DISTINCT COALESCE(json_extract(generation_json,'$.scoring_profile'),?),"
            "COALESCE(json_extract(generation_json,'$.search_filter'),?) FROM planets",
            (profile, primary),
        ).fetchall() or [(profile, primary)]
    for score_id, filter_id in groups:
        try:
            target = database_branch(data, registry, score_id, filter_id)
        except (TemplateValidationError, KeyError):
            continue  # The source and migration backup retain unavailable-template records.
        if target.exists():
            continue
        migrate_database(source, target)
        with closing(sqlite3.connect(target)) as destination:
            destination.execute(
                "DELETE FROM planets WHERE COALESCE(json_extract(generation_json,'$.scoring_profile'),?) != ? "
                "OR COALESCE(json_extract(generation_json,'$.search_filter'),?) != ?",
                (profile, score_id, primary, filter_id),
            )
            destination.commit()
