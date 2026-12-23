from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from Stellarry_GNAT.user_data.database import SurveyDatabase
from Stellarry_GNAT.framework.runtime_field_plan import compact_runtime_result
from Stellarry_GNAT.web.server_core import State


def main() -> int:
    parser = argparse.ArgumentParser(description="验证当前游戏结果的数据库持久化闭环")
    parser.add_argument("portal", nargs="?", default="2092FC199985")
    parser.add_argument("--galaxy", type=int, default=1)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    portal = args.portal.strip().upper()
    if len(portal) != 12 or any(character not in "0123456789ABCDEF" for character in portal):
        parser.error("portal 必须是 12 位十六进制坐标")
    if not 1 <= args.galaxy <= 256:
        parser.error("galaxy 必须在 1 到 256 之间")

    state = State(ROOT)
    try:
        preview = state.preview_coordinate({"portal": portal, "galaxy": args.galaxy})
        row = preview["row"]
        generation = row["generation"]
        required = (
            "score", "grade", "category", "full_detail_contract",
            "score_flags", "score_flags_known_mask",
        )
        missing = [name for name in required if name not in generation]
        if missing:
            raise RuntimeError(f"当前游戏结果缺少字段：{'、'.join(missing)}")
        detail_groups = generation["full_detail_contract"].get("groups", [])
        if not detail_groups:
            raise RuntimeError("当前游戏结果没有生成可展示的详细信息分组")

        system_portal = "1" + portal[1:]
        with tempfile.TemporaryDirectory(prefix="surveyor-runtime-db-") as directory:
            database_path = Path(directory) / "survey.db"
            database = SurveyDatabase(database_path)
            if not database.reserve(args.galaxy - 1, system_portal):
                raise RuntimeError("首次数据库预留失败")
            database.commit(args.galaxy - 1, system_portal, [{
                "portal": row["portal"],
                "slot": row["slot"],
                "planet_size": row["planet_size"],
                "position": row["position"],
                "generation": compact_runtime_result(generation),
            }])
            before = database.recent(1)[0]
            if before["detail_available"]:
                raise RuntimeError("紧凑扫描记录被错误标记为完整详情")
            database.upgrade_detail(before["id"], generation)
            database.close()

            reopened = SurveyDatabase(database_path)
            after = reopened.recent(1)[0]
            if reopened.reserve(args.galaxy - 1, system_portal):
                raise RuntimeError("数据库重启后坐标去重状态丢失")
            if not after["detail_available"]:
                raise RuntimeError("数据库重启后完整详情升级状态丢失")
            if generation != after["generation"]:
                raise RuntimeError("数据库重启后完整信息发生变化")
            if after["seen"]:
                raise RuntimeError("未查看结果被错误标记为已查看")
            reopened.mark_seen(after["id"])
            seen = reopened.recent(1)[0]
            stats = reopened.stats()
            reopened.close()
            if not seen["seen"]:
                raise RuntimeError("已查看状态未能持久化")

        result = {
            "portal": row["portal"],
            "galaxy": row["galaxy"],
            "category": generation["category"],
            "score": generation["score"],
            "grade": generation["grade"],
            "score_flag_unknowns": generation.get("score_flag_unknowns", []),
            "detail_groups": [
                group.get("id")
                for group in detail_groups
            ],
            "database": stats,
            "seen_persisted": seen["seen"],
            "duplicate_reservation_rejected": True,
            "source": preview.get("source"),
        }
        rendered = json.dumps(result, ensure_ascii=False, indent=2)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(rendered + "\n", encoding="utf-8")
        print(rendered)
        return 0
    finally:
        state.database.close()


if __name__ == "__main__":
    raise SystemExit(main())
