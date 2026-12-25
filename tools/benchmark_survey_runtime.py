"""Local live-game benchmark; never changes the production rate limit."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from Stellarry_GNAT.integrations.game_session import GameSession
from Stellarry_GNAT.framework.search.scanner import SurveyScanner
from Stellarry_GNAT.user_data.database import SurveyDatabase
from Stellarry_GNAT.framework.template_registry import FrameworkRegistry
from Stellarry_GNAT.framework.intersection_plan import compile_intersection_plan
from Stellarry_GNAT.web.server_core import CATEGORIES


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=float, default=12.0)
    parser.add_argument("--production", action="store_true", help="Measure the universal Lush configuration")
    parser.add_argument("--control-test", action="store_true", help="Exercise pause, resume and stop")
    parser.add_argument("--pid", type=int, required=True, help="Explicit NMS.exe process ID")
    parser.add_argument("--compatibility", type=Path, help="Compatibility cache used by the running test build")
    parser.add_argument("--multithreading", action="store_true", help="Enable candidate preparation workers")
    parser.add_argument("--scoring", default="v2.0", help="Scoring profile used by the production filter")
    parser.add_argument(
        "--rate-limit", type=float, default=None,
        help="Measure the production scanner with a pacing limit (default: unlimited)",
    )
    args = parser.parse_args()
    benchmark_root = ROOT / ".build" / "benchmark-temp"
    benchmark_root.mkdir(parents=True, exist_ok=True)
    results = []
    modes = (("无类别门槛完整生成", None), ("单类别早退", [14]))
    if args.production:
        modes = (("通用Lush实际配置", "production"),)
    for name, subtypes in modes:
        with tempfile.TemporaryDirectory(
            prefix="surveyor-benchmark-", dir=benchmark_root,
        ) as directory:
            database = SurveyDatabase(Path(directory) / "survey.db")
            session = GameSession(
                ROOT, compatibility_path=args.compatibility,
                selected_pid=args.pid,
            )
            plan = {
                "schema": "stellarry-gnat-runtime-stage-plan-v1",
                "sha256": ("A" if subtypes is None else "B") * 64,
                "required_fields": ["category", "score_flags"],
                "pre_score_gates": [], "post_score_gates": [],
            }
            transform = lambda item: item if item.get("runtime_stage") != "CATEGORY_REJECTED" else None
            if subtypes == "production":
                registry = FrameworkRegistry(ROOT / "framework", Path(directory) / "framework")
                intersection = compile_intersection_plan(
                    registry.get("scoring", args.scoring),
                    registry.get("filter", "universal.no_filter"),
                )
                plan = intersection.runtime_request(CATEGORIES)
                def transform(item):
                    # The production server projects derived facts before
                    # scoring. Keep this benchmark on the same path instead
                    # of treating compact native records as fully projected.
                    from Stellarry_GNAT.framework.scoring_systems import project_fields
                    project_fields(item)
                    if item.get("runtime_stage") == "CATEGORY_REJECTED" or int(item.get("biome", -1)) != 0:
                        return None
                    if item.get("category") not in CATEGORIES or not intersection.accepts_before_score(item):
                        return None
                    required = registry.required_score_flag_mask(args.scoring)
                    if required & ~int(item.get("score_flags_known_mask", 0)):
                        raise RuntimeError("Native scoring fields incomplete")
                    score, grade = registry.score(
                        args.scoring,
                        score_flags=int(item["score_flags"]),
                        category=str(item["category"]),
                        context=item,
                    )
                    item.update(score=score, grade=grade, scoring_profile=args.scoring)
                    if not intersection.accepts_after_score({**item, "raw_score": score}):
                        return None
                    if score < 100:
                        return None
                    item.update(search_filter="universal.no_filter", intersection_plan_sha256=intersection.sha256)
                    return item
            elif subtypes is not None:
                plan["native_category_subtypes"] = subtypes
            timings = {"runtime_seconds": 0.0, "runtime_calls": 0, "batch_seconds": 0.0, "batch_calls": 0, "batch_systems": 0, "transform_seconds": 0.0, "transform_calls": 0, "db_seconds": 0.0, "db_calls": 0, "full_details": 0, "slow_calls": []}
            original_survey = session.survey_system
            original_survey_systems = getattr(session, "survey_systems", None)
            original_commit = database.commit_batch
            def timed_survey(*args, **kwargs):
                start = time.monotonic()
                try:
                    result = original_survey(*args, **kwargs)
                    full = sum(item.get("runtime_stage") != "CATEGORY_REJECTED" for item in result["positions"])
                    timings["full_details"] += full
                    duration = time.monotonic() - start
                    if duration >= 0.5:
                        timings["slow_calls"].append((round(duration, 3), full, len(result["positions"])))
                    return result
                finally:
                    timings["runtime_seconds"] += time.monotonic() - start
                    timings["runtime_calls"] += 1
            def timed_survey_systems(*args, **kwargs):
                start = time.monotonic()
                try:
                    result = original_survey_systems(*args, **kwargs)
                    timings["batch_systems"] += len(result)
                    timings["full_details"] += sum(
                        item.get("runtime_stage") != "CATEGORY_REJECTED"
                        for generated in result
                        for item in generated.get("positions", [])
                    )
                    return result
                finally:
                    timings["batch_seconds"] += time.monotonic() - start
                    timings["batch_calls"] += 1
            def timed_transform(item):
                start = time.monotonic()
                try:
                    return transform(item)
                finally:
                    timings["transform_seconds"] += time.monotonic() - start
                    timings["transform_calls"] += 1
            def timed_commit(*args, **kwargs):
                start = time.monotonic()
                try:
                    return original_commit(*args, **kwargs)
                finally:
                    timings["db_seconds"] += time.monotonic() - start
                    timings["db_calls"] += 1
            session.survey_system = timed_survey
            if callable(original_survey_systems):
                session.survey_systems = timed_survey_systems
            database.commit_batch = timed_commit
            scanner = SurveyScanner(
                database, session,
                transform=timed_transform,
                execution_plan=lambda: plan, rate_limit=args.rate_limit,
            )
            started = time.monotonic()
            control = {}
            try:
                scanner.start(1, multithreading=args.multithreading)
                if args.control_test:
                    time.sleep(max(1.0, args.seconds / 2))
                    scanner.pause()
                    before_pause = scanner.state.snapshot()
                    time.sleep(1.0)
                    after_pause = scanner.state.snapshot()
                    control["pause_count_stable"] = (
                        before_pause["systems"] == after_pause["systems"]
                        and before_pause["planets"] == after_pause["planets"]
                    )
                    scanner.resume()
                    time.sleep(max(1.0, args.seconds / 2))
                else:
                    time.sleep(max(1.0, args.seconds))
            finally:
                try:
                    scanner.stop()
                    state = scanner.state.snapshot()
                    results.append({
                        "mode": name, "systems": state["systems"],
                        "planets": state["planets"], "stored": database.stats()["planets"],
                        "elapsed_seconds": round(time.monotonic() - started, 2),
                        "planets_per_second": state["rate"],
                        "error": state["error"], "production_rate_limit": 50.0,
                        "batch_available": bool(getattr(session, "batch_survey_available", False)),
                        "timings": {key: round(value, 3) if isinstance(value, float) else value for key, value in timings.items()},
                        "control": control,
                    })
                finally:
                    database.close()
    print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
