"""Independent regressions for the V1.14.3 Muse review."""
from pathlib import Path
from threading import Event, Thread
from types import SimpleNamespace
from unittest.mock import Mock, patch
import tempfile
import unittest

from tests.qt_test_utils import ensure_qapplication
from tests.test_camera_scientific import _FakeMonoCamera, _open
from gui.camera_capture_bridge import CameraCaptureBridge, _PendingCapture, _PendingAutoExposure
from gui.recipe_store import RecipeStore
from gui.relay_settings import RelaySettingsStore
from gui.polarity_settings import PolaritySettingsStore
from gui.sdk import nncam


class MuseReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ensure_qapplication()

    def test_recovery_save_preserves_original_bytes_for_all_stores(self):
        for store_type in (RecipeStore, RelaySettingsStore, PolaritySettingsStore):
            with self.subTest(store=store_type), tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "settings.json"
                original = b'{"damaged":\xff\x00'
                path.write_bytes(original)
                store = store_type(path, recover=True)
                store.save()
                backups = list(path.parent.glob("settings.json.damaged-*"))
                self.assertEqual([original], [p.read_bytes() for p in backups])
                self.assertFalse(store.load_error)
                store.save()
                self.assertEqual(1, len(list(path.parent.glob("*.damaged-*"))))

    def test_backup_failure_never_replaces_damaged_settings(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "settings.json"
            path.write_bytes(b"broken")
            store = RecipeStore(path, recover=True)
            with patch("gui.settings_recovery.os.fsync", side_effect=OSError("full")):
                with self.assertRaises(OSError):
                    store.save()
            self.assertEqual(b"broken", path.read_bytes())
            self.assertTrue(store.load_error)

    def test_native_hardware_error_wakes_capture_and_overrides_ae_before_gui_drain(self):
        controller, _ = _open(_FakeMonoCamera())
        self.addCleanup(controller.close_camera)
        bridge = CameraCaptureBridge(controller)
        capture = _PendingCapture(1, Event())
        ae = _PendingAutoExposure({}, Event(), {}, result={"closest": True})
        ae.event.set()  # Even a fallback already resolved is invalidated.
        bridge._pending, bridge._pending_ae = capture, ae
        thread = Thread(target=controller._camera_callback,
                        args=(nncam.NNCAM_EVENT_NOPACKETTIMEOUT, (controller, controller._stream_generation)))
        thread.start()
        thread.join(2)
        self.assertTrue(capture.event.is_set())
        self.assertIn("0x", capture.error)
        self.assertIsNone(ae.result)
        self.assertTrue(ae.state["hardware_error"])

    def test_close_latches_emergency_before_worker_wait(self):
        from tests.test_close_safety import close_fixture, FakeCloseEvent
        from gui.main_window_close import closeEvent
        window, events = close_fixture([True])
        window._cancel_auto_capture = lambda: events.append("CANCEL_CAPTURE")
        window.smu_manager.control = SimpleNamespace(request_emergency_off=lambda: events.append("OFF_REQUEST"))
        window.relay_service.safe_white_light_off = lambda _: True
        window.relay_service.safe_smu_output_channels_off = lambda _: True
        window._measurement_thread = SimpleNamespace(
            isRunning=lambda: "WAIT" not in events, wait=lambda _: events.append("WAIT"))
        closeEvent(window, FakeCloseEvent())
        self.assertLess(events.index("OFF_REQUEST"), events.index("WAIT"))
        self.assertLess(events.index("CANCEL_CAPTURE"), events.index("WAIT"))

    def test_pending_emergency_is_presented_as_pending(self):
        from gui.emergency_manager import EmergencyReport
        from gui.main_window_measurement import emergency_stop_measurement
        owner = SimpleNamespace(_measurement_worker=None, status_message=Mock(),
            emergency_manager=SimpleNamespace(trigger=lambda _: EmergencyReport("", "", 1, "PENDING", "PENDING", {}, (), True)))
        emergency_stop_measurement(owner)
        from core.i18n import tr
        owner.status_message.setText.assert_called_once_with(tr("measurement.emergency_pending"))

    def test_emergency_submission_failure_is_not_success_and_can_retry(self):
        from gui.smu_control import SMUControlManager
        from tests.test_smu_control import FakeSMU
        control = SMUControlManager()
        control.bind_driver(FakeSMU(), output_confirmed_off=True)
        self.addCleanup(control.shutdown)
        with patch.object(control, "_submit", side_effect=RuntimeError("executor closed")):
            with self.assertRaises(RuntimeError):
                control.request_emergency_off()
        self.assertFalse(control.wait_for_emergency_shutdown(0))
        self.assertTrue(control.emergency_latched)
        self.assertTrue(control.request_emergency_off())
        self.assertTrue(control.wait_for_emergency_shutdown(2))

    def test_concurrent_emergency_has_one_submission_and_no_stale_done(self):
        from gui.smu_control import SMUControlManager
        from tests.test_smu_control import FakeSMU
        control = SMUControlManager()
        control.bind_driver(FakeSMU(), output_confirmed_off=True)
        self.addCleanup(control.shutdown)
        entered, release = Event(), Event()
        def submit(*args, **kwargs):
            entered.set()
            release.wait(2)
            return False
        with patch.object(control, "_submit", side_effect=submit) as mocked:
            thread = Thread(target=control.request_emergency_off)
            thread.start()
            self.assertTrue(entered.wait(1))
            try:
                self.assertTrue(control.request_emergency_off())
                self.assertFalse(control._emergency_shutdown_done.is_set())
                self.assertFalse(control.wait_for_emergency_shutdown(0))
                self.assertEqual(1, mocked.call_count)
            finally:
                release.set()
                thread.join(2)

    def test_retained_recipe_values_are_rejected_before_import_save(self):
        from gui.recipe_store import Recipe
        cases = [("auto_gain_percent", -1), ("auto_timeout_s", -1),
                 ("stabilization_ms", 3600001), ("voltage_v", [float("nan")]),
                 ("auto_exposure_stops", [0, 0])]
        with tempfile.TemporaryDirectory() as folder:
            store = RecipeStore(Path(folder) / "recipes.json")
            for name, value in cases:
                recipe = Recipe()
                setattr(recipe.el_matrix, name, value)
                with self.subTest(field=name), self.assertRaises(ValueError):
                    store.import_payload({"schema_version": 16, "recipe": recipe.to_dict()})
            self.assertFalse(store.path.exists())

    def test_relay_rejects_coercion_duplicate_channel_and_invalid_device(self):
        from gui.relay_settings import RelaySettings
        from copy import deepcopy
        original = RelaySettings.defaults().to_dict()
        cases = []
        for value in (True, "5", 5.5):
            data = deepcopy(original)
            data["smu_output_channels"]["Ch1"] = value
            cases.append(data)
        data = deepcopy(original)
        data["channels"].append(data["channels"][0])
        cases.append(data)
        data = deepcopy(original)
        data["device"]["vid"] = 70000
        cases.append(data)
        for data in cases:
            with self.subTest(data=data), self.assertRaises(ValueError):
                RelaySettings.from_dict(data)

    def test_geometry_missing_area_is_visible_in_import_review(self):
        from gui.recipe_store import Recipe
        data = Recipe().to_dict()
        del data["geometry"]["active_area_cm2"]
        recipe = Recipe.from_dict(data)
        self.assertTrue(any("0.100" in note for note in recipe.import_review_items))

    def test_roi_failure_restores_active_ae_with_uncached_previous_roi(self):
        from gui.camera_controller import SDKAutoExposureMode
        controller, _ = _open(_FakeMonoCamera())
        self.addCleanup(controller.close_camera)
        controller._sdk_auto_exposure_mode = SDKAutoExposureMode.CONTINUOUS
        controller._auto_exposure_roi_verified = False
        previous = (0, 0, controller._width, controller._height)
        with patch.object(controller._camera, "get_AEAuxRect", return_value=previous), \
             patch.object(controller._camera, "put_AEAuxRect", side_effect=[RuntimeError("write failed"), None]), \
             patch.object(controller, "_disable_sdk_auto_exposure"), \
             patch.object(controller, "_enable_sdk_auto_exposure") as enable:
            self.assertFalse(controller.set_auto_exposure_roi(0, 0, 1, 1))
        enable.assert_called_once_with(SDKAutoExposureMode.CONTINUOUS)
        self.assertTrue(controller._auto_exposure_roi_verified)

    def test_corrupt_pending_blocks_every_launch_without_removing_marker(self):
        from core import update_launcher as launcher
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            pending = root / ".luminescence-update-pending.json"
            pending.write_text("{broken")
            with patch.object(launcher, "__file__", str(root / "core/update_launcher.py")), \
                 patch.object(launcher, "update_directory", return_value=root / "updates"), \
                 patch.object(launcher.subprocess, "call") as launch:
                self.assertEqual(2, launcher.main())
                self.assertEqual(2, launcher.main())
                launch.assert_not_called()
            self.assertTrue(pending.exists())

    def test_quarantine_locked_record_is_retained_without_crash(self):
        from core.update_launcher import quarantine
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "runtime.json"
            path.write_text("broken")
            with patch.object(Path, "replace", side_effect=PermissionError("locked")):
                quarantine(path, ValueError("invalid"))
            self.assertEqual("broken", path.read_text())

    def test_pl_dark_restore_interval_warns_even_if_initial_interval_fits(self):
        from gui.recipe_store import Recipe
        from gui.el_matrix_preflight import collect_preflight_warnings
        from core.i18n import tr
        recipe = Recipe()
        recipe.el_matrix.enabled = False
        recipe.dark_iv.enabled = False
        recipe.pl.enabled = True
        recipe.pl.sc.enabled = False
        recipe.pl.light_stabilization_s = 130
        recipe.pl.circuit_stabilization_s = 5
        recipe.pl.oc.auto_timeout_s = 20
        warnings = collect_preflight_warnings(recipe, max_recipe_time_s=99999, max_output_time_s=140)
        self.assertTrue(any(tr("preflight.output_watchdog_warning", estimate="150.7", limit="140") == w for w in warnings), warnings)

    def test_recovery_failed_result_keeps_gui_locked_and_reports_failure(self):
        import json
        import os
        from PySide6.QtWidgets import QMainWindow
        from gui.software_update import notify_update_startup
        with tempfile.TemporaryDirectory() as folder:
            result = Path(folder) / "result.json"
            result.write_text(json.dumps({"status": "recovery_failed", "detail": "process still alive"}))
            window = QMainWindow()
            self.addCleanup(window.close)
            with patch.dict(os.environ, {"LUMINESCENCE_UPDATE_RESULT": str(result),
                                         "LUMINESCENCE_UPDATE_JOB": "", "LUMINESCENCE_UPDATE_TOKEN": ""}), \
                 patch("gui.software_update.QMessageBox.critical") as critical, \
                 patch("gui.software_update.QMessageBox.information") as information:
                notify_update_startup(window)
                window._update_result_timer.timeout.emit()
                self.assertFalse(window.isEnabled())
                critical.assert_called_once()
                information.assert_not_called()

    def test_dark_exposure_tolerance_is_one_microsecond_and_gain_remains_exact(self):
        import json
        from tests import test_pixel_csv_postprocessor as pixels
        for difference, gain, accepted in ((.001, 100, True), (.002, 100, False), (.001, 101, False)):
            with self.subTest(difference=difference, gain=gain), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                pixels._snapshot(root, raw=False, corrected=True, normalized=False)
                pixels._capture(root, "dark", "DARK", 2)
                path = pixels._capture(root, "el", "EL", 10)
                payload = json.loads(path.read_text())
                payload.update(ActualExposureMs=10 + difference, GainReadback=gain)
                path.write_text(json.dumps(payload))
                processor = pixels.PixelCSVPostprocessor(root, pixels.SAFE)
                if accepted:
                    self.assertEqual("completed", processor.run()["status"])
                else:
                    with self.assertRaises(pixels.PixelCSVPostprocessError):
                        processor.run()

    def test_helper_hash_verification_rejects_modified_code(self):
        import json
        from core.update_launcher import validated_job
        from core.software_update import file_hash
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            updates = root / "updates"
            work = updates / ("a" * 32)
            helper = work / "helper/core"
            helper.mkdir(parents=True)
            names = ("__init__.py", "software_update.py", "release_info.py", "update_runner.py")
            for name in names:
                (helper / name).write_text("# verified\n")
            job = work / "job.json"
            job.write_text(json.dumps({"root": str(root), "token": "abc", "helper_files": {
                name: file_hash(helper / name) for name in names}}))
            record = {"job": str(job), "token": "abc"}
            self.assertEqual(job.resolve(), validated_job(record, root, updates))
            (helper / "update_runner.py").write_text("# modified\n")
            with self.assertRaisesRegex(ValueError, "integrity mismatch"):
                validated_job(record, root, updates)

    def test_polarity_wiring_failures_are_audited(self):
        import json
        from gui.smu_control import SMUControlManager, SMUOwnership
        from gui.polarity_measurement import WiringSelection
        from tests.test_polarity_wiring import low_result
        from tests.test_smu_control import FakeSMU
        for selection, light_failure in ((WiringSelection("unknown"), False),
                                         (WiringSelection("red_n", "unknown"), False),
                                         (WiringSelection("red_n"), True)):
            control = SMUControlManager()
            control.bind_driver(FakeSMU(), output_confirmed_off=True)
            self.addCleanup(control.shutdown)
            control.acquire_recipe()
            control.wiring_selector = Mock(return_value=selection)
            light = Mock(side_effect=RuntimeError("light OFF failed")) if light_failure else Mock()
            with self.assertLogs("gui.smu_control", level="INFO") as log:
                with self.assertRaises(Exception):
                    control._resolve_low_signal_polarity(low_result(), "CH1", lambda: None,
                                                        SMUOwnership.RECIPE, light)
            records = [json.loads(line.split("POLARITY_DECISION ")[1]) for line in log.output
                       if "POLARITY_DECISION " in line]
            self.assertEqual("FAILED", records[-1]["decision_status"])
            self.assertTrue(records[-1]["failure_detail"])

    def test_unknown_combo_value_does_not_accumulate_on_reload(self):
        from PySide6.QtWidgets import QComboBox
        from gui.recipe_dialog_logic import RecipeDialogLogicMixin
        combo = QComboBox()
        combo.addItem("Known", "known")
        for _ in range(10):
            RecipeDialogLogicMixin._set_combo_data(None, combo, "unknown")
        self.assertEqual(2, combo.count())

    def test_error_evidence_is_deduplicated_despite_display_prefix(self):
        from core.error_context import ErrorContext
        from core.error_presentation import event_summary
        event = SimpleNamespace(message_key="test", message="實際觀察：USB timeout",
                                context=ErrorContext.build({"actual": "USB timeout"}, exception=RuntimeError("USB timeout")))
        self.assertEqual(1, event_summary(event).count("USB timeout"))

    def test_empty_csv_gets_header_and_reordered_keys_remain_aligned(self):
        import csv
        from gui.output_atomic import append_point_csv
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "points.csv"
            path.touch()
            append_point_csv(path, {"V": 1, "I": 2})
            append_point_csv(path, {"I": 3, "V": 4})
            before = path.read_bytes()
            with self.assertRaises(ValueError):
                append_point_csv(path, {"V": 5, "A": 6})
            self.assertEqual(before, path.read_bytes())
            with path.open(encoding="utf-8-sig", newline="") as stream:
                self.assertEqual([{"V": "1", "I": "2"}, {"V": "4", "I": "3"}], list(csv.DictReader(stream)))

    def test_unrelated_corrupt_json_does_not_abort_manifest_captures(self):
        import json
        from tests import test_pixel_csv_postprocessor as pixels
        from gui.measurement_output import append_manifest
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            pixels._snapshot(root, raw=True, corrected=False, normalized=False)
            capture = pixels._capture(root, "el", "EL", 10)
            append_manifest(root / "measurement_manifest.csv", json.loads(capture.read_text()))
            (root / "unrelated.json").write_text("{broken")
            self.assertEqual("completed", pixels.PixelCSVPostprocessor(root, pixels.SAFE).run()["status"])

    def test_corrupt_report_archive_reports_failure_without_replacing_previous(self):
        from gui.error_report import ErrorReportDialog
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "bad.zip"
            path.write_bytes(b"broken")
            previous = Path(folder) / "previous.zip"
            owner = SimpleNamespace(task=object(), _closed=False, attachment=previous, failed=Mock())
            ErrorReportDialog.bundle_ready(owner, path)
            owner.failed.assert_called_once()
            self.assertEqual(previous, owner.attachment)

    def test_log_export_discloses_omitted_and_truncated_files(self):
        import json
        import zipfile
        from gui.log_export import create_log_zip
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "first.log").write_text("one\n" * 200)
            (root / "second.log").write_text("two\n" * 200)
            with patch("core.error_report_bundle.MAX_LOG_FILES", 1), patch("core.error_report_bundle.MAX_LOG_FILE", 30):
                create_log_zip(root, root / "out.zip")
            with zipfile.ZipFile(root / "out.zip") as archive:
                inventory = json.loads(archive.read("export_inventory.json"))
            self.assertTrue(any(item.get("truncated") for item in inventory))
            self.assertTrue(any(item.get("status") == "omitted_size_limit" for item in inventory))

    def test_export_redacts_paths_identifiers_and_retains_local_diagnostics(self):
        from core.export_redaction import sanitize_export_text
        from core.error_context import sanitize_text
        value = 'sample_id="sample-123" serial_number=SN987 File "C:\\Users\\Alice\\My Samples\\x.py" /home/alice/x.py USB0::vendor::SN987::INSTR'
        result = sanitize_export_text(value)
        for secret in ("sample-123", "SN987", "Alice", "/home/alice"):
            self.assertNotIn(secret, result)
        self.assertIn("Alice", sanitize_text(value))

    def test_repeated_dark_source_call_does_not_duplicate_identical_provenance(self):
        import csv
        from tests.test_recipe_auto_exposure import auto_recipe, AutoHardware
        from gui.el_matrix_runner import ELMatrixRunner
        with tempfile.TemporaryDirectory() as folder:
            runner = ELMatrixRunner(auto_recipe(), AutoHardware(), folder,
                                    report_progress=lambda _: None, is_cancel_requested=lambda: False)
            runner._dark_completed[(100, 1)] = 1
            for _ in range(3):
                runner._ensure_dark_profiles([(100, 1)], 1, source_mode="EL", channel=None)
            runner._ensure_dark_profiles([(100, 1)], 1, source_mode="PL_OC", channel=None)
            with (runner.run_directory / "dark_profile_sources.csv").open(encoding="utf-8-sig", newline="") as stream:
                self.assertEqual(["EL", "PL_OC"], [row["SourceMeasurementType"] for row in csv.DictReader(stream)])

    def test_disabled_channel_sample_id_is_rejected(self):
        from tests.test_recipe_auto_exposure import auto_recipe, AutoHardware
        from gui.el_matrix_runner import ELMatrixRunner
        with tempfile.TemporaryDirectory() as folder, self.assertRaisesRegex(ValueError, "disabled or unknown"):
            ELMatrixRunner(auto_recipe(), AutoHardware(), folder, sample_ids={"CH1": "one", "CH4": "extra"},
                           report_progress=lambda _: None, is_cancel_requested=lambda: False)

    def test_interrupted_capture_publication_retains_recovery_notice(self):
        import json
        import numpy as np
        from gui.measurement_output import save_matrix_capture
        from tests.test_el_matrix import _small_recipe
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            original = Path.replace
            options = _small_recipe(1).output
            options.format_jpg_with_footer = False
            def fail_metadata(path, target):
                if Path(target) == root / "capture.json":
                    raise OSError("metadata publish interrupted")
                return original(path, target)
            with patch.object(Path, "replace", fail_metadata), self.assertRaisesRegex(OSError, "interrupted"):
                save_matrix_capture(np.zeros((3, 4), dtype=np.uint16), None, root / "capture",
                                    {"MeasurementType": "EL", "SensorBitDepth": 12, "RawValueAlignment": "right"},
                                    options)
            self.assertTrue((root / "capture.tiff").exists())
            self.assertFalse((root / "capture.json").exists())
            notices = list(root.glob(".capture-*.pending.json"))
            self.assertEqual(1, len(notices))
            self.assertIn("capture.tiff", json.loads(notices[0].read_text())["products"])
