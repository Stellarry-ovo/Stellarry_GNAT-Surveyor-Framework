"""Capture request-owned preview inputs without moving the player or loading models."""
from __future__ import annotations

import json
from pathlib import Path

from Stellarry_GNAT.integrations.game_session import GameSession


def main() -> None:
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--appearance", action="store_true")
    parser.add_argument("--objects", action="store_true")
    parser.add_argument("--portal", default="1092FC199985")
    parser.add_argument("--galaxy-index", type=int, default=0)
    parser.add_argument("--repeat", type=int, default=1)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    isolated_root = root / "outputs/preview_descriptor_contract"
    session = GameSession(
        isolated_root,
        compatibility_path=isolated_root / "user_data/runtime_compatibility.json",
    )
    session.calibrate_current_version()
    def capture():
        return session.survey_system(args.portal, args.galaxy_index, timeout=60,
            diagnostic_capture=True, appearance_preview_diagnostic=args.appearance,
            object_preview_diagnostic=args.objects)

    result = capture()
    rows = result.get("positions", [])
    if args.appearance and result.get("appearance_preview_diagnostic") is not True:
        raise RuntimeError("当前组件未包含远程外观验证通道；不要重复注入，需游戏重启后装载新组件")
    if args.objects and result.get("object_preview_diagnostic") is not True:
        raise RuntimeError("当前组件未包含远程对象验证通道；不要重复注入，需游戏重启后装载新组件")
    if not rows or not all("creature_role_table_snapshot_hex" in row for row in rows):
        raise RuntimeError("当前游戏仍装载旧组件；请先重启游戏，不重复注入组件")
    def contract(value):
        # Raw diagnostic snapshots contain addresses and native structure
        # padding. Determinism concerns seeds, filters and selected tokens.
        return [{"seed": row.get("planet_seed"), "roles": row.get("creature_roles"),
                 "calls": [{key: (str(call.get(key, ""))[:18] if key.endswith("seed_hex")
                                  else call.get(key)) for key in (
                     "callsite_kind", "resource_path", "filter_a", "filter_b",
                     "primary_seed_hex", "secondary_seed_hex", "tokens_hex", "token_count")}
                     for call in row.get("descriptor_calls", ())]}
                for row in value.get("positions", ())]

    for _ in range(max(0, min(args.repeat, 10) - 1)):
        next_result = capture()
        if contract(result) != contract(next_result):
            raise RuntimeError("重复远程外观调用的结果不一致；拒绝发布")
    output = isolated_root / ("remote_object_appearance.json" if args.objects else
        "remote_creature_appearance.json" if args.appearance else "request_owned_inputs.json")
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"pid": session.pid, "output": str(output), "repeat": args.repeat,
                      "positions": [{"portal": row.get("portal"),
                                     "owner_bytes": len(row["planet_owner_header_snapshot_hex"]) // 2,
                                     "role_bytes": len(row["creature_role_table_snapshot_hex"]) // 2,
                                     "descriptors": len(row.get("descriptor_calls", [])),
                                     "object_descriptors": sum(call.get("callsite_kind") == 5
                                         for call in row.get("descriptor_calls", []))}
                                    for row in rows]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
