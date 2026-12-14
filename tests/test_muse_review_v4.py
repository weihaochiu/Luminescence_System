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
        window.smu_manager.control = SimpleNamespace(request_emergency_off=lambda: events.append("OFF_REQUEST"))
        window.relay_service.safe_white_light_off = lambda _: True
        window.relay_service.safe_smu_output_channels_off = lambda _: True
        window._measurement_thread = SimpleNamespace(
            isRunning=lambda: "WAIT" not in events, wait=lambda _: events.append("WAIT"))
        closeEvent(window, FakeCloseEvent())
        self.assertLess(events.index("OFF_REQUEST"), events.index("WAIT"))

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
