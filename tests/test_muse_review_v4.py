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
