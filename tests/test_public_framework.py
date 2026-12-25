from __future__ import annotations

import json
import tempfile
import time
import os
import struct
import subprocess
import threading
import unittest
from unittest import mock
from pathlib import Path

from Stellarry_GNAT.framework.agreement import AgreementGate
from Stellarry_GNAT.framework.template_registry import FrameworkRegistry, evaluate_rule
from Stellarry_GNAT.framework.intersection_plan import compile_intersection_plan
from Stellarry_GNAT.framework.runtime_field_plan import compact_runtime_result
from Stellarry_GNAT.framework.compact_detail_projection import build_compact_detail_contract
from Stellarry_GNAT.framework.template_registry import score_flag_bit
from Stellarry_GNAT._runtime.resource_policy import (
    ResourceSnapshot, RuntimePolicy, candidate_worker_capacity, choose_policy,
)
from Stellarry_GNAT.integrations.occupancy import system_count
from Stellarry_GNAT.integrations.game_session import GameSession, _loader_access_denied
from Stellarry_GNAT.framework.search.random_address import TimeAddressGenerator
from Stellarry_GNAT.framework.search.scanner import SurveyScanner
from Stellarry_GNAT.user_data.database import SurveyDatabase
from Stellarry_GNAT.web.server_core import State
from Stellarry_GNAT.integrations.restore_point_service import RestoreSelection
from Stellarry_GNAT.integrations.version_calibration import (
    CompatibilityStore,
    PROFILES,
    _compile_pattern,
    _matches,
    _relative_call_offsets,
    _inspect_profile,
    inspect_executable,
    RESTORE_PREPARE_CURRENT,
)
from Stellarry_GNAT.framework.runtime_scoring import project_runtime_score_flags


class FakeSession:
    def __init__(self) -> None:
        self.last_execution_plan = None
        self.pid = None
        self.release_calls = 0
        self.discovery_requests = []
        self.discovery_results = []
        self.discovery_cancel_calls = 0

    def prepare(self) -> int:
        self.pid = os.getpid()
        return self.pid

    def release_survey_dispatch(self, timeout: float = 5.0) -> bool:
        self.release_calls += 1
        return True

    def survey_system(self, portal: str, galaxy_index: int, **_kwargs):
        self.last_execution_plan = _kwargs.get("execution_plan")
        return {"portal": "1" + portal[1:], "galaxy_index": galaxy_index, "positions": [
            {"slot": slot, "planet_size": 2, "x": slot + 1.0, "y": 2.0, "z": 3.0}
            for slot in range(4)
        ]}

    def request_system_upload_status(self, portal: str, galaxy_index: int):
        self.discovery_requests.append((galaxy_index, portal))
        return {
            "system_portal": portal, "galaxy_index": galaxy_index,
            "status": "PENDING_OR_UNAVAILABLE", "query_state": "PENDING",
        }

    def poll_system_upload_statuses(self):
        values, self.discovery_results = self.discovery_results, []
        return values

    def request_planet_upload_status(self, portal, galaxy_index, generation, **kwargs):
        return self.request_system_upload_status(portal, galaxy_index)

    def cached_planet_upload_status(self, portal, galaxy_index):
        return {}

    def cancel_pending_discovery_requests(self):
        self.discovery_cancel_calls += 1


