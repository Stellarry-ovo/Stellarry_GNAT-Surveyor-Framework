from __future__ import annotations

import json
import hashlib
import ctypes
import os
import threading
import time
import sys
import secrets
from ctypes import wintypes
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from .. import PRODUCT_NAME, PRODUCT_VERSION
from ..framework.agreement import AgreementGate
from ..integrations.calibration_progress import run_calibration
from ..framework.template_registry import FrameworkRegistry, TemplateValidationError
from ..framework.compact_detail_projection import build_compact_detail_contract
from ..framework.intersection_plan import compile_intersection_plan
from ..framework.storage_layout import SESSION_NAMESPACE, database_branch, migrate_templates, migrate_database_partitions, folder_name
from ..framework.secondary_filters import load_secondary_filter, import_secondary_filter, supplement
from ..framework.conditions import Conditions, normalized
from ..framework.grade_predicates import lower_grade_predicates
from ..framework.scoring_systems import project_fields, runtime_fields, score_system
from ..integrations.game_session import GameSession, RestoreReloadTimeout
from ..integrations.upload_status import planet_upload_fields
from ..integrations.native_coordinate_jump import jump_to_planet_native
from ..data.runtime_detail_projection import build_full_detail_contract
from ..integrations.restore_point_service import (
    RestoreSelection, list_restore_slots, restore_names,
    discover_default_save_directory,
    inspect_restore_point,
    rewrite_restore_point,
    rollback_restore_point,
    wait_for_restore_point_commit,
)
from ..framework.search.scanner import SurveyScanner
from ..user_data.database import SurveyDatabase
from . import background


ROOT = Path(__file__).resolve().parents[2]
CATEGORIES = ["标A", "标B", "遗迹", "泡泡", "浮岛", "浮花", "巨树", "海花", "稀蘑", "繁蘑", "石头", "故障", "寄生", "沼泽", "丛林"]


def data_directory() -> Path:
    if os.environ.get("NMS_SCORE_FINDER_DATA_DIR"):
        return Path(os.environ["NMS_SCORE_FINDER_DATA_DIR"]).resolve()
    compiled = bool(getattr(sys, "frozen", False) or "__compiled__" in globals())
    if not compiled:
        return ROOT / "user_data"
    return Path(sys.argv[0]).resolve().parent / "user_data"


def database_path() -> Path:
    if os.environ.get("STELLARRY_SURVEYOR_DATABASE"):
        return Path(os.environ["STELLARRY_SURVEYOR_DATABASE"]).resolve()
    compiled = bool(getattr(sys, "frozen", False) or "__compiled__" in globals())
    if compiled:
        return Path(sys.argv[0]).resolve().parent / "survey.db"
    return ROOT / "user_data" / "survey.db"


