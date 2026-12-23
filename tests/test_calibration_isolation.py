"""One calibration request, independently recorded feature outcomes."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from Stellarry_GNAT.integrations.game_session import GameSession


class CalibrationIsolationTests(unittest.TestCase):
    def test_before_restore_rechecks_process_and_saved_layout(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            session = GameSession(root)
            exe = root / "NMS.exe"
            expected = dict(layout="constructor", save_kind=0x20004, pending=0x20000)
            session.compatibility.save_verified({"sha256": "fixture", "restore_offsets": expected}, {})
            with (
                patch.object(session, "require_feature"),
                patch.object(session, "prepare", return_value=123),
                patch.object(session, "_restore_bridge_ready", return_value=True),
                patch.object(session, "_locate_unchecked", return_value=(123, exe)) as locate,
                patch("Stellarry_GNAT.integrations.game_session._digest", return_value="fixture"),
                patch.object(session, "_restore_layout_evidence", return_value=dict(
                    source="live-executable-constructor", save_kind_offset=0x20004,
                    pending_offset=0x20000)) as evidence,
            ):
                session.ensure_restore_ready()
                evidence.return_value = dict(source="live-executable-constructor",
                                             save_kind_offset=0x30004, pending_offset=0x30000)
                with self.assertRaisesRegex(RuntimeError, "布局"):
                    session.ensure_restore_ready()
                locate.return_value = (124, exe)
                with self.assertRaisesRegex(RuntimeError, "进程"):
                    session.ensure_restore_ready()

    def test_restore_evidence_must_agree_even_if_both_layouts_are_valid(self):
        expected = dict(layout="constructor", save_kind=0x20004, pending=0x20000)
        observed = dict(source="live-executable-constructor", save_kind_offset=0x30004,
                        pending_offset=0x30000)
        self.assertFalse(GameSession._restore_evidence_matches(expected, observed))
        self.assertFalse(GameSession._restore_evidence_matches({}, observed))

    def test_preparation_timeout_reports_unverified_without_saving_approval(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            session = GameSession(root)
            (session.runtime / "fixture").mkdir()
            inspection = {
                "package": "fixture", "capabilities": {"planet_generation": True, "restore_reload": True},
                "features": {"restore_reload": {"available": True}},
            }
            with (
                patch.object(session, "_locate_unchecked", return_value=(1, root / "NMS.exe")),
                patch("Stellarry_GNAT.integrations.game_session._digest", return_value="fixture"),
                patch("Stellarry_GNAT.integrations.game_session.inspect_executable", return_value=inspection),
                patch.object(session, "_prepare_package", side_effect=TimeoutError("timeout")),
                patch.object(session, "_verify_generation_calibration") as probe,
            ):
                result = session.calibrate_current_version()
            probe.assert_not_called()
            self.assertEqual(result["status"], "preparation_failed")
            self.assertFalse(any(result["capabilities"].values()))
            self.assertEqual(result["features"]["restore_reload"]["state"], "unverified")
            self.assertIsNone(session.compatibility.entry_for("fixture"))

    def test_single_request_keeps_restore_and_upload_when_generation_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            session = GameSession(root)
            package = session.runtime / "adaptive_v7x_36c0"
            package.mkdir()
            (package / "surveyor_runtime.dll").write_bytes(b"fixture")
            (package / "nms170268_bridge.log").write_text(
                "Discovery UI record status resolved\n", encoding="utf-8"
            )
            session.active_runtime = package
            inspection = {
                "sha256": "fixture", "package": package.name,
                "profile": "v7x-36c0", "product_version": "fixture",
                "restore_offsets": dict(layout="constructor", save_kind=0x20004, pending=0x20000),
                "anchors": {}, "capabilities": {
                    "planet_generation": True, "restore_reload": True,
                },
                "features": {name: {"available": True} for name in
                             ("survey", "full_preview", "upload_status", "restore_reload")},
            }
            with (
                patch.object(session, "_locate_unchecked", return_value=(123, root / "NMS.exe")),
                patch("Stellarry_GNAT.integrations.game_session._digest", return_value="fixture"),
                patch("Stellarry_GNAT.integrations.game_session.inspect_executable", return_value=inspection),
                patch.object(
                    session, "_prepare_package",
                    side_effect=lambda *_args, **_kwargs: (
                        package / "nms170268_bridge.log"
                    ).write_text(
                        "Discovery UI record status resolved\n", encoding="utf-8"
                    ),
                ),
                patch.object(session, "_verify_generation_calibration", side_effect=RuntimeError("ABI mismatch")),
                patch.object(session, "_restore_layout_evidence", return_value=dict(
                    source="live-executable-constructor", save_kind_offset=0x20004,
                    pending_offset=0x20000)) as restore,
                patch.object(session, "_restore_bridge_ready", return_value=True),
                patch.object(session, "_request_upload_status",
                             return_value={"evidence": "NATIVE_DISCOVERY_UI_RECORD"}) as upload,
                patch.object(session, "_survey_system_locked") as preview,
            ):
                result = session.calibrate_current_version()
            self.assertFalse(result["features"]["survey"]["available"])
            self.assertFalse(result["features"]["full_preview"]["available"])
            self.assertTrue(result["features"]["restore_reload"]["available"])
            self.assertTrue(result["features"]["upload_status"]["available"])
            restore.assert_called_once()
            upload.assert_called_once()
            preview.assert_not_called()
            saved = session.compatibility.entry_for("fixture")
            self.assertTrue(saved["features"]["restore_reload"]["available"])
            self.assertIsNone(session._calibration_thread)

    def test_survey_failure_does_not_disable_unrelated_features(self):
        with tempfile.TemporaryDirectory() as directory:
            session = GameSession(Path(directory))
            session.compatibility.save_verified({
                "sha256": "fixture",
                "features": {name: {"available": True} for name in
                             ("survey", "full_preview", "upload_status", "restore_reload")},
            }, {})
            with (
                patch.object(session, "_locate_unchecked", return_value=(123, Path(directory) / "NMS.exe")),
                patch("Stellarry_GNAT.integrations.game_session._digest", return_value="fixture"),
            ):
                session.disable_failed_feature("survey", RuntimeError("test failure"))
            features = session.compatibility.entry_for("fixture")["features"]
            self.assertFalse(features["survey"]["available"])
            self.assertFalse(features["full_preview"]["available"])
            self.assertTrue(features["restore_reload"]["available"])
            self.assertTrue(features["upload_status"]["available"])


if __name__ == "__main__":
    unittest.main()