class PublicFrameworkTests(unittest.TestCase):
    def test_failed_generation_releases_without_discovery_or_manual_stop(self):
        with tempfile.TemporaryDirectory() as directory:
            database = SurveyDatabase(Path(directory) / "survey.db")
            session = FakeSession()
            session.survey_system = mock.Mock(side_effect=RuntimeError("generation failed"))
            scanner = SurveyScanner(database, session)
            try:
                scanner.start(1)
                deadline = time.monotonic() + 5
                while (scanner.state.snapshot()["running"] or scanner.finishing) and time.monotonic() < deadline:
                    time.sleep(.01)
                self.assertEqual(scanner.state.snapshot()["error"], "generation failed")
                self.assertEqual(session.discovery_requests, [])
                self.assertEqual(session.release_calls, 1)
                self.assertEqual(session.discovery_cancel_calls, 1)
                self.assertIsNone(scanner._thread)
                scanner.require_released()
            finally:
                scanner.stop()
                database.close()

    def test_runtime_projects_primary_sand_colour_family(self) -> None:
        item = {
            "biome": 0, "biome_subtype": 14, "weather_index": 0,
            "storm_frequency": 0, "sentinel_standard_level": 0,
            "day_colour_index": 0, "sea_level": 30.0, "water_colour_index": 0,
            "terrain_setting_index": 1, "conflict_level": 0,
            "screen_filter_index": 0, "planet_size": 2,
            "grass_palette_available": True, "grass_colour_indices": [0],
            "grass_colours": [[0.1, 0.8, 0.2, 1.0]],
            "leaf_colour_indices": [0], "leaf_colours": [[0.1, 0.8, 0.2, 1.0]],
            "sand_colour_indices": [0, 0],
            "sand_colours": [[0.95, 0.75, 0.1, 1.0], [0.8, 0.7, 0.4, 1.0]],
            "has_sandworms": False, "runtime_semantic_available": True,
            "rainbow_type": 1, "has_rings": False, "foam_emission_enum": 0,
        }
        project_runtime_score_flags(item)
        self.assertEqual(item["sand_colour_family"], "Yellow")

    def test_txt_filter_supports_sand_and_detailed_fields(self) -> None:
        root = Path(__file__).parents[1]
        with tempfile.TemporaryDirectory() as directory:
            registry = FrameworkRegistry(
                root / "framework", Path(directory) / "framework"
            )
            source = Path(directory) / "sand.txt"
            source.write_text(
                "类型：筛选器\n编号：test.sand\n名称：黄沙无虫\n"
                "评分版本：*\n[条件]\n黄沙\n有泰坦蠕虫=无\n海平面>20\n",
                encoding="utf-8",
            )
            item = registry.validate_file(source, "filter")
        self.assertEqual(
            item.data["required_fields"],
            ["has_sandworms", "sand_colour_family", "sea_level"],
        )
        self.assertTrue(evaluate_rule(item.data["rule"], {
            "sand_colour_family": "Yellow", "has_sandworms": False,
            "sea_level": 35.0,
        }))
        self.assertFalse(evaluate_rule(item.data["rule"], {
            "sand_colour_family": "Green", "has_sandworms": False,
            "sea_level": 35.0,
        }))

    def test_json_filter_supports_detailed_runtime_fields_and_compaction(self) -> None:
        root = Path(__file__).parents[1]
        with tempfile.TemporaryDirectory() as directory:
            registry = FrameworkRegistry(
                root / "framework", Path(directory) / "framework"
            )
            source = Path(directory) / "detail.json"
            source.write_text(json.dumps({
                "schema": "stellarry-gnat-filter-v1", "id": "test.detail",
                "label": "详细字段", "scoring_profile": "*",
                "rule": {"all": [
                    {"field": "weather_index", "op": "eq", "value": 12},
                    {"field": "has_rings", "op": "truthy"},
                    {"field": "underwater_decoration_display", "op": "eq", "value": "CRYSTALS"},
                ]},
            }, ensure_ascii=False), encoding="utf-8")
            item = registry.validate_file(source, "filter")
        compact = compact_runtime_result({
            "slot": 0, "weather_index": 12, "has_rings": True,
            "underwater_decoration_display": "CRYSTALS", "record_hex": "secret",
        }, item.data["required_fields"])
        self.assertEqual(compact["weather_index"], 12)
        self.assertTrue(compact["has_rings"])
        self.assertEqual(compact["underwater_decoration_display"], "CRYSTALS")
        self.assertNotIn("record_hex", compact)

    def test_database_results_and_stats_are_scoped_by_galaxy(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            database = SurveyDatabase(Path(directory) / "survey.db")
            for galaxy in (0, 205):
                portal = "000100000001"
                database.reserve(galaxy, portal)
                database.commit(galaxy, portal, [{
                    "portal": "100100000001", "slot": 0, "planet_size": 2,
                    "position": {"x": 0, "y": 0, "z": 0},
                    "generation": {"score": 100 + galaxy},
                }])
            self.assertEqual([row["galaxy"] for row in database.recent(galaxy_index=0)], [1])
            self.assertEqual(
                [row["galaxy"] for row in database.recent(galaxy_index=205)], [206],
            )
            self.assertEqual(database.stats(galaxy_index=0), {"systems": 1, "planets": 1})
            self.assertEqual(
                database.stats(galaxy_index=205), {"systems": 1, "planets": 1},
            )
            self.assertEqual(database.stats(), {"systems": 2, "planets": 2})
            database.close()

    def test_system_upload_status_migrates_and_updates_all_system_planets(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            database = SurveyDatabase(Path(directory) / "survey.db")
            database.reserve(0, "000100000001")
            database.commit(0, "000100000001", [
                {"portal": f"{slot + 1:X}00100000001", "slot": slot,
                 "planet_size": 2, "position": {"x": 0, "y": 0, "z": 0},
                 "generation": {"score": 100}}
                for slot in range(2)
            ])
            database.update_system_upload_status(
                0, "000100000001", "UPLOADED", "COMPLETED", 123,
            )
            rows = database.recent()
            self.assertEqual({row["generation"]["system_upload_status"] for row in rows},
                             {"UPLOADED"})
            self.assertEqual({row["generation"]["system_upload_checked_at_ns"] for row in rows},
                             {123})
            database.update_system_upload_status(
                0, "000100000001", "PENDING_OR_UNAVAILABLE", "TIMEOUT",
            )
            self.assertEqual(
                {row["generation"]["system_upload_status"] for row in database.recent()},
                {"UPLOADED"},
            )
            database.close()

    def test_discovery_unavailable_never_means_not_uploaded(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            database = SurveyDatabase(Path(directory) / "survey.db")
            database.reserve(8, "000100000001")
            database.update_system_upload_status(
                8, "000100000001", "PENDING_OR_UNAVAILABLE", "TIMEOUT",
            )
            database.commit(8, "000100000001", [{
                "portal": "100100000001", "slot": 0, "planet_size": 2,
                "position": {"x": 0, "y": 0, "z": 0}, "generation": {},
            }])
            result = database.recent()[0]["generation"]
            self.assertEqual(result["system_upload_status"], "PENDING_OR_UNAVAILABLE")
            self.assertEqual(result["system_upload_query_state"], "TIMEOUT")
            database.close()

    def test_compact_result_always_keeps_system_upload_status(self) -> None:
        result = compact_runtime_result({
            "slot": 0, "system_upload_status": "NOT_UPLOADED",
            "system_upload_query_state": "COMPLETED",
            "system_upload_checked_at_ns": 321,
        })
        self.assertEqual(result["system_upload_status"], "NOT_UPLOADED")
        self.assertEqual(result["system_upload_query_state"], "COMPLETED")

    def test_discovery_ipc_queue_is_bounded_and_cancelled(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            session = GameSession(root)
            session.feature_status = mock.Mock(return_value={"upload_status": {"available": True}})
            session.active_runtime = root / "active"
            session.active_runtime.mkdir()
            session._current_pid = mock.Mock(return_value=1234)
            for index in range(128):
                portal = f"0{index + 1:03X}00000000"
                result = session.request_system_upload_status(portal, 0)
                self.assertEqual(result["query_state"], "PENDING")
            limited = session.request_system_upload_status("0FFF00000000", 0)
            self.assertEqual(limited["query_state"], "QUEUE_LIMIT")
            requests = session.active_runtime / "discovery_requests"
            self.assertEqual(len(list(requests.glob("*.json"))), 128)
            session.cancel_pending_discovery_requests()
            self.assertEqual(list(requests.glob("*.json")), [])

    def test_cross_galaxy_discovery_uses_native_address_context(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            session = GameSession(root)
            session.feature_status = mock.Mock(return_value={"upload_status": {"available": True}})
            session.active_runtime = root / "active"
            session.active_runtime.mkdir()
            session._current_pid = mock.Mock(return_value=1234)
            result = session.request_system_upload_status("01A4FDDB6F1A", 205)
            self.assertEqual(result["status"], "PENDING_OR_UNAVAILABLE")
            self.assertEqual(result["query_state"], "PENDING")
            session._current_pid.assert_called_once()
            requests = list((session.active_runtime / "discovery_requests").glob("*.json"))
            self.assertEqual(len(requests), 1)
            payload = json.loads(requests[0].read_text(encoding="utf-8"))
            self.assertEqual(payload["galaxy_index"], 205)

    @unittest.skipUnless((Path(__file__).parents[1] / "framework/scoring/V1.6.8.txt").is_file(), "旧评分模板未随发布包分发")
    def test_intersection_plan_moves_structural_gates_before_score(self) -> None:
        root = Path(__file__).parents[1]
        with tempfile.TemporaryDirectory() as directory:
            registry = FrameworkRegistry(
                root / "framework", Path(directory) / "framework"
            )
            source = Path(directory) / "strict.json"
            source.write_text(json.dumps({
                "schema": "stellarry-gnat-filter-v1",
                "id": "test.strict",
                "label": "严格交集",
                "scoring_profile": "v1.6.8",
                "rule": {"all": [
                    {"field": "score", "op": "gte", "value": 110},
                    {"field": "lush_hqtree_numbers", "op": "subset", "value": [1, 2, 3]},
                    {"field": "category", "op": "eq", "value": "浮花"},
                ]},
            }, ensure_ascii=False), encoding="utf-8")
            filter_template = registry.validate_file(source, "filter")
            plan = compile_intersection_plan(
                registry.get("scoring", "v1.6.8"), filter_template,
            )
        self.assertEqual([gate.fields for gate in plan.pre_score_gates], [
            ("category",), ("lush_hqtree_numbers",),
        ])
        self.assertEqual([gate.fields for gate in plan.post_score_gates], [("score",)])
        runtime = plan.runtime_request()
        self.assertEqual(runtime["schema"], "stellarry-gnat-runtime-stage-plan-v1")
        self.assertEqual(
            [gate["fields"] for gate in runtime["pre_score_gates"]],
            [["category"], ["lush_hqtree_numbers"]],
        )
        self.assertEqual(
            runtime["pre_score_gates"][0]["rule"],
            {"field": "category", "op": "eq", "value": "浮花"},
        )
        self.assertEqual(runtime["native_category_subtypes"], [14])

    @unittest.skipUnless((Path(__file__).parents[1] / "framework/scoring/V1.6.8.txt").is_file(), "旧评分模板未随发布包分发")
    def test_native_category_gate_fails_open_when_unknown_categories_pass(self) -> None:
        root = Path(__file__).parents[1]
        with tempfile.TemporaryDirectory() as directory:
            registry = FrameworkRegistry(
                root / "framework", Path(directory) / "framework"
            )
            source = Path(directory) / "not-floating.json"
            source.write_text(json.dumps({
                "schema": "stellarry-gnat-filter-v1",
                "id": "test.not-floating",
                "label": "排除浮花",
                "scoring_profile": "v1.6.8",
                "rule": {"field": "category", "op": "ne", "value": "浮花"},
            }, ensure_ascii=False), encoding="utf-8")
            plan = compile_intersection_plan(
                registry.get("scoring", "v1.6.8"),
                registry.validate_file(source, "filter"),
            )
        self.assertNotIn("native_category_subtypes", plan.runtime_request())

    @unittest.skipUnless((Path(__file__).parents[1] / "framework/scoring/V1.6.8.txt").is_file(), "旧评分模板未随发布包分发")
    def test_intersection_plan_keeps_colour_alternatives_atomic(self) -> None:
        root = Path(__file__).parents[1]
        with tempfile.TemporaryDirectory() as directory:
            registry = FrameworkRegistry(
                root / "framework", Path(directory) / "framework"
            )
            source = Path(directory) / "colours.json"
            source.write_text(json.dumps({
                "schema": "stellarry-gnat-filter-v1",
                "id": "test.colours",
                "label": "白草或黄草黄树",
                "scoring_profile": "v1.6.8",
                "rule": {"all": [
                    {"field": "category", "op": "eq", "value": "浮花"},
                    {"any": [
                        {"field": "grass_colour_family", "op": "eq", "value": "White / pale neutral"},
                        {"all": [
                            {"field": "grass_colour_family", "op": "eq", "value": "Yellow"},
                            {"field": "leaf_colour_family", "op": "eq", "value": "Yellow"},
                        ]},
                    ]},
                    {"field": "score_with_grass", "op": "gte", "value": 110},
                ]},
            }, ensure_ascii=False), encoding="utf-8")
            filter_template = registry.validate_file(source, "filter")
            plan = compile_intersection_plan(
                registry.get("scoring", "v1.6.8"), filter_template,
            )
        self.assertEqual(len(plan.pre_score_gates), 2)
        self.assertEqual(plan.pre_score_gates[0].fields, ("category",))
        self.assertEqual(
            plan.pre_score_gates[1].fields,
            ("grass_colour_family", "leaf_colour_family"),
        )
        self.assertEqual(plan.post_score_gates[0].fields, ("score_with_grass",))

    @unittest.skipUnless((Path(__file__).parents[1] / "framework/scoring/V1.6.8.txt").is_file(), "旧评分模板未随发布包分发")
    def test_runtime_category_gate_intersects_ui_categories(self) -> None:
        root = Path(__file__).parents[1]
        with tempfile.TemporaryDirectory() as directory:
            registry = FrameworkRegistry(
                root / "framework", Path(directory) / "framework"
            )
            plan = compile_intersection_plan(
                registry.get("scoring", "v1.6.8"),
                registry.get("filter", "universal.no_filter"),
            )
        request = plan.runtime_request(["浮花", "泡泡"])
        self.assertEqual(request["native_category_subtypes"], [7, 14])
    @staticmethod
    def _calibration_text(*, extra_descriptor_candidate: bool = False,
                          duplicate_verified_target: bool = False) -> bytes:
        profile = PROFILES[0]
        # Reserve an entry stub that directly calls every fixture function.
        # The entry-anchored calibrator must be able to reach every anchor
        # without falling back to a full .text scan.
        code = bytearray(b"\x90" * 0x200)
        locations: dict[str, list[int]] = {}

        def append_pattern(name: str, signature: str) -> int:
            pattern, mask = _compile_pattern(signature)
            start = len(code)
            code.extend(value if mask[index] else 0xA5 for index, value in enumerate(pattern))
            code.extend(b"\xCC" * 64)
            locations.setdefault(name, []).append(start)
            return start

        for name, signature in profile.signatures.items():
            append_pattern(name, signature)
        for name, (signature, _delta, _target) in profile.callsites.items():
            if name not in profile.signatures:
                append_pattern(name, signature)
        if extra_descriptor_candidate:
            signature = profile.callsites["descriptor_callsite_0"][0]
            append_pattern("descriptor_callsite_0", signature)

        recursive = locations["descriptor_recursive"][0]
        for name, (signature, call_ordinal, target_name) in profile.callsites.items():
            for candidate_index, start in enumerate(locations[name]):
                call = start + _relative_call_offsets(signature)[call_ordinal]
                target = recursive if target_name == "descriptor_recursive" else 0
                if extra_descriptor_candidate and name == "descriptor_callsite_0" and candidate_index == 1:
                    target = recursive if duplicate_verified_target else 1
                struct.pack_into("<i", code, call + 1, target - (call + 5))
        callback = locations["restore_ui_action"][0]
        prepare = locations["restore_options_prepare"][0]
        root_slot = max(len(code) + 0x1000, 0x10000)
        struct.pack_into("<I", code, prepare + 2, 0x318974)
        struct.pack_into("<I", code, prepare + 8, 0x318970)
        struct.pack_into("<i", code, callback + 7, root_slot - (callback + 11))
        struct.pack_into("<i", code, prepare + 23, root_slot - (prepare + 27))
        function_starts = sorted({position for positions in locations.values()
                                  for position in positions})
        cursor = 0
        for target in function_starts:
            if cursor + 5 >= 0x1F0:
                raise AssertionError("calibration fixture entry stub overflow")
            code[cursor] = 0xE8
            struct.pack_into("<i", code, cursor + 1, target - (cursor + 5))
            cursor += 5
        code[cursor] = 0xC3
        return bytes(code)

    def _write_calibration_pe(
        self,
        path: Path,
        code: bytes,
        *,
        extra_descriptor_candidate: bool = False,
        duplicate_verified_target: bool = False,
        overlay_size: int = 0,
    ) -> Path:
        profile = PROFILES[0]
        original = self._calibration_text(
            extra_descriptor_candidate=extra_descriptor_candidate,
            duplicate_verified_target=duplicate_verified_target,
        )
        starts: set[int] = set()
        for signature in profile.signatures.values():
            starts.update(_matches(original, signature))
        for signature, _ordinal, _target in profile.callsites.values():
            starts.update(_matches(original, signature))
        ordered = sorted(starts)
        if not ordered or ordered[0] < 0x200:
            raise AssertionError("calibration fixture entry stub overlaps functions")
        segments = [(0, ordered[0])]
        for index, start in enumerate(ordered):
            end = ordered[index + 1] if index + 1 < len(ordered) else len(original)
            segments.append((start, end))

        pe_offset = 0x80
        optional_size = 0xF0
        text_raw_offset = 0x400
        text_raw_size = (len(code) + 0x1FF) & ~0x1FF
        pdata_rva = 0x1000 + ((len(code) + 0xFFF) & ~0xFFF)
        pdata_raw_offset = text_raw_offset + text_raw_size
        entries_size = len(segments) * 12
        unwind_rvas = [pdata_rva + entries_size + index * 4
                       for index in range(len(segments))]
        pdata_data = bytearray(entries_size + len(segments) * 4)
        for index, (begin, end) in enumerate(segments):
            struct.pack_into(
                "<III", pdata_data, index * 12,
                0x1000 + begin, 0x1000 + end, unwind_rvas[index],
            )
            struct.pack_into(
                "<BBBB", pdata_data, entries_size + index * 4,
                1, 0, 0, 0,
            )
        pdata_raw_size = (len(pdata_data) + 0x1FF) & ~0x1FF
        image_size = (pdata_rva + len(pdata_data) + 0xFFF) & ~0xFFF
        payload = bytearray(pdata_raw_offset + pdata_raw_size + overlay_size)
        payload[:2] = b"MZ"
        struct.pack_into("<I", payload, 0x3C, pe_offset)
        payload[pe_offset:pe_offset + 4] = b"PE\0\0"
        struct.pack_into("<H", payload, pe_offset + 4, 0x8664)
        struct.pack_into("<H", payload, pe_offset + 6, 2)
        struct.pack_into("<H", payload, pe_offset + 20, optional_size)
        struct.pack_into("<H", payload, pe_offset + 22, 0x22)
        optional = pe_offset + 24
        struct.pack_into("<H", payload, optional, 0x20B)
        struct.pack_into("<I", payload, optional + 16, 0x1000)
        struct.pack_into("<Q", payload, optional + 24, 0x140000000)
        struct.pack_into("<I", payload, optional + 32, 0x1000)
        struct.pack_into("<I", payload, optional + 36, 0x200)
        struct.pack_into("<I", payload, optional + 56, image_size)
        struct.pack_into("<I", payload, optional + 60, text_raw_offset)
        struct.pack_into("<I", payload, optional + 108, 16)
        struct.pack_into(
            "<II", payload, optional + 112 + 3 * 8,
            pdata_rva, len(segments) * 12,
        )
        sections = optional + optional_size
        payload[sections:sections + 8] = b".text\0\0\0"
        struct.pack_into(
            "<IIII", payload, sections + 8,
            len(code), 0x1000, text_raw_size, text_raw_offset,
        )
        struct.pack_into("<I", payload, sections + 36, 0x60000020)
        data_section = sections + 40
        payload[data_section:data_section + 8] = b".pdata\0\0"
        struct.pack_into(
            "<IIII", payload, data_section + 8,
            len(pdata_data), pdata_rva, pdata_raw_size, pdata_raw_offset,
        )
        struct.pack_into("<I", payload, data_section + 36, 0x40000040)
        payload[text_raw_offset:text_raw_offset + len(code)] = code
        payload[pdata_raw_offset:pdata_raw_offset + len(pdata_data)] = pdata_data
        path.write_bytes(payload)
        return path

    def test_universal_filter_accepts_every_scoring_profile_and_planet(self) -> None:
        root = Path(__file__).parents[1]
        with tempfile.TemporaryDirectory() as directory:
            registry = FrameworkRegistry(
                root / "framework", Path(directory) / "framework"
            )
            universal = registry.get("filter", "universal.no_filter")
            self.assertTrue(universal.supports_scoring_profile("v1.6.7"))
            self.assertTrue(universal.supports_scoring_profile("v1.6.8"))
            self.assertTrue(universal.supports_scoring_profile("future.version"))
            self.assertTrue(registry.evaluate_filter(universal.id, {}))

        script = (root / "web" / "app.js").read_text(encoding="utf-8")
        self.assertIn('item.scoringProfile === "*"', script)

    def test_runtime_calibration_ui_is_wired(self) -> None:
        root = Path(__file__).parents[1]
        page = (root / "web" / "index.html").read_text(encoding="utf-8")
        script = (root / "web" / "app.js").read_text(encoding="utf-8")
        self.assertIn('id="calibrateRuntime"', page)
        self.assertIn('api("/api/runtime/calibrate"', script)
        self.assertIn('const pid = selectedGamePid;', script)
        self.assertIn('body: JSON.stringify({ game_process_pid: pid })', script)
        self.assertIn('savedGamePid = pid;', script)
        self.assertIn('id="calibrationProgress"', page)
        self.assertIn('/api/runtime/calibration-progress', script)
        self.assertIn('const calibrationBlocked = !selectedGamePid', script)
        self.assertNotIn('calibrate.disabled = processBlocked', script)
        server_source = (root / "Stellarry_GNAT" / "web" / "server_core.py").read_text(encoding="utf-8")
        self.assertIn('self.state.calibrate_game_version(\n                    payload.get("game_process_pid")', server_source)

    def test_static_calibrator_requires_unique_complete_abi_profile(self) -> None:
        profile = PROFILES[0]
        code = self._calibration_text()
        with tempfile.TemporaryDirectory() as directory:
            executable = Path(directory) / "NMS.exe"
            self._write_calibration_pe(executable, code)
            result = inspect_executable(executable)
        self.assertEqual(result["profile"], profile.identifier)
        self.assertTrue(result["capabilities"]["planet_generation"])
        # This fixture supplies base ABI anchors but not palette writers.
        # Restore-point layout is calibrated independently of survey support.
        self.assertFalse(result["features"]["survey"]["available"])
        self.assertTrue(result["capabilities"]["restore_reload"])
        self.assertTrue(all(item["count"] == 1 for item in result["anchors"].values()))

    def test_calibration_reports_independent_features_when_main_anchors_fail(self) -> None:
        code = bytearray(self._calibration_text())
        for name in ("solar_constructor", "restore_ui_action"):
            position = _matches(bytes(code), PROFILES[0].signatures[name])[0]
            code[position] ^= 0x01
        with tempfile.TemporaryDirectory() as directory:
            executable = Path(directory) / "NMS.exe"
            self._write_calibration_pe(executable, bytes(code))
            result = inspect_executable(executable)
        self.assertFalse(result["capabilities"]["planet_generation"])
        self.assertFalse(result["capabilities"]["restore_reload"])
        self.assertEqual(
            set(result["features"]),
            {"survey", "full_preview", "upload_status", "restore_reload"},
        )
        self.assertIn("offset_checks", result["features"]["survey"])
        self.assertIn("offset_checks", result["features"]["upload_status"])

    def test_profile_object_offsets_are_reported_as_runtime_contract_not_exe_derived(self) -> None:
        code = self._calibration_text()
        with tempfile.TemporaryDirectory() as directory:
            executable = Path(directory) / "NMS.exe"
            self._write_calibration_pe(executable, code)
            result = inspect_executable(executable)
        fields = result["features"]["survey"]["layout_fields"]
        self.assertEqual({field["name"] for field in fields}, set(PROFILES[0].planet_abi))
        self.assertTrue(all(
            field["basis"] == "profile_constant_not_executable_derived"
            and field["status"] == "runtime_contract_pending"
            for field in fields
        ))
        self.assertEqual(
            len(result["features"]["restore_reload"]["offset_checks"][-2:]), 2
        )
        self.assertTrue(all(
            item["kind"] == "executable_instruction_immediate"
            for item in result["features"]["restore_reload"]["offset_checks"][-2:]
        ))

    def test_restore_calibration_survives_planet_generation_abi_change(self) -> None:
        code = bytearray(self._calibration_text())
        pattern, mask = _compile_pattern(PROFILES[0].signatures["solar_constructor"])
        materialized = bytes(
            value if mask[index] else 0xA5 for index, value in enumerate(pattern)
        )
        offset = code.find(materialized)
        self.assertGreaterEqual(offset, 0)
        code[offset] ^= 0x01
        with tempfile.TemporaryDirectory() as directory:
            executable = Path(directory) / "NMS.exe"
            self._write_calibration_pe(executable, bytes(code))
            result = inspect_executable(executable)
        self.assertFalse(result["capabilities"]["planet_generation"])
        self.assertTrue(result["capabilities"]["restore_reload"])
        self.assertFalse(result["features"]["survey"]["available"])
        self.assertTrue(result["features"]["restore_reload"]["available"])

    def test_static_calibration_ignores_unrelated_image_size_and_padding_changes(self) -> None:
        code = bytearray(self._calibration_text())
        # Simulate a non-planet update that changes unrelated code/padding and
        # appends an overlay while leaving the required function contracts intact.
        code[:] = bytes(0x90 if value == 0xCC else value for value in code)
        with tempfile.TemporaryDirectory() as directory:
            executable = Path(directory) / "NMS.exe"
            self._write_calibration_pe(
                executable, bytes(code), overlay_size=2 * 1024 * 1024,
            )
            payload_size = executable.stat().st_size
            result = inspect_executable(executable)
        self.assertEqual(result["profile"], PROFILES[0].identifier)
        self.assertTrue(result["capabilities"]["planet_generation"])
        self.assertEqual(result["file_size"], payload_size)

    def test_descriptor_callsite_accepts_only_candidate_with_verified_target(self) -> None:
        result = _inspect_profile(
            self._calibration_text(extra_descriptor_candidate=True), 0x1000, PROFILES[0]
        )
        anchor = result["anchors"]["descriptor_callsite_0"]
        self.assertEqual(anchor["shape_candidates"], 2)
        self.assertEqual(anchor["target_verified_count"], 1)
        self.assertTrue(result["capabilities"]["planet_generation"])

    def test_descriptor_callsite_rejects_non_unique_verified_target(self) -> None:
        result = _inspect_profile(
            self._calibration_text(
                extra_descriptor_candidate=True, duplicate_verified_target=True,
            ),
            0x1000, PROFILES[0],
        )
        self.assertEqual(
            result["anchors"]["descriptor_callsite_0"]["target_verified_count"], 2
        )
        self.assertFalse(result["capabilities"]["planet_generation"])

    def test_static_calibrator_rejects_missing_descriptor_anchor(self) -> None:
        code = bytearray(self._calibration_text())
        recursive, mask = _compile_pattern(PROFILES[0].signatures["descriptor_recursive"])
        materialized = bytes(
            value if mask[index] else 0xA5 for index, value in enumerate(recursive)
        )
        offset = code.find(materialized)
        self.assertGreaterEqual(offset, 0)
        code[offset] ^= 0x01
        result = _inspect_profile(bytes(code), 0x1000, PROFILES[0])
        self.assertFalse(result["capabilities"]["planet_generation"])

    def test_static_calibrator_does_not_approve_jump_without_manual_restore(self) -> None:
        code = bytearray(self._calibration_text())
        offset = _matches(bytes(code), PROFILES[0].signatures["restore_ui_action"])[0]
        code[offset] ^= 0x01
        result = _inspect_profile(bytes(code), 0x1000, PROFILES[0])
        self.assertTrue(result["capabilities"]["planet_generation"])
        self.assertFalse(result["capabilities"]["restore_reload"])

    def test_restore_calibration_reports_offsets_from_matched_executable_instructions(self) -> None:
        result = _inspect_profile(
            self._calibration_text(), 0x1000, PROFILES[0]
        )
        self.assertTrue(result["capabilities"]["restore_reload"])
        self.assertEqual(
            result["restore_offsets"],
            {
                "save_kind": 0x318974,
                "pending": 0x318970,
                "layout": "verified_instruction_immediates",
            },
        )

    def test_restore_constructor_calibration_ignores_unrelated_function_tail(self) -> None:
        code = bytearray(self._calibration_text())
        legacy_prepare = _matches(
            bytes(code), PROFILES[0].signatures["restore_options_prepare"]
        )[0]
        code[legacy_prepare] ^= 0x01

        callback = _matches(
            bytes(code), PROFILES[0].signatures["restore_ui_action"]
        )[0]
        callback_root = callback + 11 + struct.unpack_from("<i", code, callback + 7)[0]

        pattern, mask = _compile_pattern(RESTORE_PREPARE_CURRENT)
        prepare = len(code)
        code.extend(value if mask[index] else 0xA5 for index, value in enumerate(pattern))
        # This tail used to be part of the signature even though it is not
        # needed to prove the constructor call or recover the restore layout.
        code.extend(bytes.fromhex("F3 0F 10 0D 11 22 33 44 4C 8D 8D"))
        constructor = len(code)
        code.extend(bytes.fromhex("48 8D 05 00 00 00 00"))

        struct.pack_into("<I", code, prepare + 2, 0x418974)
        struct.pack_into("<I", code, prepare + 15, 0x418970)
        struct.pack_into("<i", code, prepare + 23, callback_root - (prepare + 27))
        struct.pack_into("<i", code, prepare + 28, constructor - (prepare + 32))
        struct.pack_into("<i", code, constructor + 3, 0)

        result = _inspect_profile(bytes(code), 0x1000, PROFILES[0])
        self.assertTrue(result["capabilities"]["restore_reload"])
        self.assertEqual(result["restore_offsets"]["layout"], "constructor")
        self.assertEqual(result["restore_offsets"]["save_kind"], 0x418974)
        self.assertEqual(result["restore_offsets"]["pending"], 0x418970)

    def test_restore_calibration_rejects_invalid_embedded_layout_offsets(self) -> None:
        code = bytearray(self._calibration_text())
        offset = _matches(bytes(code), PROFILES[0].signatures["restore_options_prepare"])[0]
        # Break the save-kind/pending relationship while retaining the rest of
        # the surrounding calibration fixture.
        struct.pack_into("<I", code, offset + 2, 0x318978)
        result = _inspect_profile(bytes(code), 0x1000, PROFILES[0])
        self.assertTrue(result["capabilities"]["planet_generation"])
        self.assertFalse(result["capabilities"]["restore_reload"])

    def test_restore_calibration_accepts_moved_callback_member_offset(self) -> None:
        code = bytearray(self._calibration_text())
        offset = _matches(bytes(code), PROFILES[0].signatures["restore_ui_action"])[0]
        struct.pack_into("<I", code, offset + 16, 0x859090)
        result = _inspect_profile(bytes(code), 0x1000, PROFILES[0])
        self.assertTrue(result["capabilities"]["restore_reload"])

    def test_restore_calibration_requires_options_slot_preparation(self) -> None:
        code = bytearray(self._calibration_text())
        offset = _matches(bytes(code), PROFILES[0].signatures["restore_options_prepare"])[0]
        code[offset + 2] ^= 1
        result = _inspect_profile(bytes(code), 0x1000, PROFILES[0])
        self.assertTrue(result["capabilities"]["planet_generation"])
        self.assertFalse(result["capabilities"]["restore_reload"])

    def test_restore_readiness_requires_all_native_hooks(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            log = root / "nms170268_bridge.log"
            log.write_text(
                "manual restore UI action resolved\n"
                "restore layout verified; source=live-executable-instructions; "
                "save_kind_offset=0x318974; pending_offset=0x318970\n"
                "state change probe installed\n",
                encoding="utf-8",
            )
            self.assertFalse(GameSession._restore_bridge_ready(root))
            with log.open("a", encoding="utf-8") as stream:
                stream.write("game state probe installed\n")
            self.assertTrue(GameSession._restore_bridge_ready(root))

    def test_restore_readiness_rejects_missing_or_invalid_layout_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            log = root / "nms170268_bridge.log"
            log.write_text(
                "manual restore UI action resolved\n"
                "state change probe installed\n"
                "game state probe installed\n",
                encoding="utf-8",
            )
            self.assertFalse(GameSession._restore_bridge_ready(root))
            with log.open("a", encoding="utf-8") as stream:
                stream.write(
                    "restore layout verified; source=live-executable-instructions; "
                    "save_kind_offset=0x318978; pending_offset=0x318970\n"
                )
            self.assertFalse(GameSession._restore_bridge_ready(root))

    def test_calibrated_hash_is_loaded_only_after_runtime_verification(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = CompatibilityStore(Path(directory) / "compatibility.json")
            self.assertIsNone(store.package_for("A" * 64))
            store.save_verified(
                {
                    "sha256": "A" * 64,
                    "package": "adaptive_v7x_36c0",
                    "capabilities": {"planet_generation": True, "restore_reload": False},
                },
                {"deterministic_runs": 2, "planet_count": 4},
            )
            self.assertEqual(store.package_for("A" * 64), "adaptive_v7x_36c0")

    def test_grade_rail_uses_scanner_master_button_style(self) -> None:
        app_script = (Path(__file__).parents[1] / "web" / "app.js").read_text(encoding="utf-8")
        self.assertIn('class="grade-button${item.name === activeGrade ? " selected" : ""}"', app_script)
        self.assertNotIn('class="${item.name === activeGrade ? "selected" : ""}" data-grade=', app_script)

    def test_public_styles_do_not_override_master_header_breakpoint(self) -> None:
        public_styles = (Path(__file__).parents[1] / "web" / "_public.css").read_text(encoding="utf-8")
        self.assertNotIn(".header-status{display:flex", public_styles.replace(" ", ""))
        self.assertNotIn(".header-status { display: flex", public_styles)

    def test_scanner_master_ui_behaviours_are_wired(self) -> None:
        app_script = (Path(__file__).parents[1] / "web" / "app.js").read_text(encoding="utf-8")
        for marker in (
            "function installPanelMode()",
            "function installPanelSync()",
            "function enhanceSelectControls()",
            "function bindSmoothScrolling()",
            'classList.toggle("is-scanning"',
            'document.documentElement.dataset.panel = panelMode',
            'classList.add("panel-nav-tools")',
            'classList.add("panel-nav-grade-toolbar")',
        ):
            self.assertIn(marker, app_script)
        self.assertNotIn('classList.toggle("scanning"', app_script)

    def test_addresses_are_nonsequential_safe_and_unique(self) -> None:
        generator = TimeAddressGenerator()
        values = [generator.next_system() for _ in range(2000)]
        self.assertEqual(len(values), len(set(values)))
        for value in values:
            system = int(value[1:4], 16)
            count = system_count(value[4:], 0)
            self.assertTrue(system < count or 0x3E9 <= system <= 0x428)
        self.assertTrue(all(value[0] == "0" and len(value) == 12 for value in values))

    def test_agreement_requires_exact_text(self) -> None:
        gate = AgreementGate()
        with self.assertRaises(ValueError):
            gate.accept("同意")
        gate.accept("我已确认并同意协议")
        gate.require()

    def test_database_reservation_survives_restart(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "survey.db"
            first = SurveyDatabase(path)
            self.assertTrue(first.reserve(0, "000100000001"))
            first.close()
            second = SurveyDatabase(path)
            self.assertFalse(second.reserve(0, "000100000001"))
            second.close()

    def test_long_scan_rows_survive_restart_and_are_keyset_pageable(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "survey.db"
            database = SurveyDatabase(path)
            systems = []
            for index in range(450):
                system = f"0{index:03X}{index:08X}"
                portal = f"1{system[1:]}"
                systems.append((0, system, [{
                    "portal": portal, "slot": 0, "planet_size": 2,
                    "position": {"x": index, "y": 0, "z": 0},
                    "generation": {"score": index, "grade": "S"},
                }]))
            database.commit_batch(systems)
            self.assertEqual(database.stats(0)["planets"], 450)
            database.close()

            reopened = SurveyDatabase(path)
            first = reopened.recent(galaxy_index=0, limit=200)
            second = reopened.recent(
                galaxy_index=0, before_id=min(row["id"] for row in first), limit=200,
            )
            third = reopened.recent(
                galaxy_index=0, before_id=min(row["id"] for row in second), limit=200,
            )
            identifiers = [row["id"] for row in (*first, *second, *third)]
            self.assertEqual([len(first), len(second), len(third)], [200, 200, 50])
            self.assertEqual(len(identifiers), len(set(identifiers)))
            self.assertEqual(reopened.stats(0)["planets"], 450)
            reopened.close()

    def test_database_implementation_never_prunes_archived_rows(self) -> None:
        source = (
            Path(__file__).parents[1] / "Stellarry_GNAT" / "user_data" / "database.py"
        ).read_text(encoding="utf-8")
        start = source.index("    def delete_records(")
        end = source.index("    def row_by_id(", start)
        automatic_paths = source[:start] + source[end:]
        self.assertNotIn("DELETE FROM planets", automatic_paths)
        self.assertNotIn("DELETE FROM generated_systems", automatic_paths)
        self.assertIn("PRAGMA wal_checkpoint(PASSIVE)", source)
        self.assertIn("PRAGMA wal_checkpoint(TRUNCATE)", source)

    def test_result_sync_loads_all_rows_then_only_database_changes(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            database = SurveyDatabase(Path(directory) / "survey.db")
            systems = []
            for index in range(450):
                system = f"0{index:03X}{index:08X}"
                systems.append((0, system, [{
                    "portal": f"1{system[1:]}", "slot": 0, "planet_size": 2,
                    "position": {"x": index, "y": 0, "z": 0},
                    "generation": {"score": index, "grade": "S"},
                }]))
            database.commit_batch(systems)
            state = State.__new__(State)
            state.database = database
            state.settings = {"galaxy": 1}
            state.session = FakeSession()
            initial = state.sync_results(1)
            self.assertTrue(initial["full"])
            self.assertEqual(len(initial["results"]), 450)

            database.mark_seen(initial["results"][0]["id"])
            delta = state.sync_results(1, since_ns=initial["sync_ns"])
            self.assertFalse(delta["full"])
            self.assertEqual(len(delta["results"]), 1)
            self.assertTrue(delta["results"][0]["seen"])
            database.close()

    def test_ui_uses_automatic_full_sync_and_virtual_rows(self) -> None:
        root = Path(__file__).parents[1]
        script = (root / "web" / "app.js").read_text(encoding="utf-8")
        markup = (root / "web" / "index.html").read_text(encoding="utf-8")
        self.assertNotIn("loadOlderResults", script)
        self.assertNotIn("加载更早记录", markup)
        self.assertIn("since_ns=", script)
        self.assertNotIn('class="virtual-spacer"', script)
        self.assertIn('id="resultPager"', markup)
        self.assertIn('drawPager(last)', script)
        self.assertIn("resultsByGrade", script)

    def test_archived_planet_seen_state_is_persistent(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            database = SurveyDatabase(Path(directory) / "survey.db")
            self.assertTrue(database.reserve(0, "000100000001"))
            database.commit(0, "000100000001", [{
                "portal": "100100000001", "slot": 0, "planet_size": 2,
                "position": {"x": 1.0, "y": 2.0, "z": 3.0},
                "generation": {"score": 120, "grade": "SSS"},
            }])
            row = database.recent()[0]
            self.assertFalse(row["seen"])
            database.mark_seen(row["id"])
            self.assertTrue(database.recent()[0]["seen"])
            database.close()

    def test_scan_database_stores_compact_and_upgrades_full_detail(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            database = SurveyDatabase(Path(directory) / "survey.db")
            database.commit(0, "000100000001", [{
                "portal": "100100000001", "slot": 0, "planet_size": 2,
                "position": {"x": 1.0, "y": 2.0, "z": 3.0},
                "generation": compact_runtime_result({
                    "score": 120, "grade": "SSS", "category": "浮花",
                    "record_hex": "DO-NOT-STORE",
                    "full_detail_contract": {"groups": ["DO-NOT-STORE"]},
                }),
            }])
            compact = database.recent()[0]
            self.assertFalse(compact["detail_available"])
            self.assertNotIn("record_hex", compact["generation"])
            self.assertNotIn("full_detail_contract", compact["generation"])
            upgraded = database.upgrade_detail(compact["id"], {
                **compact["generation"],
                "full_detail_contract": {"groups": []},
            })
            self.assertTrue(upgraded["detail_available"])
            self.assertIn("full_detail_contract", upgraded["generation"])
            self.assertEqual(upgraded["compact_generation"]["score"], 120)
            database.close()

    @unittest.skipUnless((Path(__file__).parents[1] / "framework/scoring/V1.6.8.txt").is_file(), "旧评分模板未随发布包分发")
    def test_compact_detail_projects_stored_facts_and_deductions(self) -> None:
        root = Path(__file__).parents[1]
        with tempfile.TemporaryDirectory() as directory:
            registry = FrameworkRegistry(
                root / "framework", Path(directory) / "framework"
            )
            flags = score_flag_bit("base") | score_flag_bit("flying_worm")
            contract = build_compact_detail_contract(
                {
                    "score": -5, "grade": "E", "category": "浮花",
                    "score_flags": flags, "score_flags_known_mask": flags,
                    "scoring_profile": "v1.6.8",
                },
                portal="100100000001", galaxy=8, slot=0, planet_size=2,
                position={"x": 1.0, "y": 2.0, "z": 3.0},
                scoring_template=registry.get("scoring", "v1.6.8"),
            )
        labels = {
            item["label"]
            for group in contract["groups"] for item in group["items"]
        }
        self.assertIn("飞行蠕虫（含眼型）", labels)
        self.assertNotIn("天气", labels)
        self.assertIn(
            {"label": "飞行蠕虫（含眼型）扣分", "points": -30},
            contract["score_breakdown"]["items"],
        )

    @unittest.skipUnless((Path(__file__).parents[1] / "framework/scoring/V1.6.8.txt").is_file(), "旧评分模板未随发布包分发")
    def test_result_presentation_does_not_call_game_runtime(self) -> None:
        root = Path(__file__).parents[1]
        with tempfile.TemporaryDirectory() as directory:
            database = SurveyDatabase(Path(directory) / "survey.db")
            database.commit(0, "000100000001", [{
                "portal": "100100000001", "slot": 0, "planet_size": 2,
                "position": {"x": 1, "y": 2, "z": 3},
                "generation": {
                    "score": 110, "grade": "S", "category": "浮花",
                    "score_flags": score_flag_bit("base"),
                    "score_flags_known_mask": score_flag_bit("base"),
                    "scoring_profile": "v1.6.8",
                },
            }])
            state = State.__new__(State)
            state.database = database
            state.settings = {"scoring_profile": "v1.6.8"}
            state.framework = FrameworkRegistry(
                root / "framework", Path(directory) / "framework"
            )
            state.session = mock.Mock()
            rows = state.present_results()
            self.assertIn("compact_detail_contract", rows[0]["generation"])
            self.assertGreaterEqual(
                sum(len(group["items"]) for group in rows[0]["generation"]["compact_detail_contract"]["groups"]),
                8,
            )
            state.session.survey_system.assert_not_called()
            database.close()

    def test_stored_full_detail_is_reprojected_without_runtime_evidence(self) -> None:
        root = Path(__file__).parents[1]
        with tempfile.TemporaryDirectory() as directory:
            database = SurveyDatabase(Path(directory) / "survey.db")
            database.commit(0, "000100000001", [{
                "portal": "100100000001", "slot": 0, "planet_size": 2,
                "position": {"x": 1, "y": 2, "z": 3},
                "generation": {"score": 110, "grade": "S"},
            }])
            row_id = database.recent()[0]["id"]
            database.upgrade_detail(row_id, {
                "score": 110, "grade": "S", "runtime_semantic_available": True,
                "full_detail_contract": {"groups": [{
                    "id": "runtime_evidence", "title": "旧证据", "items": [{"key": "old"}],
                }]},
            })
            state = State.__new__(State)
            state.database = database
            state.settings = {"scoring_profile": "v1.6.8"}
            state.framework = FrameworkRegistry(
                root / "framework", Path(directory) / "framework"
            )
            state.session = mock.Mock()
            presented = state.present_results()[0]
            groups = presented["generation"]["full_detail_contract"]["groups"]
            self.assertNotIn("runtime_evidence", {group["id"] for group in groups})
            state.session.survey_system.assert_not_called()
            database.close()

    def test_zero_hit_system_is_committed_as_completed(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            database = SurveyDatabase(Path(directory) / "survey.db")
            session = FakeSession()
            scanner = SurveyScanner(
                database, session, transform=lambda _item: None,
                rate_limit=None,
            )
            scanner.start(1)
            deadline = time.monotonic() + 2.0
            while scanner.state.snapshot()["systems"] < 2 and time.monotonic() < deadline:
                time.sleep(0.01)
            scanner.stop()
            self.assertGreaterEqual(database.stats()["systems"], 1)
            self.assertEqual(database.stats()["planets"], 0)
            self.assertEqual(session.discovery_requests, [])
            database.close()

    def test_legacy_full_generation_remains_available_after_schema_migration(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            database = SurveyDatabase(Path(directory) / "survey.db")
            database.commit(0, "000100000001", [{
                "portal": "100100000001", "slot": 0, "planet_size": 2,
                "position": {"x": 0, "y": 0, "z": 0},
                "generation": {"score": 110, "full_detail_contract": {"groups": []}},
            }])
            self.assertTrue(database.recent()[0]["detail_available"])
            database.close()

    def test_unlimited_benchmark_mode_does_not_call_production_limiter(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            database = SurveyDatabase(Path(directory) / "survey.db")
            scanner = SurveyScanner(database, FakeSession(), rate_limit=None)
            with mock.patch.object(
                type(scanner.limit), "consume", side_effect=AssertionError("rate limited")
            ) as consume:
                scanner.start(1)
                deadline = time.monotonic() + 1.0
                while scanner.state.snapshot()["systems"] < 2 and time.monotonic() < deadline:
                    time.sleep(0.01)
                scanner.stop()
                self.assertGreaterEqual(scanner.state.snapshot()["systems"], 2)
                consume.assert_not_called()
            database.close()

    def test_production_scanner_keeps_fifty_planets_per_second_limit(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            database = SurveyDatabase(Path(directory) / "survey.db")
            scanner = SurveyScanner(database, FakeSession())
            self.assertEqual(scanner.rate_limit, 50.0)
            database.close()

    def test_writer_flushes_visible_results_before_large_batch_is_full(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            database = SurveyDatabase(Path(directory) / "survey.db")
            try:
                scanner = SurveyScanner(database, FakeSession())
                scanner._policy = RuntimePolicy(100, 2, 1, "normal")
                scanner._writer_thread = threading.Thread(target=scanner._writer_loop)
                scanner._writer_thread.start()
                scanner._writes.put((0, "000100000001", [{
                    "portal": "100100000001", "slot": 0, "planet_size": 2,
                    "position": {"x": 1.0, "y": 2.0, "z": 3.0},
                    "generation": {"score": 120, "grade": "SSS"},
                }]))
                deadline = time.monotonic() + 1.5
                while database.stats()["planets"] == 0 and time.monotonic() < deadline:
                    time.sleep(0.02)
                scanner._writes.put(None)
                scanner._writer_thread.join(timeout=2)
                self.assertEqual(database.stats()["planets"], 1)
            finally:
                database.close()

    def test_recorded_count_and_grade_counts_follow_database_results(self) -> None:
        app_script = (Path(__file__).parents[1] / "web" / "app.js").read_text(encoding="utf-8")
        self.assertIn('$("#planets").textContent = Number(meta.database?.planets || 0);', app_script)
        self.assertIn("if (!activeGradeExplicit && results.length)", app_script)
        self.assertGreaterEqual(
            app_script.count("renderGradeRail(window.currentGrades || []);"), 3,
        )

    def test_parameter_draft_survives_automatic_refresh_until_saved(self) -> None:
        app_script = (Path(__file__).parents[1] / "web" / "app.js").read_text(encoding="utf-8")
        self.assertIn("let searchParametersDirty = false;", app_script)
        self.assertIn(
            'if (!searchParametersDirty && document.activeElement !== $("#minimumInput"))',
            app_script,
        )
        self.assertIn('input.addEventListener("input", () => {', app_script)
        self.assertGreaterEqual(app_script.count("searchParametersDirty = false;"), 3)

    def test_native_window_uses_tauri_main_and_independent_window_controls(self) -> None:
        server = (Path(__file__).parents[1] / "desktop" / "src" / "main.rs").read_text(
            encoding="utf-8"
        )
        for marker in (
            ".decorations(false).resizable(true).center()",
            "window.start_dragging()",
            "window.minimize()",
            "window.unmaximize()",
            "window.maximize()",
        ):
            self.assertIn(marker, server)

    def test_manual_refresh_reuses_scanner_refresh_guards(self) -> None:
        app_script = (Path(__file__).parents[1] / "web" / "app.js").read_text(encoding="utf-8")
        for marker in (
            "function markRefreshPending(pending = true)",
            "function applyRefreshMode(mode)",
            "async function refresh(automaticRequest = false, hydrateControls = false)",
            'if (automaticRequest && refreshMode !== "auto") return;',
            "const hydrate = hydrateControls || !accepted;",
            "if (hydrate) {",
            'if (refreshMode === "auto" && (!accepted || lastScanRunning || lastSecondaryRunning || lastScanFinishing)) refresh(true);',
            "else if (lastScanRunning || lastSecondaryRunning || lastScanFinishing) markRefreshPending(true);",
        ):
            self.assertIn(marker, app_script)
        self.assertIn('$("#refreshButton").onclick = () => refresh(false);', app_script)
        self.assertIn("refresh(false, true);", app_script)

    def test_refresh_mode_change_does_not_overwrite_unsaved_settings(self) -> None:
        app_script = (Path(__file__).parents[1] / "web" / "app.js").read_text(
            encoding="utf-8"
        )
        calibration = app_script.index('$("#calibrateRuntime").onclick')
        begin = app_script.index('$$(".refresh-mode-option")', calibration)
        end = app_script.index('$("#coordinateInput")', begin)
        handler = app_script[begin:end]
        self.assertIn("await refresh(true);", handler)
        self.assertNotIn("await refresh();", handler)

    def test_full_detail_button_reuses_coordinate_preview_channel(self) -> None:
        root = Path(__file__).parents[1]
        app_script = (root / "web" / "app.js").read_text(encoding="utf-8")
        server = (root / "Stellarry_GNAT" / "web" / "server_core.py").read_text(
            encoding="utf-8"
        )
        button_begin = app_script.index('const fullDetailButton = $("#generateFullDetail")')
        button_end = app_script.index('const headingJump = $("#detailNativeJump")', button_begin)
        handler = app_script[button_begin:button_end]
        self.assertIn('$("#coordinateInput").value = portal;', handler)
        self.assertIn('$("#coordinateSearchForm").requestSubmit();', handler)
        self.assertNotIn('/api/result/full-detail', handler)
        self.assertNotIn('self.path == "/api/result/full-detail"', server)
        self.assertNotIn("def generate_full_detail(", server)

    def test_ui_audit_guards_settings_drafts_from_automatic_refresh(self) -> None:
        audit = (Path(__file__).parents[1] / "tools" / "audit_ui_functions.js").read_text(
            encoding="utf-8"
        )
        self.assertIn("autoRefreshPreservesSettingsDraft", audit)
        self.assertIn("await refresh(true);", audit)

    def test_detail_jump_uses_scanner_surface_single_reload_route(self) -> None:
        app_script = (Path(__file__).parents[1] / "web" / "app.js").read_text(
            encoding="utf-8"
        )
        self.assertIn('api("/api/restore-point/native-jump"', app_script)
        self.assertIn('$("#jumpSelected").onclick = () => jumpToResult(', app_script)
        self.assertIn("游戏将自动执行一次恢复点重载", app_script)
        jump_source = (
            Path(__file__).parents[1]
            / "Stellarry_GNAT"
            / "integrations"
            / "native_coordinate_jump.py"
        ).read_text(encoding="utf-8")
        self.assertIn("SCANNER_VALIDATED_RADIAL_CANDIDATE", jump_source)
        self.assertIn("def atmospheric_candidate(", jump_source)
        self.assertIn("final = atmospheric_candidate(center, size)", jump_source)
        self.assertIn('"surface_game_raycast_used": False', jump_source)
        self.assertNotIn("resolve_surface_position(", jump_source)

    def test_restore_reload_uses_native_manual_restore_ui_action(self) -> None:
        source = (
            Path(__file__).parents[1]
            / "native_runtime"
            / "source"
            / "game_runtime"
            / "bridge.cpp"
        ).read_text(encoding="utf-8")
        begin = source.index("bool consume_restore_reload_request")
        end = source.index("void write_absolute_jump", begin)
        worker = source[begin:end]
        uninstalled = worker.index("uninstall_game_state_probe(bridge_module)")
        pending = worker.index("kReloadPendingOffset) = 1")
        self.assertLess(pending, uninstalled)
        self.assertIn("kReloadSaveKindOffset) = 1", worker)
        self.assertIn("g_manual_restore_ui_action();", worker)
        self.assertIn('"submitted\\\":true', worker)
        self.assertIn('"trigger\\\":\\\"native_options_manual_restore', worker)
        self.assertIn("constexpr char kManualRestoreUiAction[]", source)
        self.assertIn("48 81 C1 ? ? ? ?", source)
        self.assertIn("kRestoreOptionsPrepare", source)
        self.assertIn("prepare_root_slot != g_root_global_slot", source)
        self.assertIn("std::uintptr_t kReloadPendingOffset = 0;", source)
        self.assertIn("std::memcpy(&kind, bytes + 2, sizeof(kind));", source)
        self.assertIn(
            "std::memcpy(&pending, bytes + (constructor_layout ? 15 : 8), sizeof(pending));",
            source,
        )
        self.assertIn("restore layout verified; source=", source)
        self.assertNotIn("kReloadPendingOffset = 0x318970", source)
        self.assertNotIn("kReloadSaveKindOffset = 0x318974", source)
        state_begin = source.index('extern "C" void __fastcall state_change_detour')
        state_end = source.index('extern "C" void __fastcall player_state_load_detour', state_begin)
        state_change = source[state_begin:state_end]
        self.assertNotIn("g_state_change_original(self,", state_change)
        self.assertNotIn("MODESELECTOR", state_change)
        game_state_begin = source.index(
            'extern "C" void __fastcall game_state_update_detour(void* self, float time_step) {'
        )
        game_state_end = source.index("bool install_game_state_probe", game_state_begin)
        self.assertIn("consume_restore_reload_request", source[game_state_begin:game_state_end])
        restore_begin = source.index("if (restore_reload_enabled) {")
        restore_end = source.index("} else {", restore_begin)
        restore_install = source[restore_begin:restore_end]
        self.assertIn("install_game_state_probe(bridge_module)", restore_install)
        self.assertNotIn("install_application_probe(bridge_module)", restore_install)
        self.assertIn("install_state_change_probe(bridge_module)", restore_install)
        self.assertNotIn("install_player_state_load_probe", restore_install)
        self.assertNotIn("install_spawn_state_consumer_probe", restore_install)
        self.assertIn('std::strncmp(state_name, "APPVIEW", sizeof(state_name)) == 0', state_change)
        self.assertIn("rearm_game_state_probe(g_bridge_module)", state_change)

    def test_restore_reload_converts_portal_planet_to_zero_based_index(self) -> None:
        source = (
            Path(__file__).parents[1]
            / "native_runtime" / "source" / "game_runtime" / "bridge.cpp"
        ).read_text(encoding="utf-8")
        begin = source.index("bool parse_teleport_request")
        end = source.index("bool readable_range", begin)
        parser = source[begin:end]
        self.assertIn("destination.planet = planet - 1;", parser)
        self.assertNotIn("destination.planet = planet;", parser)

    def test_restore_destination_hooks_only_confirm_refreshed_native_data(self) -> None:
        source = (
            Path(__file__).parents[1]
            / "native_runtime" / "source" / "game_runtime" / "bridge.cpp"
        ).read_text(encoding="utf-8")
        begin = source.index('extern "C" void __fastcall player_state_load_detour')
        end = source.index("bool install_player_state_load_probe", begin)
        detour = source[begin:end]
        self.assertIn("player_state_data_matches_destination(", detour)
        self.assertNotIn("write_destination_to_player_state", detour)
        self.assertNotIn("std::memcpy", detour)

    def test_surface_resolution_keeps_shared_dispatcher_installed(self) -> None:
        source = (
            Path(__file__).parents[1]
            / "native_runtime"
            / "source"
            / "game_runtime"
            / "bridge.cpp"
        ).read_text(encoding="utf-8")
        begin = source.index("bool consume_surface_resolve_request")
        end = source.index("bool resolve_manual_restore_ui_action", begin)
        worker = source[begin:end]
        self.assertNotIn("uninstall_game_state_probe", worker)

    def test_surface_raycast_trampoline_preserves_live_rax(self) -> None:
        source = (
            Path(__file__).parents[1]
            / "native_runtime" / "source" / "game_runtime" / "bridge.cpp"
        ).read_text(encoding="utf-8")
        begin = source.index("bool resolve_surface_positioning")
        end = source.index("bool consume_surface_resolve_request", begin)
        resolver = source[begin:end]
        self.assertIn(
            "write_absolute_indirect_jump(trampoline + copied, match.address + copied)",
            resolver,
        )
        self.assertNotIn(
            "write_absolute_jump(trampoline + copied, match.address + copied)",
            resolver,
        )

    def test_discovery_status_requires_exact_record_and_does_not_hook_callbacks(self) -> None:
        source = (
            Path(__file__).parents[1]
            / "native_runtime" / "source" / "game_runtime" / "bridge.cpp"
        ).read_text(encoding="utf-8")
        begin = source.index("bool install_discovery_query")
        end = source.index("bool resolve_planet_positions_generator", begin)
        discovery = source[begin:end]
        self.assertNotIn("write_absolute_jump", discovery)
        self.assertNotIn("discovery_callback_detour", source)
        self.assertNotIn('found ? "UPLOADED"', source)
        self.assertIn("if (lookup > 0)", discovery)
        self.assertIn('result.query_state = "NATIVE_NOT_UPLOADED"', discovery)
        self.assertIn("record != nullptr", discovery)
        self.assertIn("state == 2 || state == 4", discovery)
        self.assertIn('result.query_state = "UPLOAD_PENDING"', discovery)

    def test_single_stage_jump_does_not_enable_unused_surface_raycast_hook(self) -> None:
        source = (
            Path(__file__).parents[1]
            / "Stellarry_GNAT" / "integrations" / "game_session.py"
        ).read_text(encoding="utf-8")
        self.assertNotIn(
            '(dispatcher / "nms170671_surface_resolve.enable").write_text', source
        )
        self.assertNotIn(
            '(package / "nms170671_surface_resolve.enable").write_text', source
        )
        self.assertGreaterEqual(
            source.count('"nms170671_surface_resolve.enable").unlink(missing_ok=True)'), 2
        )

    def test_native_surface_jump_validates_and_forwards_user_galaxy(self) -> None:
        state = State.__new__(State)
        state.settings = {"galaxy": 8, "save_directory": "C:/NMS/save", "save_slot": 3}
        state.scanner = mock.Mock()
        state.scanner.state.snapshot.return_value = {"running": False}
        state.session = mock.Mock()
        expected = {"status": "RUNTIME_NATIVE_SURFACE_RELOAD_COMMITTED"}
        with mock.patch(
            "Stellarry_GNAT.web.server_core.jump_to_planet_native",
            return_value=expected,
        ) as jump:
            result = state.native_surface_jump({
                "portal": "2108FE3B35A2", "galaxy": 1,
            })
        self.assertEqual(result, expected)
        jump.assert_called_once_with(
            state.session, "2108FE3B35A2", 0, RestoreSelection(Path("C:/NMS/save").resolve(), 3),
        )

        state.scanner.state.snapshot.return_value = {"running": True}
        with self.assertRaisesRegex(RuntimeError, "停止当前勘测任务"):
            state.native_surface_jump({"portal": "2108FE3B35A2", "galaxy": 1})

    def test_scan_uses_native_result_and_stays_within_rate_limit(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            database = SurveyDatabase(Path(directory) / "survey.db")
            scanner = SurveyScanner(database, FakeSession())
            started = time.monotonic()
            scanner.start(1)
            while database.stats()["planets"] < 24 and time.monotonic() - started < 4:
                time.sleep(0.02)
            scanner.stop()
            elapsed = time.monotonic() - started
            stats = database.stats()
            database.close()
        self.assertGreaterEqual(stats["planets"], 24)
        self.assertLessEqual(stats["planets"] / elapsed, 51.0)
        self.assertGreaterEqual(stats["planets"] / elapsed, 5.0)

    def test_scan_continues_when_a_system_has_no_matching_planets_without_upload_lookups(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            database = SurveyDatabase(Path(directory) / "survey.db")
            scanner = SurveyScanner(database, FakeSession(), transform=lambda _item: None)
            scanner.start(1)
            deadline = time.monotonic() + 2.0
            while scanner.state.snapshot()["systems"] < 2 and time.monotonic() < deadline:
                time.sleep(0.02)
            scanner.stop()
            state = scanner.state.snapshot()
            stats = database.stats()
            database.close()
        self.assertGreaterEqual(state["systems"], 2)
        self.assertGreaterEqual(state["planets"], 8)
        self.assertEqual(state["error"], "")
        self.assertEqual(stats["planets"], 0)
        self.assertEqual(scanner.session.discovery_requests, [])

    def test_scan_passes_ordered_plan_to_current_game_session(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            database = SurveyDatabase(Path(directory) / "survey.db")
            session = FakeSession()
            plan = {
                "schema": "stellarry-gnat-runtime-stage-plan-v1",
                "sha256": "A" * 64,
                "required_fields": ["category"],
                "pre_score_gates": [{
                    "rule": {"field": "category", "op": "eq", "value": "浮花"},
                    "fields": ["category"],
                }],
                "post_score_gates": [],
            }
            scanner = SurveyScanner(
                database, session, execution_plan=lambda: plan,
            )
            scanner.start(1)
            deadline = time.monotonic() + 2.0
            while session.last_execution_plan is None and time.monotonic() < deadline:
                time.sleep(0.02)
            scanner.stop()
            database.close()
        self.assertEqual(session.last_execution_plan, plan)

    def test_runtime_policy_shrinks_under_pressure(self) -> None:
        normal = ResourceSnapshot(time.time(), 20.0, 20, 64 << 30, 32 << 30, True, True, 4 << 30)
        pressure = ResourceSnapshot(time.time(), 95.0, 20, 64 << 30, 1 << 30, True, True, 4 << 30)
        self.assertGreater(choose_policy(normal).queue_depth, choose_policy(pressure).queue_depth)
        self.assertGreater(choose_policy(normal).batch_size, choose_policy(pressure).batch_size)

    def test_multithreading_reserves_capacity_for_the_game(self) -> None:
        snapshot = ResourceSnapshot(time.time(), 20.0, 20, 64 << 30, 32 << 30, True, True, 4 << 30)
        enabled = choose_policy(snapshot, True)
        disabled = choose_policy(snapshot, False)
        self.assertGreater(enabled.candidate_workers, 1)
        self.assertEqual(disabled.candidate_workers, 1)
        self.assertGreaterEqual(enabled.reserved_for_game, 4)
        self.assertLessEqual(enabled.candidate_workers, candidate_worker_capacity(20, True))

    def test_loaded_runtime_module_prevents_duplicate_injection(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            runtime = root / "live" / "surveyor_runtime_4242_100.dll"
            runtime.parent.mkdir()
            runtime.write_bytes(b"runtime")
            modules = [(0x1000, 0x2000, runtime.name, runtime)]
            session = GameSession(root)
            with mock.patch(
                "Stellarry_GNAT.integrations.game_session._process_modules",
                return_value=modules,
            ):
                found = session._dispatcher_directory(
                    4242, root / "NMS.exe", "unused-digest"
                )
            self.assertEqual(found, runtime.parent)

    def test_upload_query_marker_follows_its_independent_calibration_gate(self) -> None:
        for enabled in (False, True):
            with tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                package = root / "native_runtime" / "v179292"
                package.mkdir(parents=True)
                (package / "surveyor_host.exe").write_bytes(b"host")
                (package / "surveyor_runtime.dll").write_bytes(b"runtime")
                live = root / "live"
                live.mkdir()
                loaded = live / "surveyor_runtime_4242_100.dll"
                loaded.write_bytes(b"runtime")
                session = GameSession(root)
                with mock.patch(
                    "Stellarry_GNAT.integrations.game_session._process_modules",
                    return_value=[(0x1000, 0x2000, loaded.name, loaded)],
                ):
                    session._prepare_package(
                        4242, package, restore_enabled=False,
                        generation_enabled=False, upload_enabled=enabled,
                        executable_path=root / "NMS.exe", digest="fixture",
                    )
                marker = live / "nms170671_discovery.enable"
                self.assertEqual(marker.is_file(), enabled)

    def test_disabled_runtime_binary_is_rejected_before_injection(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            package = root / "native_runtime" / "v179292"
            package.mkdir(parents=True)
            (package / "surveyor_host.exe").write_bytes(b"host")
            (package / "surveyor_runtime.dll").write_bytes(
                b"planet positions generator resolved\0runtime mutation disabled at compile time"
            )
            session = GameSession(root)
            with self.assertRaisesRegex(RuntimeError, "未启用游戏运行时调用"):
                session._prepare_package(4242, package, restore_enabled=False)

    def test_loaded_old_runtime_requires_game_restart(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            package = root / "native_runtime" / "v179292"
            package.mkdir(parents=True)
            (package / "surveyor_host.exe").write_bytes(b"host")
            (package / "surveyor_runtime.dll").write_bytes(
                b"planet positions generator resolved\0new"
            )
            loaded = root / "live" / "surveyor_runtime_4242_100.dll"
            loaded.parent.mkdir()
            loaded.write_bytes(b"old")
            modules = [(0x1000, 0x2000, loaded.name, loaded)]
            session = GameSession(root)
            with mock.patch("Stellarry_GNAT.integrations.game_session._process_modules",
                            return_value=modules):
                with self.assertRaisesRegex(RuntimeError, "重启游戏"):
                    session._prepare_package(
                        4242, package, restore_enabled=False,
                        executable_path=root / "NMS.exe", digest="known",
                    )

    def test_loader_access_denied_is_detected_for_uac_retry(self) -> None:
        denied = subprocess.CompletedProcess(
            ["surveyor_host.exe"], 1, "", "OpenProcess failed: 5\n",
        )
        other = subprocess.CompletedProcess(
            ["surveyor_host.exe"], 1, "", "CreateRemoteThread failed: 5\n",
        )
        self.assertTrue(_loader_access_denied(denied))
        self.assertFalse(_loader_access_denied(other))

    def test_rapid_repause_freezes_discovery_and_allows_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            database = SurveyDatabase(Path(directory) / "survey.db")
            session = FakeSession()
            poll = mock.Mock(wraps=session.poll_system_upload_statuses)
            session.poll_system_upload_statuses = poll
            scanner = SurveyScanner(database, session)
            try:
                scanner.start(1)
                scanner.pause()
                for _ in range(4):
                    scanner.resume()
                    scanner.pause()
                before = (poll.call_count, database.stats(), scanner.state.snapshot()["planets"])
                time.sleep(.35)
                self.assertEqual(before, (poll.call_count, database.stats(), scanner.state.snapshot()["planets"]))
                scanner.stop()
                scanner.require_released()
                scanner.start(1)
                deadline = time.monotonic() + 3
                while not scanner.state.snapshot()["planets"] and time.monotonic() < deadline:
                    time.sleep(.02)
                self.assertGreater(scanner.state.snapshot()["planets"], 0)
                scanner.stop()
                self.assertEqual(session.release_calls, 2)
            finally:
                scanner.stop()
                database.close()

    def test_pause_resume_and_stop_release_workers(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            database = SurveyDatabase(Path(directory) / "survey.db")
            scanner = SurveyScanner(database, FakeSession())
            scanner.start(1)
            scanner.pause()
            paused_stats = database.stats()
            time.sleep(0.15)
            self.assertTrue(scanner.state.snapshot()["paused"])
            self.assertEqual(database.stats(), paused_stats)
            scanner.resume()
            time.sleep(0.25)
            scanner.stop()
            self.assertFalse(scanner.state.snapshot()["running"])
            self.assertTrue(all(not thread.is_alive() for thread in scanner._candidate_threads))
            self.assertFalse(scanner._writer_thread and scanner._writer_thread.is_alive())
            self.assertEqual(scanner.session.release_calls, 1)
            self.assertEqual(scanner.session.discovery_cancel_calls, 1)
            database.close()

    def test_candidate_batch_mixes_device_seed_and_preserves_occupancy(self) -> None:
        with mock.patch("Stellarry_GNAT.framework.search.random_address._device_seed", return_value=b"A" * 16), \
             mock.patch("Stellarry_GNAT.framework.search.random_address.os.urandom", return_value=b"S" * 16), \
             mock.patch("Stellarry_GNAT.framework.search.random_address.time.time_ns", return_value=123456), \
             mock.patch("Stellarry_GNAT.framework.search.random_address.time.perf_counter_ns", return_value=789):
            first = TimeAddressGenerator().next_batch(7, 32)
        with mock.patch("Stellarry_GNAT.framework.search.random_address._device_seed", return_value=b"B" * 16), \
             mock.patch("Stellarry_GNAT.framework.search.random_address.os.urandom", return_value=b"S" * 16), \
             mock.patch("Stellarry_GNAT.framework.search.random_address.time.time_ns", return_value=123456), \
             mock.patch("Stellarry_GNAT.framework.search.random_address.time.perf_counter_ns", return_value=789):
            second = TimeAddressGenerator().next_batch(7, 32)
        self.assertEqual(len(set(first)), 32)
        self.assertNotEqual(first, second)
        for portal in first + second:
            suffix = portal[4:]
            system = int(portal[1:4], 16)
            self.assertTrue(system < system_count(suffix, 7) or 0x3E9 <= system < 0x429)

    def test_candidate_batch_also_mixes_hardware_identifiers(self) -> None:
        common = (
            mock.patch("Stellarry_GNAT.framework.search.random_address._device_seed", return_value=b"D" * 16),
            mock.patch("Stellarry_GNAT.framework.search.random_address.os.urandom", return_value=b"S" * 16),
            mock.patch("Stellarry_GNAT.framework.search.random_address.time.time_ns", return_value=123456),
            mock.patch("Stellarry_GNAT.framework.search.random_address.time.perf_counter_ns", return_value=789),
        )
        with common[0], common[1], common[2], common[3], \
             mock.patch("Stellarry_GNAT.framework.search.random_address._hardware_seed", return_value=b"A" * 16):
            first = TimeAddressGenerator().next_batch(7, 32)
        common = (
            mock.patch("Stellarry_GNAT.framework.search.random_address._device_seed", return_value=b"D" * 16),
            mock.patch("Stellarry_GNAT.framework.search.random_address.os.urandom", return_value=b"S" * 16),
            mock.patch("Stellarry_GNAT.framework.search.random_address.time.time_ns", return_value=123456),
            mock.patch("Stellarry_GNAT.framework.search.random_address.time.perf_counter_ns", return_value=789),
        )
        with common[0], common[1], common[2], common[3], \
             mock.patch("Stellarry_GNAT.framework.search.random_address._hardware_seed", return_value=b"B" * 16):
            second = TimeAddressGenerator().next_batch(7, 32)
        self.assertNotEqual(first, second)

    def test_candidate_generator_reads_current_time_for_every_batch(self) -> None:
        with mock.patch("Stellarry_GNAT.framework.search.random_address._device_seed", return_value=b"D" * 16), \
             mock.patch("Stellarry_GNAT.framework.search.random_address._hardware_seed", return_value=b"H" * 16), \
             mock.patch("Stellarry_GNAT.framework.search.random_address.os.urandom", return_value=b"S" * 16), \
             mock.patch("Stellarry_GNAT.framework.search.random_address.time.time_ns", side_effect=[100, 101]) as wall, \
             mock.patch("Stellarry_GNAT.framework.search.random_address.time.perf_counter_ns", side_effect=[200, 201]) as precise:
            generator = TimeAddressGenerator()
            first = generator.next_batch(7, 16)
            second = generator.next_batch(7, 16)
        self.assertEqual(wall.call_count, 2)
        self.assertEqual(precise.call_count, 2)
        self.assertNotEqual(first, second)

    def test_failed_release_blocks_preview_until_retry(self):
        session = FakeSession()
        session.pid = os.getpid()
        session.release_survey_dispatch = mock.Mock(side_effect=[False, True])
        scanner = SurveyScanner(mock.Mock(), session)
        scanner._thread = mock.Mock()
        scanner._thread.is_alive.return_value = False
        with self.assertRaisesRegex(RuntimeError, "空闲状态"):
            scanner.stop()
        with self.assertRaisesRegex(RuntimeError, "收尾"):
            scanner.require_released()
        scanner.stop()
        scanner.require_released()
        self.assertEqual(session.release_survey_dispatch.call_count, 2)

    def test_preview_fence_waits_for_release_confirmation(self):
        session = FakeSession()
        session.pid = os.getpid()
        entered, done = threading.Event(), threading.Event()
        def release(timeout):
            entered.set()
            return done.wait(timeout)
        session.release_survey_dispatch = release
        scanner = SurveyScanner(mock.Mock(), session)
        scanner._thread = mock.Mock()
        scanner._thread.is_alive.return_value = False
        worker = threading.Thread(target=scanner.stop)
        worker.start()
        try:
            self.assertTrue(entered.wait(2))
            self.assertTrue(scanner.finishing)
            self.assertFalse(scanner.lifecycle.acquire(blocking=False))
        finally:
            done.set()
            worker.join(3)
        self.assertFalse(scanner.finishing)
        self.assertFalse(worker.is_alive())

    def test_stop_does_not_release_game_while_worker_is_alive(self) -> None:
        class BusyWorker:
            def join(self, timeout=None):
                pass

            def is_alive(self):
                return True

        with tempfile.TemporaryDirectory() as directory:
            database = SurveyDatabase(Path(directory) / "survey.db")
            session = FakeSession()
            session.pid = os.getpid()
            scanner = SurveyScanner(database, session)
            scanner._thread = BusyWorker()
            with self.assertRaisesRegex(RuntimeError, "尚未退出"):
                scanner.stop()
            self.assertEqual(session.release_calls, 0)
            self.assertIsNotNone(scanner._thread)
            database.close()

    def test_pause_time_is_not_counted_as_processing_time(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            database = SurveyDatabase(Path(directory) / "survey.db")
            scanner = SurveyScanner(database, FakeSession())
            scanner.start(1)
            time.sleep(0.2)
            scanner.pause()
            time.sleep(0.8)
            scanner.resume()
            time.sleep(0.4)
            scanner.stop()
            state = scanner.state.snapshot()
            self.assertEqual(state["error"], "")
            self.assertGreaterEqual(state["rate"], 5.0)
            database.close()


if __name__ == "__main__":
    unittest.main()