class State:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.application_root = Path(os.environ.get("STELLARRY_PROJECT_DIR", str(root))).resolve()
        self._closing = threading.Event()
        self.token = secrets.token_urlsafe(32)
        self._close_lock = threading.Lock()
        self.data = data_directory()
        self.data.mkdir(parents=True, exist_ok=True)
        self.settings_path = self.data / "settings.json"
        self.settings = self._load_settings()
        migrate_templates(self.application_root, self.data)
        self.framework = FrameworkRegistry(self.application_root / "framework" / SESSION_NAMESPACE,
                                           self.application_root / "framework" / "imported" / SESSION_NAMESPACE)
        scoring_ids = {item.id for item in self.framework.list("scoring")}
        if self.settings["scoring_profile"] not in scoring_ids:
            self.settings["scoring_profile"] = "v2.0" if "v2.0" in scoring_ids else next(iter(scoring_ids))
            selected_scoring = self.framework.get("scoring", self.settings["scoring_profile"]).data
            self.settings["grade_scheme"] = selected_scoring["grades"]
            self.settings["minimum_score"] = int(selected_scoring.get("minimum_score", 0))
        compatible_filters = [
            item for item in self.framework.list("filter")
            if item.supports_scoring_profile(self.settings["scoring_profile"])
        ]
        if not compatible_filters:
            raise RuntimeError("当前评分版本没有可用的筛选器")
        if self.settings["search_filter"] not in {item.id for item in compatible_filters}:
            self.settings["search_filter"] = compatible_filters[0].id
        self.agreement = AgreementGate(60, self.settings["language"])
        game = self.settings.get("game_executable", "")
        self._secondary_stop = threading.Event()
        self.secondary_thread = None
        self.secondary_progress = {"running": False, "processed": 0, "accepted": 0, "error": ""}
        self._database_lock = threading.RLock()
        self._import_gate = threading.Lock()
        self.import_progress = {}
        secondary = next((item for item in self.secondary_filters()
                          if item.id == self.settings.get("secondary_filter")), None)
        if secondary is None:
            self.settings["secondary_enabled"] = False
            self.settings["secondary_filter"] = ""
        primary_target = database_branch(self.data, self.framework, self.settings["scoring_profile"], self.settings["search_filter"])
        target = database_branch(self.data, self.framework, self.settings["scoring_profile"], self.settings["search_filter"],
                                 secondary.label if secondary and self.settings.get("secondary_enabled") else "")
        legacy = database_path()
        if not legacy.is_file() and (self.application_root / "survey.db").is_file():
            legacy = self.application_root / "survey.db"
        migrate_database_partitions(legacy, self.data, self.framework,
                                    self.settings["scoring_profile"], self.settings["search_filter"])
        self.database = SurveyDatabase(target)
        self.session = GameSession(
            root, Path(game) if game else None,
            self.data / "runtime_compatibility.json",
            selected_pid=int(self.settings.get("game_process_pid") or 0) or None,
        )
        self.calibration_status: dict[str, Any] = {
            "state": "idle", "message": "尚未执行版本校准",
        }
        self._refresh_intersection_plan()
        self.scanner = SurveyScanner(
            self.database,
            self.session,
            transform=self.evaluate_runtime_planet,
            batch_transform=self.evaluate_runtime_batch,
            execution_plan=lambda: self.intersection_plan.runtime_request(
                self.settings["categories"]
            ),
            task_snapshot=lambda: {
                "scoring_profile": self.settings["scoring_profile"],
                "search_filter": self.settings["search_filter"],
                "minimum_score": int(self.settings["minimum_score"]),
                "grade_scheme": [dict(item) for item in self.settings["grade_scheme"]],
                "categories": list(self.settings["categories"]),
                "galaxy": int(self.settings["galaxy"]),
                "intersection_plan_sha256": self.intersection_plan.sha256,
            },
        )

    def _refresh_intersection_plan(self) -> None:
        self.intersection_plan = compile_intersection_plan(
            self.framework.get("scoring", self.settings["scoring_profile"]),
            self.framework.get("filter", self.settings["search_filter"]),
            self.settings["grade_scheme"],
            self.settings["minimum_score"],
        )

    def evaluate_runtime_planet(self, item: dict[str, Any]) -> dict[str, Any] | None:
        if not self._eligible(item):
            return None
        item = self.score_runtime_planet(item)
        return self._after_score(item, int(item["score"]) >= int(self.settings["minimum_score"]))

    def _eligible(self, item):
        if item.get("runtime_stage") in ("CATEGORY_REJECTED", "SCORE_REJECTED", "FILTER_REJECTED"):
            return False
        if int(item.get("biome", -1)) != 0:
            return False
        if item.get("category") not in self.settings["categories"]:
            return False
        if item.get("runtime_stage") != "FULL_DETAIL":
            project_fields(item)
        return self.intersection_plan.accepts_before_score(item)

    def evaluate_runtime_batch(self, candidates, scorer):
        items = [item for item in candidates if self._eligible(item)]
        if not items:
            return []
        data = self.framework.get("scoring", self.settings["scoring_profile"]).data
        minimum = int(self.settings["minimum_score"])
        batch = scorer.score(data, items, self.settings["grade_scheme"], minimum)
        if batch is None:
            batch = ((scored, int(scored["score"]) >= minimum)
                     for scored in map(self.score_runtime_planet, items))
        return [self._after_score(item, passed) for item, passed in batch]

    def _after_score(self, item, passed):
        context = {
            **item, "raw_score": item["score"],
        }
        if not self.intersection_plan.accepts_after_score(context):
            return None
        if not passed:
            return None
        item["search_filter"] = self.settings["search_filter"]
        item["intersection_plan_sha256"] = self.intersection_plan.sha256
        return item

    def score_runtime_planet(self, item: dict[str, Any], requested=None) -> dict[str, Any]:
        profile = self.framework.get("scoring", self.settings["scoring_profile"])
        if profile.data.get("scoring_systems") or any(
            not field.startswith("flags.") and field != "category" for field in profile.data["required_fields"]
        ):
            return score_system(profile.data, item, self.settings["grade_scheme"], requested,
                                projected=item.get("runtime_stage") == "FULL_DETAIL")
        if "score_flags" not in item and self.framework.required_score_flag_mask(profile.id):
            raise RuntimeError("当前游戏运行时未返回所选评分版本需要的评分字段")
        required = self.framework.required_score_flag_mask(
            self.settings["scoring_profile"]
        )
        known = int(item.get("score_flags_known_mask", 0))
        missing = required & ~known
        if missing:
            unknowns = [
                name for name in item.get("score_flag_unknowns", ())
                if missing & self.framework.required_score_flag_mask_for_name(name)
            ]
            detail = "、".join(unknowns) if unknowns else f"0x{missing:X}"
            raise RuntimeError(f"当前游戏运行时尚未验证评分项：{detail}")
        return score_system(profile.data, item, self.settings["grade_scheme"], requested,
                            projected=item.get("runtime_stage") == "FULL_DETAIL")

    def _load_settings(self) -> dict[str, Any]:
        defaults = {
            "game_executable": "", "game_process_pid": 0,
            "galaxy": 1, "legacy_directory": "",
            "language": "en" if (self.application_root / "framework" / "default.en").is_file() else "zh-CN",
            "save_directory": str(discover_default_save_directory()),
            "save_slot": 0,
            "close_behavior": "ask",
            "scoring_profile": "v2.0", "search_filter": "universal.no_filter",
            "grade_scheme": [
                {"name": "EX", "minimum": 100}, {"name": "SSS", "minimum": 98},
                {"name": "SS", "minimum": 95}, {"name": "S", "minimum": 90},
                {"name": "A", "minimum": 82}, {"name": "B", "minimum": 75},
                {"name": "C", "minimum": 60}, {"name": "D", "minimum": 50},
                {"name": "E", "minimum": -1000},
            ],
            "categories": list(CATEGORIES), "minimum_score": 0, "profile_preferences": {},
            "refresh_mode": "auto",
            **background.appearance({}), "legacy_background": True,
            "multithreading_enabled": False,
            "secondary_enabled": False, "secondary_filter": "",
        }
        if not self.settings_path.is_file():
            return defaults
        try:
            loaded = json.loads(self.settings_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return defaults
        for key in defaults:
            if key in loaded:
                defaults[key] = loaded[key]
        # Process IDs are session-scoped; never reconnect to a stale or reused PID
        # after the surveyor itself restarts.
        defaults["game_process_pid"] = 0
        defaults.update(background.appearance(loaded))
        return defaults

    def _runtime_save_directory(self) -> RestoreSelection:
        slot = self.settings.get("save_slot", 0)
        if not slot:
            raise ValueError("请先在设置中选择与游戏当前载入一致的存档，再使用传送")
        restore_names(slot)
        selected = Path(self.settings["save_directory"])
        resolved = selected.expanduser().resolve()
        return RestoreSelection(resolved, slot)

    def save_settings(self, value: dict[str, Any]) -> dict[str, Any]:
        self.agreement.require()
        game = str(value.get("game_executable", self.settings["game_executable"])).strip()
        game_process_pid = value.get("game_process_pid", self.settings.get("game_process_pid", 0))
        if isinstance(game_process_pid, bool) or not isinstance(game_process_pid, int) or game_process_pid < 0:
            raise ValueError("请选择有效的游戏进程 PID")
        if game_process_pid != int(self.settings.get("game_process_pid") or 0) and game_process_pid and not any(
            item["pid"] == game_process_pid for item in self.session.available_processes()
        ):
            raise ValueError("所选游戏进程已退出，请刷新进程列表后重新选择")
        galaxy = int(value.get("galaxy", self.settings["galaxy"]))
        theme = str(value.get("theme", self.settings["theme"]))
        language = str(value.get("language", self.settings.get("language", "zh-CN")))
        if language not in {"zh-CN", "en"}:
            raise ValueError("界面语言无效")
        save_directory = str(value.get("save_directory", self.settings["save_directory"])).strip()
        save_slot = value.get("save_slot", self.settings.get("save_slot", 0))
        if isinstance(save_slot, bool) or not isinstance(save_slot, int) or not 0 <= save_slot <= 15:
            raise ValueError("请选择有效的游戏存档")
        if save_directory != self.settings["save_directory"] and "save_slot" not in value:
            save_slot = 0
        if save_slot and (save_slot != self.settings.get("save_slot", 0) or save_directory != self.settings["save_directory"]):
            restore_names(save_slot)
            if not any(row["slot"] == save_slot and row["available"] for row in list_restore_slots(save_directory)):
                raise ValueError("所选存档不存在或无法读取，请重新选择")
        close_behavior = str(value.get("close_behavior", self.settings["close_behavior"]))
        scoring_profile = str(value.get("scoring_profile", self.settings["scoring_profile"]))
        search_filter = str(value.get("search_filter", self.settings["search_filter"]))
        grade_scheme = value.get("grade_scheme", self.settings["grade_scheme"])
        categories = value.get("categories", self.settings["categories"])
        minimum_score = int(value.get("minimum_score", self.settings["minimum_score"]))
        preferences = dict(self.settings.get("profile_preferences", {}))
        if scoring_profile != self.settings["scoring_profile"]:
            preferences[self.settings["scoring_profile"]] = [self.settings["grade_scheme"], self.settings["minimum_score"]]
            template = self.framework.get("scoring", scoring_profile).data
            grade_scheme, minimum_score = preferences.get(scoring_profile, [
                template["grades"], template.get("minimum_score", 0 if template.get("scoring_systems") else 100)])
        refresh_mode = str(value.get("refresh_mode", self.settings["refresh_mode"]))
        motion = str(value.get("motion_speed", self.settings.get("motion_speed", "1")))
        blur = int(value.get("background_blur", self.settings.get("background_blur", 0)))
        alpha = int(value.get("background_transparency", self.settings.get("background_transparency", 44)))
        if motion not in {"0","0.5","0.75","1","1.5","2"} or blur not in range(3) or not 0 <= alpha <= 100:
            raise ValueError("动效或背景选项无效")
        multithreading_enabled = bool(value.get(
            "multithreading_enabled", self.settings["multithreading_enabled"],
        ))
        secondary_enabled = bool(value.get("secondary_enabled", self.settings.get("secondary_enabled", False)))
        secondary_filter = str(value.get("secondary_filter", self.settings.get("secondary_filter", "")))
        identity_changed = (scoring_profile, search_filter) != (self.settings["scoring_profile"], self.settings["search_filter"])
        if identity_changed:
            secondary_enabled, secondary_filter = False, ""
        selection_changed = identity_changed or (secondary_enabled, secondary_filter) != (
            self.settings.get("secondary_enabled", False), self.settings.get("secondary_filter", ""))
        if selection_changed and (self.scanner.state.snapshot()["running"] or self.secondary_progress["running"]):
            raise RuntimeError("请先停止当前任务，再切换评分版本或筛选器")
        secondary_label = ""
        if secondary_enabled:
            item = next((item for item in self.secondary_filters(scoring_profile, search_filter)
                         if item.id == secondary_filter), None)
            if item is None:
                raise TemplateValidationError("请先导入并选择二次筛选器")
            secondary_label = item.label
        target = database_branch(self.data, self.framework, scoring_profile, search_filter, secondary_label)
        if not 1 <= galaxy <= 256:
            raise ValueError("周目必须在 1–256 之间")
        if theme not in background.UI_THEMES:
            raise ValueError("界面主题无效")
        if close_behavior not in {"ask", "tray", "exit"}:
            raise ValueError("关闭主面板行为无效")
        self.framework.get("scoring", scoring_profile)
        selected_filter = self.framework.get("filter", search_filter)
        if not selected_filter.supports_scoring_profile(scoring_profile):
            raise ValueError("筛选器与当前评分版本不匹配")
        self.framework._validate_grades(grade_scheme)
        plan = compile_intersection_plan(self.framework.get("scoring", scoring_profile), selected_filter,
                                         grade_scheme, minimum_score)
        if secondary_enabled:
            lower_grade_predicates(item.rule, grade_scheme)
        if not isinstance(categories, list) or not categories or any(item not in CATEGORIES for item in categories):
            raise ValueError("请至少选择一种星球类别")
        if not -100 <= minimum_score <= 123:
            raise ValueError("最低分必须在 -100–123 之间")
        if refresh_mode not in {"auto", "manual"}:
            raise ValueError("数据刷新模式无效")
        appearance = background._background_settings({**self.settings, **value})
        if "background_path" in value and value["background_path"] and (
                not appearance["background_path"] or not Path(appearance["background_path"]).is_file()):
            raise ValueError("背景文件不可用，请重新选择图片或视频")
        self.settings = {
            "legacy_directory": str(value.get("legacy_directory", self.settings.get("legacy_directory",""))),
            "game_executable": game, "game_process_pid": game_process_pid,
            "galaxy": galaxy, "theme": theme, "language": language,
            "save_directory": save_directory,
            "save_slot": save_slot,
            "close_behavior": close_behavior,
            "scoring_profile": scoring_profile, "search_filter": search_filter,
            "grade_scheme": grade_scheme, "profile_preferences": preferences,
            "categories": categories, "minimum_score": minimum_score,
            "refresh_mode": refresh_mode,
            **appearance, "motion_speed": motion, "background_blur": blur, "background_transparency": alpha,
            "legacy_background": "background_path" not in value and self.settings.get("legacy_background", True),
            "multithreading_enabled": multithreading_enabled,
            "secondary_enabled": secondary_enabled, "secondary_filter": secondary_filter,
        }
        if selection_changed:
            with self._database_lock:
                replacement = SurveyDatabase(target)
                old = self.database
                self.database = replacement
                self.scanner.database = replacement
                old.close()
        self.intersection_plan = plan
        temporary = self.settings_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(self.settings, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(self.settings_path)
        self.session.game_executable = Path(game) if game else None
        self.session.selected_pid = game_process_pid or None
        return dict(self.settings)

    def preview_coordinate(self, value: dict[str, Any], *, requested=None) -> dict[str, Any]:
        self.session.require_feature("full_preview")
        portal = str(value.get("portal", "")).strip().upper()
        if len(portal) != 12 or any(character not in "0123456789ABCDEF" for character in portal):
            raise ValueError("请输入 12 位十六进制传送门坐标")
        galaxy = int(value.get("galaxy", self.settings["galaxy"]))
        if not 1 <= galaxy <= 256:
            raise ValueError("周目必须在 1–256 之间")
        system_portal = "1" + portal[1:]
        # A preview requests every available field for the system, unlike a
        # selective survey batch. Do not apply the short survey deadline to it.
        generated = self.session.survey_system(
            system_portal, galaxy - 1, timeout=60.0, include_appearance=True)
        positions = generated.get("positions", [])
        requested_slot = max(0, int(portal[0], 16) - 1)
        item = next((entry for entry in positions if int(entry.get("slot", -1)) == requested_slot), None)
        if item is None:
            raise RuntimeError("该坐标的星球序号不存在")
        item = dict(item)
        # Upload status is deliberately not part of coordinate preview. It is
        # an explicit, user-triggered operation from the detail panel so a
        # preview cannot add discovery IPC calls to the generation path.
        item.update({
            "planet_upload_status": "PENDING_OR_UNAVAILABLE",
            "planet_upload_query_state": "NOT_QUERIED",
            "planet_upload_checked_at_ns": None,
            "planet_upload_evidence": None,
        })
        item.update({
            "system_upload_status": "PENDING_OR_UNAVAILABLE",
            "system_upload_query_state": "NOT_QUERIED",
            "system_upload_checked_at_ns": None,
        })
        if int(item.get("biome", -1)) == 0 and ("score_flags" in item or requested is not None):
            item = self.score_runtime_planet(item, requested) if requested is not None else self.score_runtime_planet(item)
        row = {
            "galaxy": galaxy,
            "portal": f"{requested_slot + 1:X}{system_portal[1:]}",
            "slot": requested_slot,
            "planet_size": int(item["planet_size"]),
            "position": {"x": item["x"], "y": item["y"], "z": item["z"]},
            "generation": dict(item),
            "generated_at_ns": time.time_ns(),
            "preview": True,
        }
        row["generation"]["full_detail_contract"] = build_full_detail_contract(
            row["generation"], portal=row["portal"], galaxy=galaxy,
        )
        awaiting_surface = (
            row["generation"].get("lush_hqtree_capture_status")
            == "AWAITING_SURFACE_RUNTIME"
        )
        return {
            "row": row, "stored": False, "source": "game_runtime",
            "awaiting_surface_capture": awaiting_surface,
        }

    def query_upload_status(self, value: dict[str, Any]) -> dict[str, Any]:
        self.session.require_feature("upload_status")
        portal = str(value.get("portal", "")).strip().upper()
        galaxy = int(value.get("galaxy", 0))
        if len(portal) != 12 or any(c not in "0123456789ABCDEF" for c in portal) or not 1 <= int(portal[0], 16) <= 6 or not 1 <= galaxy <= 256:
            raise ValueError("请输入有效的星球坐标和周目")
        generation = dict(value.get("generation") or {})
        if not all(key in generation for key in (
            "input_planet_seed", "input_discovery_variant", "input_planet_class",
        )):
            if self.scanner.state.snapshot().get("running"):
                raise RuntimeError("该旧记录缺少查询身份，请停止勘测后再校准")
            # Resolve only native identity inputs; reject every semantic category
            # before expensive detail/appearance stages. Do not regenerate UI data.
            generated = self.session.survey_system("1" + portal[1:], galaxy - 1,
                timeout=30.0, execution_plan={
                    "schema": "stellarry-gnat-runtime-stage-plan-v1", "sha256": "0" * 64,
                    "native_category_subtypes": [], "required_fields": [],
                    "pre_score_gates": [], "post_score_gates": [],
                })
            generation = next((dict(item) for item in generated.get("positions", [])
                               if int(item.get("slot", -1)) == int(portal[0], 16) - 1), {})
        result = self.session.request_planet_upload_status(
            portal, galaxy - 1, generation, force_fresh=True, timeout=5.0,
        )
        self.database.update_planet_upload_status(result)
        return {"fields": planet_upload_fields(result, portal, galaxy - 1)}

    def calibrate_upload_status(self, value: dict[str, Any]) -> dict[str, Any]:
        """Keep compatibility with clients using the earlier route name."""
        return self.query_upload_status(value)

    def present_result(self, stored: dict[str, Any]) -> dict[str, Any]:
        """Build the current UI contract from stored facts without game calls."""
        row = dict(stored)
        generation = dict(row.get("generation") or {})
        generation.pop("_system_cache", None)
        row.pop("compact_generation", None)
        if row.get("detail_available") or "full_detail_contract" in generation:
            generation["full_detail_contract"] = build_full_detail_contract(
                generation, portal=str(row["portal"]), galaxy=int(row["galaxy"]),
            )
        else:
            profile_id = str(generation.get("scoring_profile") or self.settings["scoring_profile"])
            try:
                scoring = self.framework.get("scoring", profile_id)
            except TemplateValidationError:
                scoring = self.framework.get("scoring", self.settings["scoring_profile"])
            generation["compact_detail_contract"] = build_compact_detail_contract(
                generation,
                portal=str(row["portal"]), galaxy=int(row["galaxy"]),
                slot=int(row["slot"]), planet_size=int(row["planet_size"]),
                position=dict(row.get("position") or {}), scoring_template=scoring,
            )
        row["generation"] = generation
        return row

    @staticmethod
    def present_result_summary(stored: dict[str, Any]) -> dict[str, Any]:
        """Return archive facts without eagerly constructing detail UI contracts."""
        row = dict(stored)
        row["generation"] = dict(stored.get("generation") or {})
        row["generation"].pop("_system_cache", None)
        row.pop("compact_generation", None)
        return row

    def delete_results(self, value: dict[str, Any]) -> dict[str, Any]:
        with self._database_lock:
            return self._delete_results_locked(value)

    def _delete_results_locked(self, value: dict[str, Any]) -> dict[str, Any]:
        expected = str(value.get("database_path", ""))
        if not expected or str(Path(expected).resolve()).casefold() != str(self.database.path.resolve()).casefold():
            raise RuntimeError("当前数据库已切换，请刷新列表后重新选择要删除的数据")
        if self.scanner.state.snapshot()["running"] or self.secondary_progress["running"]:
            raise RuntimeError("请先停止勘测和二次筛选，再删除数据")
        writer = self.scanner._writer_thread
        if writer is not None and writer.is_alive():
            raise RuntimeError("数据库正在完成最后一批写入，请等待收尾完成后再删除")
        galaxy = int(value.get("galaxy", 0))
        if not 1 <= galaxy <= 256:
            raise ValueError("周目必须在 1–256 之间")
        if value.get("mode") == "grade":
            grade = str(value.get("grade", ""))
            if grade not in {str(item["name"]) for item in self.settings["grade_scheme"]}:
                raise ValueError("无效的等级")
            deleted = self.database.delete_records(galaxy - 1, grade=grade)
        elif value.get("mode") == "single":
            deleted = self.database.delete_records(galaxy - 1,
                result_id=int(value.get("id", 0)), portal=str(value.get("portal", "")))
        else:
            raise ValueError("无效的删除方式")
        return {"deleted": deleted}

    def result_detail(self, result_id: int) -> dict[str, Any]:
        row = self.database.row_by_id(int(result_id))
        if row is None:
            raise KeyError("未找到对应的星球记录")
        return self.present_result(row)

    def _poll_upload_statuses(self) -> None:
        try:
            for result in self.session.poll_system_upload_statuses():
                if str(result.get("system_portal", "0"))[0:1] != "0":
                    self.database.update_planet_upload_status(result)
                    continue
                self.database.update_system_upload_status(
                    int(result.get("galaxy_index", 0)),
                    str(result.get("system_portal", "")).upper(),
                    str(result.get("status", "PENDING_OR_UNAVAILABLE")),
                    str(result.get("query_state", "PENDING")),
                    result.get("checked_at_ns"),
                )
        except Exception:
            pass

    def present_results(
        self, galaxy_number: int | None = None,
    ) -> list[dict[str, Any]]:
        """Attach lightweight UI contracts to every archived compact record."""
        self._poll_upload_statuses()
        galaxy = int(galaxy_number or self.settings.get("galaxy", 1))
        if not 1 <= galaxy <= 256:
            raise ValueError("周目必须在 1–256 之间")
        return [
            self.present_result(row)
            for row in self.database.recent(galaxy_index=galaxy - 1, limit=None)
        ]

    def sync_results(
        self, galaxy_number: int | None = None, *, since_ns: int = 0,
    ) -> dict[str, Any]:
        galaxy = int(galaxy_number or self.settings.get("galaxy", 1))
        if not 1 <= galaxy <= 256:
            raise ValueError("周目必须在 1–256 之间")
        sync_ns = time.time_ns()
        if since_ns <= 0:
            self._poll_upload_statuses()
            rows = [
                self.present_result_summary(row)
                for row in self.database.recent(galaxy_index=galaxy - 1, limit=None)
            ]
            full = True
        else:
            self._poll_upload_statuses()
            rows = [
                self.present_result_summary(row)
                for row in self.database.changed_since(
                    galaxy - 1, int(since_ns), sync_ns,
                )
            ]
            full = False
        return {"results": rows, "sync_ns": sync_ns, "full": full}

    def restore_status(self) -> dict[str, Any]:
        directory = self._runtime_save_directory()
        snapshot = inspect_restore_point(directory)
        return {
            "portal": snapshot.portal,
            "galaxy": snapshot.galaxy_index + 1,
            "position": list(snapshot.player_position),
            "save_directory": str(directory.directory),
        }

    def apply_restore(self, value: dict[str, Any]) -> dict[str, Any]:
        if self.scanner.state.snapshot()["running"]:
            raise RuntimeError("请先停止当前勘测任务，再执行恢复点跳转")
        portal = str(value.get("portal", "")).strip().upper()
        galaxy = int(value.get("galaxy", self.settings["galaxy"]))
        position = tuple(float(value.get(axis, 0.0)) for axis in ("x", "y", "z"))
        directory = self._runtime_save_directory()
        self.session.ensure_restore_ready()
        mutation = rewrite_restore_point(portal, galaxy - 1, position, directory)
        try:
            committed = wait_for_restore_point_commit(mutation, directory)
            reload_result = self.session.request_restore_reload(
                portal, galaxy - 1, position,
            )
        except BaseException as error:
            # Once the game consumed the request it may already be loading the
            # rewritten restore point.  Reverting the disk slot at that point
            # creates a split-brain state between the live world and next load.
            if not isinstance(error, RestoreReloadTimeout) or not error.request_consumed:
                rollback_restore_point(mutation, directory)
            raise
        return {
            "portal": portal, "galaxy": galaxy, "position": list(position),
            "pre_reload_commit": {
                "portal": committed.portal,
                "galaxy_index": committed.galaxy_index,
                "player_position": list(committed.player_position),
                "data_sha256": committed.data_sha256,
                "meta_sha256": committed.meta_sha256,
                "data_modified_ns": committed.data_modified_ns,
                "meta_modified_ns": committed.meta_modified_ns,
            },
            "reload": reload_result, "automatic_save_modified": False,
        }

    def native_surface_jump(self, value: dict[str, Any]) -> dict[str, Any]:
        """Move the restore point to the requested planet and resolve its surface in-game."""
        self.session.require_feature("restore_reload")
        self.session.require_feature("survey")
        if self.scanner.state.snapshot()["running"]:
            raise RuntimeError("请先停止当前勘测任务，再执行坐标传送")
        portal = str(value.get("portal", "")).strip().upper()
        if len(portal) != 12:
            raise ValueError("传送门坐标必须是 12 位十六进制字符")
        try:
            int(portal, 16)
        except ValueError as error:
            raise ValueError("传送门坐标必须是 12 位十六进制字符") from error
        slot = int(portal[0], 16)
        if not 1 <= slot <= 6:
            raise ValueError("坐标中的星球序号必须是 1–6")
        galaxy = int(value.get("galaxy", self.settings["galaxy"]))
        if not 1 <= galaxy <= 256:
            raise ValueError("周目必须在 1–256 之间")
        directory = self._runtime_save_directory()
        return jump_to_planet_native(
            self.session, portal, galaxy - 1, directory,
        )

    def calibrate_game_version(self, game_process_pid: int | None = None) -> dict[str, Any]:
        lock = self.__dict__.setdefault("_calibration_lock", threading.Lock())
        if not lock.acquire(blocking=False):
            raise RuntimeError("正在校准，请稍候")
        try:
            return self._calibrate_game_version(game_process_pid)
        except Exception as error:
            self.calibration_status = {"state": "error", "message": str(error)}
            raise
        finally:
            lock.release()

    def _calibrate_game_version(self, game_process_pid: int | None) -> dict[str, Any]:
        if self.scanner.state.snapshot()["running"]:
            raise RuntimeError("请先停止当前勘测任务，再校准游戏版本")
        if game_process_pid is None:
            game_process_pid = int(self.session.selected_pid or 0)
        if isinstance(game_process_pid, bool) or not isinstance(game_process_pid, int) or game_process_pid <= 0:
            raise ValueError("请先选择有效的游戏进程 PID")
        if game_process_pid != int(self.settings.get("game_process_pid") or 0):
            # Calibration is an explicit confirmation of this process choice.
            # Persist only the PID, leaving unrelated unsaved settings untouched.
            self.save_settings({"game_process_pid": game_process_pid})
        self.calibration_status = {"state": "running", "message": "", "percent": 0}
        result = run_calibration(self.session, self.calibration_status)
        anchor_count = sum(
            1 for item in result["anchors"].values() if item.get("count") == 1
        )
        features = result.get("features", {})
        offset_checks = [
            check
            for feature in features.values()
            for check in feature.get("offset_checks", [])
        ]
        offset_passed = sum(check.get("status") in {"unique_match", "verified"}
                            for check in offset_checks)
        offset_failed = sum(check.get("status") in {"missing_or_ambiguous", "unavailable"}
                            for check in offset_checks)
        runtime_layout_fields = [
            field
            for feature in features.values()
            for field in feature.get("layout_fields", [])
        ]
        runtime_layout_passed = sum(
            field.get("status") == "runtime_output_contract_passed"
            for field in runtime_layout_fields
        )
        runtime_layout_pending = sum(
            field.get("status") == "runtime_contract_pending"
            for field in runtime_layout_fields
        )
        field_checks = features.get("survey", {}).get("field_checks", [])
        fields_passed = sum(item.get("available") is True for item in field_checks)
        fields_failed = sum(item.get("available") is not True for item in field_checks)
        result["offset_summary"] = {
            "passed": offset_passed,
            "failed": offset_failed,
            "runtime_layout_passed": runtime_layout_passed,
            "runtime_layout_pending": runtime_layout_pending,
            "fields_passed": fields_passed,
            "fields_failed": fields_failed,
        }
        labels = {"survey": "勘测", "full_preview": "完整预览", "upload_status": "上传状态", "restore_reload": "恢复点重载"}
        feature_text = "；".join(f"{labels.get(key,key)}：{'通过' if item['available'] else '已禁用（'+item.get('reason','未通过')+'）'}" for key,item in features.items())
        self.calibration_status = {
            "state": ("error" if not any(item["available"] for item in features.values())
                      else "ok" if all(item["available"] for item in features.values()) else "partial"),
            "features": features,
            "version_label": result.get("version_label") or f"游戏内部版本 {result.get('product_version') or '未知'}",
            "message": (
                f"校准完成，{anchor_count} 项版本锚点匹配；偏移检查通过 {offset_passed} 项"
                f"、未通过 {offset_failed} 项；运行时布局契约通过 {runtime_layout_passed} 项"
                f"、待核验 {runtime_layout_pending} 项；生成字段锚点通过 {fields_passed} 项"
                f"、未通过 {fields_failed} 项。"
                f"{result.get('version_label') or result.get('product_version') or '版本未知'}。{feature_text}"
            ),
            "result": result,
        }
        return dict(self.calibration_status)

    def meta(self, galaxy_number: int | None = None, *, progress: bool = False) -> dict[str, Any]:
        galaxy = int(galaxy_number or self.settings.get("galaxy", 1))
        if not 1 <= galaxy <= 256:
            raise ValueError("周目必须在 1–256 之间")
        scan = self.scanner.state.snapshot()
        if os.environ.get("STELLARRY_TIMING_QA") == "1":
            scan["timing"] = self.scanner.timing.copy()
        writer = self.scanner._writer_thread
        scan["finishing"] = bool(self.scanner.finishing is True or
                                 (not scan["running"] and writer and writer.is_alive()))
        status = {
            "product": PRODUCT_NAME, "version": PRODUCT_VERSION,
            "agreement": self.agreement.status(), "settings": dict(self.settings),
            "scan": scan,
            "database": self.database.stats(galaxy_index=galaxy - 1),
            "secondary": dict(self.secondary_progress),
            "database_path": str(self.database.path),
        }
        # Only active ticks are lightweight. Always refresh capabilities on exit/error.
        if progress and scan["running"] and not scan["error"]:
            return status
        return {
            **status,
            "calibration": dict(self.calibration_status),
            "game_processes": self.session.available_processes(),
            "runtime_features": self.session.feature_status(),
            "authors": [
                {"role": "作者", "name": "星空", "contact": "QQ 3050703251 / 2707630187"},
                {"role": "重要数据提供", "name": "北海星辰", "contact": "QQ 292409758"},
            ],
            "framework": {
                "scoring": [item.to_dict() for item in self.framework.list("scoring")],
                "filters": [item.to_dict() for item in self.framework.list("filter")],
                "warnings": list(self.framework.load_warnings),
                "secondary": [item.to_dict() for item in self.secondary_filters()],
            },
            "categories": list(CATEGORIES),
        }

    def import_template(self, value: dict[str, Any]) -> dict[str, Any]:
        if self.scanner.state.snapshot()["running"] or self.secondary_progress["running"]:
            raise RuntimeError("任务运行时不能导入模板")
        kind = str(value.get("kind", ""))
        if kind not in {"scoring", "filter"}:
            raise TemplateValidationError("模板类型无效")
        item = self.framework.import_file(Path(str(value.get("path", ""))), kind)
        return {"template": item.to_dict(), "meta": self.meta()}

    def secondary_directory(self, profile: str, primary: str) -> Path:
        return (self.application_root / "framework" / "imported" / SESSION_NAMESPACE
                / "secondary_filters" / profile / (primary or "无一次筛选"))

    def secondary_filters(self, profile: str | None = None, primary: str | None = None):
        profile = profile or self.settings["scoring_profile"]
        primary = primary or self.settings["search_filter"]
        return tuple(load_secondary_filter(path, scoring_profile=profile, primary_filter=primary)
                     for path in sorted(self.secondary_directory(profile, primary).glob("*.json")))

    def import_secondary_template(self, payload: dict[str, Any]) -> dict[str, Any]:
        if self.scanner.state.snapshot()["running"] or self.secondary_progress["running"]:
            raise RuntimeError("任务运行时不能导入二次筛选器")
        profile, primary = self.settings["scoring_profile"], self.settings["search_filter"]
        source = Path(str(payload.get("path", "")))
        candidate = load_secondary_filter(source, scoring_profile=profile, primary_filter=primary)
        lower_grade_predicates(candidate.rule, self.settings["grade_scheme"])
        if any(folder_name(item.label).casefold() == folder_name(candidate.label).casefold()
               for item in self.secondary_filters()):
            raise TemplateValidationError("二次筛选器名称重复")
        item = import_secondary_filter(source, self.secondary_directory(profile, primary),
                                       scoring_profile=profile, primary_filter=primary)
        return {"template": item.to_dict(), "meta": self.meta()}

    def delete_secondary_template(self, identifier: str) -> dict[str, Any]:
        if self.scanner.state.snapshot()["running"] or self.secondary_progress["running"]:
            raise RuntimeError("任务运行时不能删除二次筛选器")
        item = next((item for item in self.secondary_filters() if item.id == identifier), None)
        if item is None:
            raise TemplateValidationError("二次筛选器不存在")
        if self.settings.get("secondary_filter") == identifier:
            self.save_settings({"secondary_enabled": False, "secondary_filter": ""})
        item.path.unlink()
        return {"ok": True, "meta": self.meta()}

    def start_secondary_filter(self) -> dict[str, Any]:
        if self.scanner.state.snapshot()["running"] or self.secondary_progress["running"]:
            raise RuntimeError("已有任务运行")
        if not self.settings.get("secondary_enabled"):
            raise RuntimeError("请先开启二次筛选模式")
        item = next((item for item in self.secondary_filters()
                     if item.id == self.settings.get("secondary_filter")), None)
        if item is None:
            raise TemplateValidationError("请先选择二次筛选器")
        source = database_branch(self.data, self.framework, self.settings["scoring_profile"], self.settings["search_filter"])
        self._secondary_stop.clear()
        self.secondary_progress = {"running": True, "processed": 0, "accepted": 0, "error": ""}
        self.secondary_thread = threading.Thread(target=self._run_secondary_filter,
                                                 args=(item, source), daemon=True,
                                                 name="secondary-database-filter")
        self.secondary_thread.start()
        return dict(self.secondary_progress)

    def _run_secondary_filter(self, item, source: Path) -> None:
        source_database = None
        try:
            rule = normalized(lower_grade_predicates(item.rule, self.settings["grade_scheme"]))
            source_database = SurveyDatabase(source)
            before = None
            next_call = 0.0
            while not self._secondary_stop.is_set():
                rows = source_database.recent(limit=128, galaxy_index=int(self.settings["galaxy"]) - 1, before_id=before)
                if not rows:
                    break
                before = min(int(row["id"]) for row in rows)
                for row in rows:
                    if self._secondary_stop.is_set():
                        break
                    context = {**row["generation"], "raw_score": row["generation"].get("score")}
                    project_fields(context)
                    decision, missing = Conditions(context).check(rule)
                    if decision is False:
                        self.secondary_progress["processed"] += 1
                        continue
                    if missing and decision is None:
                        if "score_with_grass" in missing:
                            missing = (missing - {"score_with_grass"}) | {"flags.grass"}
                        delay = max(0.0, next_call - time.monotonic())
                        if self._secondary_stop.wait(delay):
                            break
                        field_request = {
                            "schema": "stellarry-gnat-runtime-stage-plan-v1",
                            "required_fields": runtime_fields(missing),
                            "pre_score_gates": [], "post_score_gates": [],
                        }
                        field_request["sha256"] = hashlib.sha256(
                            json.dumps(field_request, sort_keys=True).encode()).hexdigest().upper()
                        generated = self.session.survey_system(
                            "1" + row["portal"][1:], row["galaxy"] - 1,
                            cancel=self._secondary_stop, execution_plan=field_request,
                        )
                        next_call = time.monotonic() + 0.02
                        facts = next((entry for entry in generated.get("positions", [])
                                      if int(entry.get("slot", -1)) == row["slot"]), {})
                        supplement(context, facts, missing)
                        decision, remaining = Conditions(context).check(rule)
                        if remaining:
                            raise RuntimeError("游戏未返回二筛所需字段：" + "、".join(sorted(remaining)))
                    if decision is True:
                        context.pop("raw_score", None)
                        row["generation"] = context
                        address = row["system_portal"]
                        self.database.reserve(row["galaxy"] - 1, address)
                        self.database.commit(row["galaxy"] - 1, address, [row])
                        self.secondary_progress["accepted"] += 1
                    self.secondary_progress["processed"] += 1
        except Exception as error:
            if not self._secondary_stop.is_set():
                self.secondary_progress["error"] = str(error)
        finally:
            if source_database is not None:
                source_database.close()
            self.secondary_progress["running"] = False

    def stop_secondary_filter(self) -> dict[str, Any]:
        self._secondary_stop.set()
        thread = self.secondary_thread
        if thread and thread.is_alive():
            thread.join(timeout=35)
            if thread.is_alive():
                raise RuntimeError("二次筛选仍在等待游戏返回，未关闭数据库")
        return dict(self.secondary_progress)

    def delete_template(self, value: dict[str, Any]) -> dict[str, Any]:
        kind, identifier = str(value.get("kind", "")), str(value.get("id", ""))
        if kind not in {"scoring", "filter"}:
            raise TemplateValidationError("模板类型无效")
        current = self.settings["scoring_profile" if kind == "scoring" else "search_filter"]
        if identifier == current:
            raise TemplateValidationError("请先切换到其他选项，再删除当前模板")
        self.framework.delete(kind, identifier)
        return {"ok": True, "meta": self.meta()}

    def close(self) -> None:
        with self._close_lock:
            if self._closing.is_set():
                return
            self.scanner.stop()
            self.stop_secondary_filter()
            self._closing.set()
            self.database.close()


class Handler(SimpleHTTPRequestHandler):
    state: State

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(self.state.root / "web"), **kwargs)

    def log_message(self, _format: str, *_args) -> None:
        return

    def _json(self, value: Any, status: int = HTTPStatus.OK) -> None:
        body = json.dumps(value, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _payload(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        return json.loads(self.rfile.read(length) or b"{}")

    def _error(self, error: Exception) -> None:
        self._json({"error": str(error)}, HTTPStatus.BAD_REQUEST)

    def do_GET(self) -> None:
        if urlsplit(self.path).path in ("/", "/index.html"):
            theme = self.state.settings.get("theme", "light")
            if theme not in background.UI_THEMES:
                theme = "light"
            html = (self.state.root / "web" / "index.html").read_text(encoding="utf-8")
            language = "en" if self.state.settings.get("language") == "en" else "zh-CN"
            html = html.replace("<head>", f'<head><script>window.surveyorInitialLanguage="{language}";</script>', 1)
            html = html.replace('data-theme="light"', f'data-theme="{theme}"', 1)
            seed = background.appearance(self.state.settings)
            seed.pop("background_path")
            html = html.replace("/*INITIAL_APPEARANCE*/null", json.dumps(seed).replace("<", "\\u003c"))
            scheme = background.color_scheme(seed)
            html = html.replace('name="color-scheme" content="light"', f'name="color-scheme" content="{scheme}"', 1)
            body = html.encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        if not self.path.startswith("/api/"):
            return super().do_GET()
        try:
            parsed = urlsplit(self.path)
            query = parse_qs(parsed.query)
            galaxy = int(query.get("galaxy", [self.state.settings["galaxy"]])[0])
            if self.state._closing.is_set():
                return self._json({"error": "程序正在退出"}, HTTPStatus.SERVICE_UNAVAILABLE)
            if parsed.path == "/api/meta":
                if query.get("progress") == ["1"]:
                    self.state.agreement.require()
                    return self._json(self.state.meta(galaxy, progress=True))
                return self._json(self.state.meta(galaxy))
            self.state.agreement.require()
            if parsed.path == "/api/archive/import-progress":
                return self._json(self.state.import_progress)
            if parsed.path == "/api/runtime/calibration-progress":
                status = self.state.calibration_status
                return self._json({"percent": status.get("percent", 0)
                                   if status["state"] == "running" else 0})
            if parsed.path == "/api/background":
                return background.serve(self, query.get("token",[""])[0])
            if parsed.path == "/api/background-info":
                return self._json(background.metadata(self.state.data))
            if parsed.path == "/api/save-slots":
                directory = query.get("directory", [self.state.settings["save_directory"]])[0]
                return self._json({"slots": list_restore_slots(directory)})
            if parsed.path == "/api/game-processes":
                return self._json({
                    "processes": self.state.session.available_processes(),
                    "selected_pid": self.state.session.selected_pid or 0,
                })
            if parsed.path == "/api/results":
                since_ns = int(query.get("since_ns", [0])[0])
                return self._json(self.state.sync_results(galaxy, since_ns=since_ns))
            if parsed.path == "/api/result":
                return self._json(
                    self.state.result_detail(int(query.get("id", [0])[0]))
                )
            if parsed.path == "/api/restore-point":
                return self._json(self.state.restore_status())
            self._json({"error": "接口不存在"}, HTTPStatus.NOT_FOUND)
        except Exception as error:
            self._error(error)

    def do_POST(self) -> None:
        try:
            if self.path == "/api/desktop/shutdown":
                if self.headers.get("X-App-Token") != self.state.token:
                    return self._json({"error": "无效的桌面会话"}, HTTPStatus.FORBIDDEN)
                self._json({"ok": True})
                self.state.desktop_stop_event.set()
                return
            if self.state._closing.is_set():
                return self._json({"error": "程序正在退出"}, HTTPStatus.SERVICE_UNAVAILABLE)
            payload = self._payload()
            if self.path == "/api/agreement":
                self.state.agreement.accept(payload.get("text", ""))
                return self._json({"accepted": True})
            self.state.agreement.require()
            if self.path.startswith("/api/archive/"):
                from ..user_data import archive
                if self.headers.get("X-Survey-Archive") != "1":
                    raise ValueError("无效请求")
                if self.path == "/api/archive/import":
                    if not self.state._import_gate.acquire(blocking=False):
                        raise ValueError("正在导入数据库")
                    try:
                        def report(percent, stage):
                            self.state.import_progress = {"job":payload.get("job"), "percent":percent}
                        report(0, "")
                        with self.state._database_lock:
                            db = self.state.database
                            if str(db.path) != payload.get("database_path"):
                                raise ValueError("数据库已切换，请刷新后重试")
                            scanner = self.state.scanner
                            if (scanner.state.snapshot()["running"] or scanner.finishing
                                    or self.state.secondary_progress["running"]):
                                raise ValueError("请先停止勘测和二次筛选")
                            result = archive.merge(db, payload["source"], self.state.settings, report)
                        report(100, "")
                        return self._json(result)
                    finally:
                        self.state.import_progress = {}
                        self.state._import_gate.release()
                with self.state._database_lock:
                    db = self.state.database
                    if str(db.path) != payload.get("database_path"):
                        raise ValueError("数据库已切换，请刷新后重试")
                    if self.path == "/api/archive/favorites":
                        return self._json(archive.favorites(db, payload))
                    if self.path == "/api/archive/export":
                        body = archive.export(db, payload)
                        self.send_response(200)
                        self.send_header("Content-Type","application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
                        self.send_header("Content-Length",str(len(body)))
                        self.end_headers()
                        self.wfile.write(body)
                        return
                    if self.state.scanner.state.snapshot()["running"] or self.state.secondary_progress["running"]:
                        raise ValueError("请先停止勘测和二次筛选")
                    if self.path == "/api/archive/candidates":
                        return self._json(archive.matching_databases(db, payload["directory"]))
                    if self.path == "/api/archive/score":
                        return self._json(archive.switch_score(self.state,payload))
            if self.path == "/api/settings":
                if "background_path" in payload and self.headers.get("X-App-Token") != self.state.token:
                    return self._json({"error":"无效的桌面会话"}, HTTPStatus.FORBIDDEN)
                with self.state._database_lock:
                    return self._json(self.state.save_settings(payload))
            if self.path == "/api/coordinate-preview":
                with self.state.scanner.lifecycle:
                    self.state.scanner.require_released()
                    preview = self.state.preview_coordinate(payload)
                return self._json(preview)
            if self.path in {"/api/upload-status/query", "/api/upload-status/calibrate"}:
                return self._json(self.state.query_upload_status(payload))
            if self.path == "/api/runtime/calibrate":
                return self._json(self.state.calibrate_game_version(
                    payload.get("game_process_pid")
                ))
            if self.path == "/api/framework/import":
                return self._json(self.state.import_template(payload))
            if self.path == "/api/framework/delete":
                return self._json(self.state.delete_template(payload))
            if self.path == "/api/secondary/import":
                return self._json(self.state.import_secondary_template(payload))
            if self.path == "/api/secondary/delete":
                return self._json(self.state.delete_secondary_template(str(payload.get("id", ""))))
            if self.path == "/api/secondary/start":
                with self.state._database_lock:
                    return self._json(self.state.start_secondary_filter())
            if self.path == "/api/secondary/stop":
                return self._json(self.state.stop_secondary_filter())
            if self.path == "/api/result-seen":
                self.state.database.mark_seen(int(payload.get("id", 0)))
                return self._json({"ok": True})
            if self.path == "/api/results/delete":
                return self._json(self.state.delete_results(payload))
            if self.path == "/api/scan/start":
                self.state.session.require_feature("survey")
                with self.state._database_lock:
                    if self.state.settings.get("secondary_enabled") or self.state.secondary_progress["running"]:
                        raise RuntimeError("二次筛选模式开启时不能启动连续勘测")
                    self.state.save_settings(payload)
                    self.state.scanner.start(
                        int(payload.get("galaxy", self.state.settings["galaxy"])),
                        bool(self.state.settings["multithreading_enabled"]),
                    )
                    return self._json(self.state.scanner.state.snapshot())
            if self.path == "/api/scan/stop":
                self.state.scanner.stop()
                return self._json(self.state.scanner.state.snapshot())
            if self.path == "/api/scan/pause":
                self.state.scanner.pause()
                return self._json(self.state.scanner.state.snapshot())
            if self.path == "/api/scan/resume":
                self.state.scanner.resume()
                return self._json(self.state.scanner.state.snapshot())
            if self.path == "/api/restore-point":
                return self._json(self.state.apply_restore(payload))
            if self.path == "/api/restore-point/native-jump":
                return self._json(self.state.native_surface_jump(payload))
            if urlsplit(self.path).path == "/api/reload-diagnostic":
                query = parse_qs(urlsplit(self.path).query)
                request_id = (query.get("id") or [""])[0].strip().lower()
                if (not request_id or len(request_id) > 80 or
                        any(character not in "0123456789abcdef-" for character in request_id)):
                    raise ValueError("无效的重载诊断标识")
                diagnostic_path = self.data / "reload_diagnostics" / f"{request_id}.json"
                if not diagnostic_path.is_file():
                    self._json({"error": "重载诊断记录不存在"}, HTTPStatus.NOT_FOUND)
                    return
                return self._json(json.loads(diagnostic_path.read_text(encoding="utf-8")))
            self._json({"error": "接口不存在"}, HTTPStatus.NOT_FOUND)
        except Exception as error:
            self._error(error)
