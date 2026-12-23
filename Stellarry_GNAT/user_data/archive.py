"""Archive operations on the active branch. Never activate imported scan progress."""
from contextlib import closing
from datetime import datetime
import json
import hashlib
from pathlib import Path
import re
import sqlite3
import time

from .workbook import workbook_bytes
from ..framework.conditions import MissingFacts
from ..framework.scoring_systems import score_system


def identity(row):
    galaxy, portal = int(row["galaxy"]), str(row["portal"]).upper()
    if not 1 <= galaxy <= 256 or not re.fullmatch("[1-6][0-9A-F]{11}", portal):
        raise ValueError("周目或星球坐标无效")
    return galaxy - 1, portal


def favorites(db, payload):
    with db._lock, db._connection as con:
        con.execute("""CREATE TABLE IF NOT EXISTS coordinate_favorites(
            galaxy_index INTEGER, portal TEXT, snapshot TEXT NOT NULL,
            PRIMARY KEY(galaxy_index,portal))""")
        action = payload.get("action", "list")
        if action == "list":
            return [json.loads(r[0]) for r in con.execute("SELECT snapshot FROM coordinate_favorites ORDER BY rowid")]
        row = payload["row"]
        key = identity(row)
        if action == "remove":
            con.execute("DELETE FROM coordinate_favorites WHERE galaxy_index=? AND portal=?", key)
        elif action in ("add", "update"):
            previous = con.execute("SELECT snapshot FROM coordinate_favorites WHERE galaxy_index=? AND portal=?", key).fetchone()
            if action == "add" or previous:
                snapshot = dict(row, seen=True, favorite=True)
                if previous and json.loads(previous[0]).get("detail_available") and not row.get("detail_available"):
                    return {"favorite": True}
                con.execute("""INSERT INTO coordinate_favorites VALUES(?,?,?) ON CONFLICT(galaxy_index,portal)
                    DO UPDATE SET snapshot=excluded.snapshot""", (*key, json.dumps(snapshot, ensure_ascii=False)))
        return {"favorite": bool(con.execute("SELECT 1 FROM coordinate_favorites WHERE galaxy_index=? AND portal=?", key).fetchone())}


def export(db, payload):
    rows = favorites(db, {}) if payload.get("favorites") else reversed(db.recent(limit=None, galaxy_index=int(payload["galaxy"])-1))
    def records():
        for row in rows:
            g = row["generation"]
            if not payload.get("favorites") and payload.get("grade") and g.get("grade") != payload["grade"]:
                continue
            yield dict(planet_name=g.get("default_procedural_planet_name") or g.get("planet_name") or "未命名星球",
                       score=g.get("score"), grade=g.get("grade",""), category=g.get("category",""),
                       scoring_system_label=g.get("scoring_system_label",""), galaxy=row["galaxy"], portal=row["portal"],
                       found_at=datetime.fromtimestamp(row["generated_at_ns"]/1e9).isoformat(" ", "seconds"))
    return workbook_bytes(list(records()))


def matching_databases(db, directory):
    """Only inspect known branch locations; never crawl unrelated directories."""
    root = Path(directory).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("请选择旧勘测器文件夹")
    branch = Path(*db.path.parts[-5:])
    candidates = {}
    for base in (root / "user_data", root):
        for index in range(len(branch.parts)):
            relative = Path(*branch.parts[index:])
            path = base / relative
            if not path.is_file() or path.samefile(db.path):
                continue
            resolved = path.resolve()
            if resolved.is_relative_to(root) and resolved.parts[-4:] == db.path.parts[-4:]:
                candidates[resolved] = str(resolved.relative_to(root))
    return [{"path":str(path), "label":label} for path, label in candidates.items()]


def merge(db, source, settings, report=lambda percent, stage: None):
    report(2, "核对数据库")
    path = Path(source).resolve(strict=True)
    if path.samefile(db.path) or path.suffix.lower() not in {".db", ".sqlite", ".sqlite3"}:
        raise ValueError("请选择其他勘测器数据库")
    if path.name == "finder.sqlite3" and path.parent.parts[-3:] != db.path.parent.parts[-3:]:
        raise ValueError("请先切换到相同的评分版本、筛选器和二筛目录")
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)) as src, db._lock, db._connection as con:
        src.execute("PRAGMA trusted_schema=OFF")
        src.execute("PRAGMA query_only=ON")
        src.execute("BEGIN")
        if not src.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='planets'").fetchone():
            raise ValueError("不支持此数据库格式，请选择勘测器的 finder.sqlite3")
        report(5, "检查旧数据库完整性")
        if src.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise ValueError("旧数据库完整性校验失败，已停止导入")
        total = src.execute("SELECT COUNT(*) FROM planets").fetchone()[0]
        rows = src.execute("""SELECT galaxy_index,portal,system_portal,slot,planet_size,position_json,
                generation_json,detail_json,detail_available,detail_generated_at_ns,seen,generated_at_ns FROM planets""")
        added, skipped, imported_favorites = _merge_records(src, con, rows, total, settings, report)
        report(99, "写入当前数据库")
        con.commit()
        con.execute("PRAGMA wal_checkpoint(FULL)").fetchone()
    return {"added":added, "skipped":skipped, "favorites":imported_favorites,
            "destination":str(db.path)}


