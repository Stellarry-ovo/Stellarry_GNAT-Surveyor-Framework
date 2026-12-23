"""Check compact storage and non-persistent full preview against the running game."""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from Stellarry_GNAT.framework.runtime_field_plan import compact_runtime_result
from Stellarry_GNAT.web.server_core import State


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="surveyor-lazy-detail-") as directory:
        data = Path(directory)
        with patch("Stellarry_GNAT.web.server_core.data_directory", return_value=data), \
             patch("Stellarry_GNAT.web.server_core.database_path", return_value=data / "survey.db"):
            state = State(ROOT)
            try:
                portal = "2092FC199985"
                preview = state.preview_coordinate({"portal": portal, "galaxy": 1})["row"]
                compact = compact_runtime_result(preview["generation"])
                system = "1" + portal[1:]
                state.database.reserve(0, system)
                state.database.commit(0, system, [{
                    "portal": portal, "slot": preview["slot"],
                    "planet_size": preview["planet_size"],
                    "position": preview["position"], "generation": compact,
                }])
                stored = state.database.recent(1)[0]
                if stored["detail_available"] or "full_detail_contract" in stored["generation"]:
                    raise RuntimeError("扫描结果未保持紧凑状态")
                full_preview = state.preview_coordinate({"portal": portal, "galaxy": 1})["row"]
                if not full_preview["generation"].get("full_detail_contract"):
                    raise RuntimeError("坐标预览未生成完整详情")
                stored_after = state.database.row_by_id(stored["id"])
                if stored_after is None or stored_after["detail_available"]:
                    raise RuntimeError("坐标预览不应升级紧凑数据库记录")
                print(json.dumps({
                    "portal": portal,
                    "compact_keys": sorted(compact),
                    "detail_groups": len(full_preview["generation"]["full_detail_contract"]["groups"]),
                    "database_detail_available": stored_after["detail_available"],
                    "source": "game_runtime",
                }, ensure_ascii=False, indent=2))
            finally:
                state.close()


if __name__ == "__main__":
    main()
