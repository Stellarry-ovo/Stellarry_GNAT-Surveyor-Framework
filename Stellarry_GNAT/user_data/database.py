from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any
from ..integrations.upload_status import planet_upload_fields


_DATABASE_BUSY_TIMEOUT_SECONDS = 30.0
_WAL_CHECKPOINT_TRIGGER_BYTES = 256 * 1024 ** 2
_WAL_CHECKPOINT_MIN_COMMITS = 128
_WAL_CHECKPOINT_CLOSE_TIMEOUT_SECONDS = 8.0


def _disable_checkpoint_on_close(connection: sqlite3.Connection) -> bool:
    option = getattr(sqlite3, "SQLITE_DBCONFIG_NO_CKPT_ON_CLOSE", None)
    if option is None or not hasattr(connection, "setconfig"):
        return False
    try:
        connection.setconfig(option, True)
        return bool(connection.getconfig(option))
    except (AttributeError, sqlite3.Error):
        return False


SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;
CREATE TABLE IF NOT EXISTS generated_systems(
  galaxy_index INTEGER NOT NULL,
  system_portal TEXT NOT NULL,
  reserved_at_ns INTEGER NOT NULL,
  completed INTEGER NOT NULL DEFAULT 0,
  pending_plan TEXT NOT NULL DEFAULT '{}',
  recovery_source TEXT NOT NULL DEFAULT '',
  upload_status TEXT NOT NULL DEFAULT 'PENDING_OR_UNAVAILABLE',
  upload_query_state TEXT NOT NULL DEFAULT 'PENDING',
  upload_checked_at_ns INTEGER,
  PRIMARY KEY(galaxy_index, system_portal)
);
CREATE TABLE IF NOT EXISTS planets(
  galaxy_index INTEGER NOT NULL,
  portal TEXT NOT NULL,
  system_portal TEXT NOT NULL,
  slot INTEGER NOT NULL,
  planet_size INTEGER NOT NULL,
  position_json TEXT NOT NULL,
  generation_json TEXT NOT NULL DEFAULT '{}',
  detail_json TEXT,
  detail_available INTEGER NOT NULL DEFAULT 0,
  detail_generated_at_ns INTEGER,
  seen INTEGER NOT NULL DEFAULT 0,
  generated_at_ns INTEGER NOT NULL,
  updated_at_ns INTEGER NOT NULL,
  PRIMARY KEY(galaxy_index, portal)
);
CREATE INDEX IF NOT EXISTS idx_planets_galaxy_rowid ON planets(galaxy_index, portal);
"""


class SurveyDatabase:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._lock = threading.RLock()
        self._closed = False
        self._checkpoint_condition = threading.Condition()
        self._checkpoint_stop = False
        self._checkpoint_force = False
        self._checkpoint_commit_serial = 0
        self._checkpoint_last_observed_serial = 0
        self._checkpoint_last_attempt_serial = 0
        self._checkpoint_connection: sqlite3.Connection | None = None
        self._connection = sqlite3.connect(
            path, timeout=_DATABASE_BUSY_TIMEOUT_SECONDS, check_same_thread=False,
        )
        _disable_checkpoint_on_close(self._connection)
        self._connection.execute(
            f"PRAGMA busy_timeout={int(_DATABASE_BUSY_TIMEOUT_SECONDS * 1000)}"
        )
        self._connection.execute("PRAGMA wal_autocheckpoint=0")
        self._connection.execute("PRAGMA journal_size_limit=134217728")
        self._connection.execute("PRAGMA temp_store=MEMORY")
        self._connection.execute("PRAGMA cache_size=-65536")
        self._connection.execute("PRAGMA mmap_size=268435456")
        self._connection.executescript(SCHEMA)
        columns = {
            str(row[1]) for row in self._connection.execute("PRAGMA table_info(planets)")
        }
        if "generation_json" not in columns:
            self._connection.execute(
                "ALTER TABLE planets ADD COLUMN generation_json TEXT NOT NULL DEFAULT '{}'"
            )
            self._connection.commit()
        if "seen" not in columns:
            self._connection.execute(
                "ALTER TABLE planets ADD COLUMN seen INTEGER NOT NULL DEFAULT 0"
            )
            self._connection.commit()
        if "detail_json" not in columns:
            self._connection.execute("ALTER TABLE planets ADD COLUMN detail_json TEXT")
        if "detail_available" not in columns:
            self._connection.execute(
                "ALTER TABLE planets ADD COLUMN detail_available INTEGER NOT NULL DEFAULT 0"
            )
        if "detail_generated_at_ns" not in columns:
            self._connection.execute(
                "ALTER TABLE planets ADD COLUMN detail_generated_at_ns INTEGER"
            )
        if "updated_at_ns" not in columns:
            self._connection.execute(
                "ALTER TABLE planets ADD COLUMN updated_at_ns INTEGER NOT NULL DEFAULT 0"
            )
            self._connection.execute(
                "UPDATE planets SET updated_at_ns=generated_at_ns WHERE updated_at_ns=0"
            )
        self._connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_planets_galaxy_updated "
            "ON planets(galaxy_index,updated_at_ns)"
        )
        self._connection.commit()
        system_columns = {
            str(row[1]) for row in self._connection.execute(
                "PRAGMA table_info(generated_systems)"
            )
        }
        for name, declaration in (
            ("pending_plan", "TEXT NOT NULL DEFAULT '{}'"),
            ("recovery_source", "TEXT NOT NULL DEFAULT ''"),
            ("upload_status", "TEXT NOT NULL DEFAULT 'PENDING_OR_UNAVAILABLE'"),
            ("upload_query_state", "TEXT NOT NULL DEFAULT 'PENDING'"),
            ("upload_checked_at_ns", "INTEGER"),
        ):
            if name not in system_columns:
                self._connection.execute(
                    f"ALTER TABLE generated_systems ADD COLUMN {name} {declaration}"
                )
        self._connection.commit()
        self._checkpoint_thread = threading.Thread(
            target=self._checkpoint_worker,
            name="surveyor-sqlite-checkpoint",
            daemon=True,
        )
        self._checkpoint_thread.start()

    def _checkpoint_worker(self) -> None:
        connection: sqlite3.Connection | None = None
        try:
            connection = sqlite3.connect(
                self.path, timeout=0.1, check_same_thread=False,
            )
            _disable_checkpoint_on_close(connection)
            connection.execute("PRAGMA busy_timeout=100")
            connection.execute("PRAGMA synchronous=NORMAL")
            connection.execute("PRAGMA wal_autocheckpoint=0")
            connection.execute("PRAGMA journal_size_limit=134217728")
            with self._checkpoint_condition:
                self._checkpoint_connection = connection
                self._checkpoint_condition.notify_all()
            while True:
                with self._checkpoint_condition:
                    self._checkpoint_condition.wait_for(
                        lambda: (
                            self._checkpoint_stop
                            or self._checkpoint_force
                            or self._checkpoint_commit_serial
                            > self._checkpoint_last_observed_serial
                        )
                    )
                    stop = self._checkpoint_stop
                    force = self._checkpoint_force
                    serial = self._checkpoint_commit_serial
                    self._checkpoint_last_observed_serial = serial
                    self._checkpoint_force = False
                try:
                    wal_bytes = os.path.getsize(f"{self.path}-wal")
                except OSError:
                    wal_bytes = 0
                should_checkpoint = (not stop) and (force or (
                    wal_bytes >= _WAL_CHECKPOINT_TRIGGER_BYTES
                    and serial - self._checkpoint_last_attempt_serial
                    >= _WAL_CHECKPOINT_MIN_COMMITS
                ))
                if should_checkpoint:
                    self._checkpoint_last_attempt_serial = serial
                    try:
                        connection.execute("PRAGMA wal_checkpoint(PASSIVE)").fetchone()
                    except sqlite3.Error:
                        pass
                if stop:
                    return
        finally:
            with self._checkpoint_condition:
                self._checkpoint_connection = None
                self._checkpoint_condition.notify_all()
            if connection is not None:
                connection.close()

    def _notify_commit(self) -> None:
        with self._checkpoint_condition:
            self._checkpoint_commit_serial += 1
            if self._checkpoint_commit_serial % _WAL_CHECKPOINT_MIN_COMMITS == 0:
                self._checkpoint_condition.notify_all()

    def request_background_checkpoint(self) -> None:
        if self._closed:
            return
        with self._checkpoint_condition:
            self._checkpoint_force = True
            self._checkpoint_condition.notify_all()

    def reserve(
        self,
        galaxy_index: int,
        system_portal: str,
        pending_plan: dict[str, Any] | None = None,
        recovery_source: str = "random",
    ) -> bool:
        with self._lock:
            try:
                cursor = self._connection.execute(
                    "INSERT OR IGNORE INTO generated_systems("
                    "galaxy_index,system_portal,reserved_at_ns,completed,"
                    "pending_plan,recovery_source) VALUES(?,?,?,0,?,?)",
                    (
                        int(galaxy_index), system_portal, time.time_ns(),
                        json.dumps(pending_plan or {}, ensure_ascii=False, sort_keys=True),
                        str(recovery_source or "random"),
                    ),
                )
                inserted = cursor.rowcount == 1
                if inserted:
                    self._connection.commit()
                else:
                    # A duplicate is a read-only no-op. Avoid an unnecessary
                    # SQLite commit and checkpoint notification for every
                    # already-reserved random candidate.
                    self._connection.rollback()
            except BaseException:
                self._connection.rollback()
                raise
        if inserted:
            self._notify_commit()
        return inserted

    def reserve_many(
        self,
        galaxy_index: int,
        system_portals: list[str],
        pending_plan: dict[str, Any] | None = None,
        recovery_source: str = "random",
    ) -> list[str]:
        """Reserve a batch in one transaction and return newly inserted portals."""
        if not system_portals:
            return []
        payload = json.dumps(pending_plan or {}, ensure_ascii=False, sort_keys=True)
        inserted: list[str] = []
        with self._lock:
            try:
                for portal in dict.fromkeys(map(str, system_portals)):
                    cursor = self._connection.execute(
                        "INSERT OR IGNORE INTO generated_systems("
                        "galaxy_index,system_portal,reserved_at_ns,completed,"
                        "pending_plan,recovery_source) VALUES(?,?,?,0,?,?)",
                        (
                            int(galaxy_index), portal, time.time_ns(), payload,
                            str(recovery_source or "random"),
                        ),
                    )
                    if cursor.rowcount == 1:
                        inserted.append(portal)
                self._connection.commit()
            except BaseException:
                self._connection.rollback()
                raise
        if inserted:
            self._notify_commit()
        return inserted

    def pending_systems(
        self, galaxy_index: int, limit: int | None = None,
    ) -> list[dict[str, Any]]:
        """Return reservations that never reached a durable completed commit.

        These are intentionally retained across crashes and normal stops.  A
        later run must retry them before accepting fresh random candidates.
        """
        with self._lock:
            query = (
                "SELECT system_portal,reserved_at_ns,pending_plan,recovery_source "
                "FROM generated_systems WHERE galaxy_index=? AND completed=0 "
                "ORDER BY reserved_at_ns ASC"
            )
            parameters: tuple[Any, ...] = (int(galaxy_index),)
            if limit is not None:
                query += " LIMIT ?"
                parameters += (max(1, int(limit)),)
            rows = self._connection.execute(query, parameters).fetchall()
        pending: list[dict[str, Any]] = []
        for portal, reserved_at, plan_json, source in rows:
            try:
                plan = json.loads(plan_json or "{}")
            except (TypeError, ValueError):
                plan = {}
            pending.append({
                "system_portal": str(portal),
                "reserved_at_ns": int(reserved_at),
                "pending_plan": plan if isinstance(plan, dict) else {},
                "recovery_source": str(source or "recovery"),
            })
        return pending

    def update_pending_plan(
        self,
        galaxy_index: int,
        system_portal: str,
        pending_plan: dict[str, Any] | None = None,
        recovery_source: str = "recovery",
    ) -> None:
        with self._lock, self._connection:
            self._connection.execute(
                "UPDATE generated_systems SET pending_plan=?,recovery_source=?,"
                "reserved_at_ns=? WHERE galaxy_index=? AND system_portal=? AND completed=0",
                (
                    json.dumps(pending_plan or {}, ensure_ascii=False, sort_keys=True),
                    str(recovery_source or "recovery"), time.time_ns(),
                    int(galaxy_index), system_portal,
                ),
            )

    def commit(self, galaxy_index: int, system_portal: str, planets: list[dict[str, Any]]) -> None:
        self.commit_batch([(galaxy_index, system_portal, planets)])

    def commit_batch(
        self,
        systems: list[tuple[int, str, list[dict[str, Any]]]],
    ) -> None:
        if not systems:
            return
        with self._lock:
            try:
                now = time.time_ns()
                for galaxy_index, system_portal, planets in systems:
                    status_row = self._connection.execute(
                        "SELECT upload_status,upload_query_state,upload_checked_at_ns "
                        "FROM generated_systems WHERE galaxy_index=? AND system_portal=?",
                        (int(galaxy_index), system_portal),
                    ).fetchone() or ("PENDING_OR_UNAVAILABLE", "PENDING", None)
                    self._connection.executemany(
                        "INSERT OR IGNORE INTO planets("
                        "galaxy_index,portal,system_portal,slot,planet_size,position_json,"
                        "generation_json,generated_at_ns,updated_at_ns) "
                        "VALUES(?,?,?,?,?,?,?,?,?)",
                        [
                            (
                                int(galaxy_index), row["portal"], system_portal,
                                int(row["slot"]), int(row["planet_size"]),
                                json.dumps(row["position"], ensure_ascii=False),
                                json.dumps({
                                    **row["generation"],
                                    "system_upload_status": status_row[0],
                                    "system_upload_query_state": status_row[1],
                                    "system_upload_checked_at_ns": status_row[2],
                                }, ensure_ascii=False), now, now,
                            )
                            for row in planets
                        ],
                    )
                    self._connection.execute(
                        "UPDATE generated_systems SET completed=1,pending_plan='{}',"
                        "recovery_source='' "
                        "WHERE galaxy_index=? AND system_portal=?",
                        (int(galaxy_index), system_portal),
                    )
                self._connection.commit()
            except BaseException:
                self._connection.rollback()
                raise
        self._notify_commit()

    def update_system_upload_status(
        self, galaxy_index: int, system_portal: str, status: str,
        query_state: str, checked_at_ns: int | None = None,
    ) -> None:
        if status not in {"UPLOADED", "NOT_UPLOADED", "PENDING_OR_UNAVAILABLE"}:
            raise ValueError("无效的星系上传状态")
        checked = int(checked_at_ns) if checked_at_ns is not None else None
        with self._lock, self._connection:
            prior = self._connection.execute(
                "SELECT upload_status FROM generated_systems "
                "WHERE galaxy_index=? AND system_portal=?",
                (int(galaxy_index), system_portal),
            ).fetchone()
            if prior is None:
                return
            if (prior[0] in {"UPLOADED", "NOT_UPLOADED"}
                    and status == "PENDING_OR_UNAVAILABLE"):
                return
            self._connection.execute(
                "UPDATE generated_systems SET upload_status=?,upload_query_state=?,"
                "upload_checked_at_ns=? WHERE galaxy_index=? AND system_portal=?",
                (status, str(query_state), checked, int(galaxy_index), system_portal),
            )
            rows = self._connection.execute(
                "SELECT rowid,generation_json,detail_json FROM planets "
                "WHERE galaxy_index=? AND system_portal=?",
                (int(galaxy_index), system_portal),
            ).fetchall()
            for rowid, compact_json, detail_json in rows:
                compact = json.loads(compact_json)
                compact.update({
                    "system_upload_status": status,
                    "system_upload_query_state": str(query_state),
                    "system_upload_checked_at_ns": checked,
                })
                detail = json.loads(detail_json) if detail_json else None
                if detail is not None:
                    detail.update({
                        "system_upload_status": status,
                        "system_upload_query_state": str(query_state),
                        "system_upload_checked_at_ns": checked,
                    })
                self._connection.execute(
                    "UPDATE planets SET generation_json=?,detail_json=?,updated_at_ns=? "
                    "WHERE rowid=?",
                    (json.dumps(compact, ensure_ascii=False),
                     json.dumps(detail, ensure_ascii=False) if detail is not None else None,
                     time.time_ns(), int(rowid)),
                )

    def update_planet_upload_status(self, result: dict[str, Any]) -> None:
        """Update one exact planet only; a system record never proves its upload."""
        portal = str(result.get("system_portal", "")).upper()
        galaxy = int(result.get("galaxy_index", -1))
        if len(portal) != 12 or portal[0] == "0" or not 0 <= galaxy <= 255:
            return
        fields = planet_upload_fields(result, portal, galaxy)
        with self._lock, self._connection:
            rows = self._connection.execute(
                "SELECT rowid,generation_json,detail_json FROM planets WHERE galaxy_index=? AND portal=?",
                (galaxy, portal),
            ).fetchall()
            for rowid, compact_json, detail_json in rows:
                compact = {**json.loads(compact_json), **fields}
                detail = {**json.loads(detail_json), **fields} if detail_json else None
                self._connection.execute(
                    "UPDATE planets SET generation_json=?,detail_json=?,updated_at_ns=? WHERE rowid=?",
                    (json.dumps(compact, ensure_ascii=False),
                     json.dumps(detail, ensure_ascii=False) if detail is not None else None,
                     time.time_ns(), rowid),
                )

    def recent(
        self, limit: int | None = 200, galaxy_index: int | None = None,
        before_id: int | None = None,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        parameters: list[Any] = []
        if galaxy_index is not None:
            clauses.append("galaxy_index=?")
            parameters.append(int(galaxy_index))
        if before_id is not None:
            clauses.append("rowid<?")
            parameters.append(int(before_id))
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        limit_sql = ""
        if limit is not None:
            parameters.append(max(1, min(int(limit), 500)))
            limit_sql = " LIMIT ?"
        with self._lock:
            rows = self._connection.execute(
                "SELECT rowid,galaxy_index,portal,system_portal,slot,planet_size,position_json,"
                "generation_json,detail_json,detail_available,detail_generated_at_ns,"
                "generated_at_ns,seen "
                f"FROM planets{where} ORDER BY rowid DESC{limit_sql}", tuple(parameters),
            ).fetchall()
        return [
            self._decode_row(row)
            for row in rows
        ]

    def changed_since(
        self, galaxy_index: int, updated_after_ns: int, updated_through_ns: int,
    ) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._connection.execute(
                "SELECT rowid,galaxy_index,portal,system_portal,slot,planet_size,"
                "position_json,generation_json,detail_json,detail_available,"
                "detail_generated_at_ns,generated_at_ns,seen FROM planets "
                "WHERE galaxy_index=? AND updated_at_ns>? AND updated_at_ns<=? "
                "ORDER BY rowid DESC",
                (int(galaxy_index), int(updated_after_ns), int(updated_through_ns)),
            ).fetchall()
        return [self._decode_row(row) for row in rows]

    @staticmethod
    def _decode_row(row: tuple[Any, ...]) -> dict[str, Any]:
        compact = json.loads(row[7])
        detail = json.loads(row[8]) if row[8] else None
        legacy_detail = detail is None and "full_detail_contract" in compact
        return {
            "id": row[0], "galaxy": row[1] + 1, "portal": row[2],
            "system_portal": row[3], "slot": row[4], "planet_size": row[5],
            "position": json.loads(row[6]),
            "generation": detail if detail is not None else compact,
            "compact_generation": compact,
            "detail_available": bool(row[9]) or legacy_detail,
            "detail_generated_at_ns": row[10], "generated_at_ns": row[11],
            "seen": bool(row[12]),
        }

    def delete_records(self, galaxy_index: int, *, grade: str | None = None,
                       result_id: int | None = None, portal: str = "") -> int:
        """Delete only the requested partition, and release affected system reservations."""
        if (grade is None) == (result_id is None):
            raise ValueError("只能选择单条记录或一个等级")
        where = "galaxy_index=?"
        parameters: list[Any] = [int(galaxy_index)]
        if result_id is not None:
            where += " AND rowid=? AND portal=?"
            parameters.extend((int(result_id), str(portal).upper()))
        else:
            where += " AND json_extract(COALESCE(detail_json,generation_json),'$.grade')=?"
            parameters.append(str(grade))
        with self._lock, self._connection:
            # Keep bulk deletion in SQLite instead of materialising millions
            # of matching coordinates in Python. Both statements are atomic.
            self._connection.execute(
                "DELETE FROM generated_systems WHERE galaxy_index=? AND system_portal IN "
                f"(SELECT system_portal FROM planets WHERE {where})",
                [int(galaxy_index), *parameters],
            )
            deleted = self._connection.execute(
                f"DELETE FROM planets WHERE {where}", parameters,
            ).rowcount
        if deleted:
            self._notify_commit()
        return deleted

    def row_by_id(self, result_id: int) -> dict[str, Any] | None:
        with self._lock:
            row = self._connection.execute(
                "SELECT rowid,galaxy_index,portal,system_portal,slot,planet_size,position_json,"
                "generation_json,detail_json,detail_available,detail_generated_at_ns,"
                "generated_at_ns,seen FROM planets WHERE rowid=?",
                (int(result_id),),
            ).fetchone()
        return self._decode_row(row) if row is not None else None

    def upgrade_detail(self, result_id: int, generation: dict[str, Any]) -> dict[str, Any]:
        now = time.time_ns()
        with self._lock, self._connection:
            cursor = self._connection.execute(
                "UPDATE planets SET detail_json=?,detail_available=1,"
                "detail_generated_at_ns=?,updated_at_ns=? WHERE rowid=?",
                (json.dumps(generation, ensure_ascii=False), now, now, int(result_id)),
            )
            if cursor.rowcount != 1:
                raise KeyError("未找到对应的星球记录")
        row = self.row_by_id(result_id)
        if row is None:
            raise KeyError("完整信息写入后无法读取星球记录")
        return row

    def mark_seen(self, result_id: int) -> None:
        with self._lock, self._connection:
            self._connection.execute(
                "UPDATE planets SET seen=1,updated_at_ns=? WHERE rowid=?",
                (time.time_ns(), int(result_id)),
            )

    def stats(self, galaxy_index: int | None = None) -> dict[str, int]:
        with self._lock:
            if galaxy_index is None:
                systems = self._connection.execute(
                    "SELECT COUNT(*) FROM generated_systems WHERE completed=1"
                ).fetchone()[0]
                planets = self._connection.execute("SELECT COUNT(*) FROM planets").fetchone()[0]
            else:
                galaxy = int(galaxy_index)
                systems = self._connection.execute(
                    "SELECT COUNT(*) FROM generated_systems "
                    "WHERE completed=1 AND galaxy_index=?", (galaxy,),
                ).fetchone()[0]
                planets = self._connection.execute(
                    "SELECT COUNT(*) FROM planets WHERE galaxy_index=?", (galaxy,),
                ).fetchone()[0]
        return {"systems": int(systems), "planets": int(planets)}

    def close(self) -> None:
        if self._closed:
            return
        with self._checkpoint_condition:
            self._checkpoint_force = True
            self._checkpoint_stop = True
            self._checkpoint_condition.notify_all()
        self._checkpoint_thread.join(timeout=_WAL_CHECKPOINT_CLOSE_TIMEOUT_SECONDS)
        if self._checkpoint_thread.is_alive():
            with self._checkpoint_condition:
                checkpoint_connection = self._checkpoint_connection
            if checkpoint_connection is not None:
                checkpoint_connection.interrupt()
            self._checkpoint_thread.join(timeout=1.0)
        if self._checkpoint_thread.is_alive():
            raise TimeoutError("后台 SQLite checkpoint 未能停止")
        with self._lock:
            try:
                self._connection.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
            except sqlite3.Error:
                pass
            self._connection.close()
            self._closed = True
