"""Integration test: every native jump writes a per-request diagnostic record."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from Stellarry_GNAT.integrations import native_coordinate_jump
from Stellarry_GNAT.integrations.restore_point_service import (
    RestorePointMutation, RestorePointSnapshot, RestoreSelection,
)


def _snapshot() -> RestorePointSnapshot:
    return RestorePointSnapshot(
        portal="1092FC199985", galaxy_index=0,
        player_position=(146613.4, 65255.2, -86804.4),
        data_sha256="A" * 64, meta_sha256="B" * 64,
        storage_slot=3, data_modified_ns=1, meta_modified_ns=1,
    )


class NativeJumpDiagnosticIntegrationTests(unittest.TestCase):
    def test_successful_submission_writes_request_record(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "user_data").mkdir()
            session = SimpleNamespace(
                pid=1234,
                active_runtime=root / "runtime",
                compatibility=SimpleNamespace(path=root / "user_data" / "runtime_compatibility.json"),
                ensure_restore_ready=lambda: None,
                survey_system=lambda *args, **kwargs: {
                    "positions": [{"slot": 0, "planet_size": 1, "x": 1000.0, "y": 2000.0, "z": 3000.0}]
                },
                request_restore_reload=lambda *args, **kwargs: {
                    "native_confirmation": {"submitted": True, "load_kind": "restore_point", "save_kind": 1}
                },
            )
            mutation = RestorePointMutation(
                before=_snapshot(), after=_snapshot(), backup_directory=root / "backup")
            selection = RestoreSelection(root / "saves", 1)
            with mock.patch.object(native_coordinate_jump, "rewrite_restore_point", return_value=mutation), \
                    mock.patch.object(native_coordinate_jump, "wait_for_restore_point_commit", return_value=_snapshot()), \
                    mock.patch.object(native_coordinate_jump, "_start_reload_monitor", return_value=None):
                result = native_coordinate_jump.jump_to_planet_native(
                    session, "1092FC199985", 0, selection)
            diagnostic_path = Path(result["diagnostic_path"])
            self.assertTrue(diagnostic_path.is_file())
            payload = json.loads(diagnostic_path.read_text(encoding="utf-8"))
            self.assertEqual(payload["save_slot"], 1)
            self.assertEqual(payload["portal"], "1092FC199985")
            self.assertEqual(payload["final_status"], "pending")
            self.assertTrue({"request_created", "target_resolved", "restore_point_written",
                             "restore_point_committed", "reload_submitted"} <= set(payload["stages"]))
            self.assertFalse(payload["auto_retry"])
            self.assertEqual(result["diagnostic_id"], payload["request_id"])

    def test_failure_before_submit_marks_failed_record(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "user_data").mkdir()
            session = SimpleNamespace(
                pid=1234,
                compatibility=SimpleNamespace(path=root / "user_data" / "runtime_compatibility.json"),
                ensure_restore_ready=lambda: None,
                survey_system=lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("survey failed")),
            )
            selection = RestoreSelection(root / "saves", 1)
            with self.assertRaises(RuntimeError):
                native_coordinate_jump.jump_to_planet_native(
                    session, "1092FC199985", 0, selection)
            records = list((root / "user_data" / "reload_diagnostics").glob("*.json"))
            self.assertEqual(len(records), 1)
            payload = json.loads(records[0].read_text(encoding="utf-8"))
            self.assertEqual(payload["final_status"], "failed")
            self.assertIn("survey failed", payload["final_detail"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
