"""Tests for reload diagnostics and the three-stage arrival classification."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from Stellarry_GNAT.integrations.reload_diagnostics import (
    ReloadDiagnostic, classify_reload, monitor_reload,
)


class ReloadClassificationTests(unittest.TestCase):
    def test_success_old_then_target(self):
        status, _ = classify_reload(
            reload_submitted=True, appview_observed=True,
            observations=[
                {"portal": "2108FE3B35A2", "position": [462859.3, -46669.7, 574121.8]},
                {"portal": "1092FC199985", "position": [146613.5, 65255.2, -86804.4]},
            ],
            requested_portal="1092FC199985",
            requested_position=(146613.4, 65255.2, -86804.4),
            timed_out=False,
        )
        self.assertEqual(status, "arrived")

    def test_delayed_write_still_arrives(self):
        status, _ = classify_reload(
            reload_submitted=True, appview_observed=False,
            observations=[
                {"portal": "3108FE3B35A2", "position": [462859.3, -46669.7, 574121.8]},
                {"portal": "1092FC199985", "position": [146287.9, 65201.1, -86346.9]},
            ],
            requested_portal="1092FC199985",
            requested_position=(146613.4, 65255.2, -86804.4),
            timed_out=False,
        )
        self.assertEqual(status, "arrived")

    def test_stuck_is_unconfirmed_not_arrived(self):
        status, detail = classify_reload(
            reload_submitted=True, appview_observed=False,
            observations=[{"portal": "2108FE3B35A2", "position": [462859.3, -46669.7, 574121.8]}],
            requested_portal="1092FC199985",
            requested_position=(146613.4, 65255.2, -86804.4),
            timed_out=True,
        )
        self.assertEqual(status, "unconfirmed")
        self.assertIn("未确认到达", detail)

    def test_submit_failure_is_failed(self):
        status, _ = classify_reload(
            reload_submitted=False, appview_observed=False, observations=[],
            requested_portal="1092FC199985", requested_position=None, timed_out=True)
        self.assertEqual(status, "failed")

    def test_target_position_outside_tolerance(self):
        status, _ = classify_reload(
            reload_submitted=True, appview_observed=True,
            observations=[{"portal": "1092FC199985", "position": [0.0, 0.0, 0.0]}],
            requested_portal="1092FC199985",
            requested_position=(146613.4, 65255.2, -86804.4),
            timed_out=False,
        )
        self.assertEqual(status, "pending")


class ReloadDiagnosticRecordTests(unittest.TestCase):
    def test_record_has_id_slot_target_stages_and_final_status(self):
        with tempfile.TemporaryDirectory() as directory:
            diagnostic = ReloadDiagnostic.create(
                game_pid=64136, save_slot=1, portal="1092FC199985", galaxy_index=0,
                requested_position=(146613.4, 65255.2, -86804.4), directory=Path(directory),
            )
            diagnostic.mark("reload_submitted")
            diagnostic.add_observation({"portal": "1092FC199985", "position": [146613.5, 65255.2, -86804.4]})
            diagnostic.finish("arrived", "主存档已写入请求目标")
            payload = json.loads(diagnostic.path().read_text(encoding="utf-8"))
            self.assertTrue(payload["request_id"])
            self.assertEqual(payload["save_slot"], 1)
            self.assertEqual(payload["portal"], "1092FC199985")
            self.assertEqual(payload["final_status"], "arrived")
            self.assertIn("reload_submitted", payload["stages"])
            self.assertFalse(payload["auto_retry"])


if __name__ == "__main__":
    unittest.main(verbosity=2)


class ReloadMonitorTests(unittest.TestCase):
    def test_monitor_timeout_records_unconfirmed_without_retry(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            runtime = root / "runtime"
            saves = root / "saves"
            runtime.mkdir(); saves.mkdir()
            (runtime / "nms170268_bridge.log").write_text(
                "2026-12-10 03:42:33.163 application state change; state=APPLOCALLOAD\n",
                encoding="utf-8")
            diagnostic = ReloadDiagnostic.create(
                game_pid=61096, save_slot=1, portal="2108FE3B35A2", galaxy_index=0,
                requested_position=(462919.1, -46659.3, 574037.2), directory=root / "user_data")
            diagnostic.mark("reload_submitted")
            monitor_reload(diagnostic, runtime_directory=runtime, save_directory=saves,
                           timeout=0.3, poll_interval=0.05, bridge_offset=0)
            payload = json.loads(diagnostic.path().read_text(encoding="utf-8"))
            self.assertEqual(payload["final_status"], "unconfirmed")
            self.assertIn("未确认到达", payload["final_detail"])
            self.assertFalse(payload["auto_retry"])
            self.assertIn("APPLOCALLOAD", payload["bridge_events"][-1]["line"])