def _merge_records(src, con, rows, total, settings, report):
    added = skipped = imported_favorites = 0
    report(10, "合并收录记录")
    for index, row in enumerate(rows, 1):
        if index % 256 == 0 or index == total:
            report(10 + 84 * index // total, f"合并收录记录 {index} / {total}")
        identity({"galaxy":row[0]+1, "portal":row[1]})
        if row[2][1:] != row[1][1:] or row[3] != int(row[1][0])-1:
            raise ValueError("记录与星系或星球序号不符，已取消导入")
        g = json.loads(row[6])
        if any(g.get(k) != settings[k] for k in ("scoring_profile","search_filter")):
            skipped += 1
            continue
        if not isinstance(json.loads(row[5]), dict) or (row[7] and not isinstance(json.loads(row[7]), dict)):
            raise ValueError("星球信息格式不正确")
        count = con.execute("""INSERT OR IGNORE INTO planets(galaxy_index,portal,system_portal,slot,planet_size,
            position_json,generation_json,detail_json,detail_available,detail_generated_at_ns,seen,generated_at_ns,
            updated_at_ns) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""", (*row,time.time_ns())).rowcount
        added += count
        skipped += 1-count
    report(97, "合并收藏")
    if src.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='coordinate_favorites'").fetchone():
        con.execute("""CREATE TABLE IF NOT EXISTS coordinate_favorites(
            galaxy_index INTEGER, portal TEXT, snapshot TEXT NOT NULL,
            PRIMARY KEY(galaxy_index,portal))""")
        for galaxy, portal, snapshot in src.execute("SELECT galaxy_index,portal,snapshot FROM coordinate_favorites"):
            item = json.loads(snapshot)
            if identity(item) != (galaxy, portal) or not isinstance(item.get("generation"), dict):
                raise ValueError("收藏信息与坐标不匹配，已取消导入")
            if any(item["generation"].get(k, settings[k]) != settings[k]
                   for k in ("scoring_profile", "search_filter")):
                continue
            imported_favorites += con.execute(
                "INSERT OR IGNORE INTO coordinate_favorites(galaxy_index,portal,snapshot) VALUES(?,?,?)",
                (galaxy, portal, snapshot)).rowcount
    return added, skipped, imported_favorites


_SCORE_KEYS = ("score", "grade", "scoring_profile", "scoring_system", "scoring_system_label",
               "scoring_tag", "scoring_tag_color", "scoring_breakdown", "available_scoring_systems")


def _snapshot(item):
    return {key: item[key] for key in _SCORE_KEYS}


def switch_score(state, payload):
    db = state.database
    row = dict(payload["row"])
    key = identity(row)
    requested = payload["system"]
    writer = getattr(getattr(state, "scanner", None), "_writer_thread", None)
    if writer and writer.is_alive():
        raise ValueError("请等待勘测记录写入完成")
    profile = state.settings["scoring_profile"]
    data = state.framework.get("scoring", profile).data
    bands = state.settings["grade_scheme"]
    if requested not in {s["id"] for s in data.get("scoring_systems", ())}:
        raise ValueError("当前版本不包含所选评分体系")
    temporary = row.get("preview") or row.get("favorite")
    stored = row if temporary else db.row_by_id(row["id"])
    if not stored or identity(stored) != key or stored["generation"].get("scoring_profile", profile) != profile:
        raise ValueError("记录已变更，请刷新")
    digest = hashlib.sha256(json.dumps([data, bands], sort_keys=True, ensure_ascii=False,
                                       separators=(",", ":")).encode()).hexdigest()
    compact = dict(stored.get("compact_generation") or {})
    facts = {**compact, **stored["generation"]}
    cache = facts.get("_system_cache", {})
    scores = dict(cache["scores"]) if cache.get("digest") == digest else {}
    current = facts.get("scoring_system")
    if current and current not in scores and current != requested:
        try:
            scores[current] = _snapshot(score_system(data, dict(facts), bands, current))
        except ValueError:
            # A previous template may have renamed a system or used other facts.
            pass
    if requested not in scores:
        try:
            scored = state.score_runtime_planet(dict(facts), requested)
        except MissingFacts:
            preview = state.preview_coordinate({"portal":key[1], "galaxy":key[0]+1}, requested=requested)["row"]
            if identity(preview) != key or preview["generation"].get("scoring_system") != requested:
                raise ValueError("预览返回的周目、坐标或评分体系不匹配")
            scored = preview["generation"]
        scores[requested] = _snapshot(scored)
    result = scores[requested]
    cache = {"digest":digest, "scores":scores}
    if temporary:
        row["generation"] = {**stored["generation"], **result, "_system_cache":cache}
        if row.get("favorite"):
            favorites(db, {"row": row, "action": "update"})
        return row
    with db._lock, db._connection as con:
        latest = db.row_by_id(row["id"])
        if (not latest or identity(latest) != key or latest["generated_at_ns"] != stored["generated_at_ns"]
                or latest["detail_generated_at_ns"] != stored["detail_generated_at_ns"]
                or state.database is not db or state.settings["scoring_profile"] != profile):
            raise ValueError("记录已变更，请刷新")
        compact = {**latest["compact_generation"], **result, "_system_cache":cache}
        detail = {**latest["generation"], **result} if latest["detail_available"] else None
        con.execute("UPDATE planets SET generation_json=?,detail_json=?,updated_at_ns=? WHERE rowid=?",
                    (json.dumps(compact),json.dumps(detail) if detail else None,time.time_ns(),row["id"]))
    db._notify_commit()
    return state.present_result(db.row_by_id(row["id"]))
