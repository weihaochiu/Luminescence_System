from __future__ import annotations

import json
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path
from queue import Queue
import tempfile
from threading import Event, get_ident
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QMainWindow, QVBoxLayout, QWidget

from core.i18n import Language, configure_i18n, set_language
from core.release_info import version_tuple
from core.software_update import UpdateOffer
from gui import __version__
from gui.auto_update import AutoUpdateController, _check_in_background, check_due, update_settings
from gui.general_settings_dialog import GeneralSettingsDialog
from tests.qt_test_utils import ensure_qapplication


def offer(version="99.0.0"):
    return UpdateOffer("a" * 40, [{"version": version, "date": "2026-12-15",
                                 "changes": {"zh-TW": ["新版內容"], "en-US": ["New changes"]}}])


class AutoUpdateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ensure_qapplication()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.window = QMainWindow()
        self.window.application_directory = Path(self.temp.name)
        center = QWidget()
        QVBoxLayout(center)
        self.window.setCentralWidget(center)
        self.window._close_in_progress = False
        self.window._pending_software_update = None
        self.window.emergency_manager = SimpleNamespace(is_active=False)
        self.window.light_service = SimpleNamespace(busy="")
        self.window.smu_manager = SimpleNamespace(control=SimpleNamespace(is_busy=False, ownership="IDLE"))
        self.window.controller = SimpleNamespace(_ae_calibration_run=None)
        self.window.check_software_updates = Mock()
        self.controller = AutoUpdateController(self.window)
        self.window.auto_update = self.controller
        self.addCleanup(self.window.deleteLater)
        self.addCleanup(self.window.close)
        self.addCleanup(self.controller.timer.stop)
        self.addCleanup(configure_i18n, None)
        configure_i18n(None)
        self.window.show()

    def deliver(self, value):
        self.controller.results = Queue()
        self.controller.results.put(value)
        self.controller.poll()

    def test_newer_numeric_versions(self):
        self.assertLess(version_tuple("1.14.6"), version_tuple("1.14.10"))
        self.assertLess(version_tuple("1.14.10"), version_tuple("1.15.0"))
        self.deliver(offer())
        self.assertFalse(self.controller.notification.isHidden())
        self.assertIn(__version__, self.controller.label.text())
        self.assertIn("99.0.0", self.controller.label.text())

    def test_latest_and_older_have_no_notification(self):
        for version in (__version__, "1.0.0"):
            self.deliver(offer(version))
            self.assertTrue(self.controller.notification.isHidden())

    def test_failures_log_only_and_do_not_open_update(self):
        for error in (TimeoutError("timeout"), OSError("offline")):
            with patch("gui.auto_update.check_latest", side_effect=error), self.assertLogs("gui.auto_update"):
                results = Queue()
                _check_in_background(results)
            self.assertIsNone(results.get_nowait())
        self.deliver(None)
        self.assertTrue(self.controller.notification.isHidden())
        self.window.check_software_updates.assert_not_called()

    def test_measurement_and_postprocessing_defer_until_idle(self):
        self.window._measurement_thread = object()
        self.deliver(offer())
        self.assertTrue(self.controller.notification.isHidden())
        self.window._measurement_thread = None
        self.window._measurement_worker = object()
        self.controller.poll()
        self.assertTrue(self.controller.notification.isHidden())
        self.window._measurement_worker = None
        self.controller.poll()
        self.assertFalse(self.controller.notification.isHidden())

    def test_all_busy_states_block_presentation_and_handoff(self):
        states = [(self.window, "_measurement_starting", True),
                  (self.window, "_capture_next_frame", True),
                  (self.window, "_pending_auto_path", "capture.tiff"),
                  (self.window.controller, "_ae_calibration_run", object()),
                  (self.window.smu_manager.control, "is_busy", True),
                  (self.window.smu_manager.control, "ownership", "RECIPE"),
                  (self.window.emergency_manager, "is_active", True),
                  (self.window.light_service, "busy", "connect"),
                  (self.window, "_close_in_progress", True),
                  (self.window, "_pending_software_update", Path("job.json"))]
        self.deliver(offer())
        for owner, key, value in states:
            with self.subTest(key=key):
                old = getattr(owner, key, None)
                setattr(owner, key, value)
                self.controller.poll()
                self.controller.open_update()
                self.assertTrue(self.controller.notification.isHidden())
                setattr(owner, key, old)
        self.window.check_software_updates.assert_not_called()

    def test_unknown_state_and_disabled_window_fail_closed(self):
        self.deliver(offer())
        self.window.setEnabled(False)
        self.controller.poll()
        self.assertTrue(self.controller.notification.isHidden())
        self.window.setEnabled(True)
        del self.window.smu_manager.control.ownership
        self.controller.poll()
        self.assertTrue(self.controller.notification.isHidden())

    def test_disabled_never_starts_network_thread(self):
        self.controller.settings.setValue("enabled", False)
        with patch("gui.auto_update.Thread") as thread:
            self.controller.start()
        thread.assert_not_called()
        self.deliver(offer())
        self.assertTrue(self.controller.notification.isHidden())

    def test_attempt_time_persisted_before_network_even_on_failure(self):
        observed = []
        def start():
            settings = update_settings(Path(self.temp.name))
            observed.append(float(settings.value("last_check_utc")))
        with patch("gui.auto_update.Thread") as thread:
            thread.return_value.start.side_effect = start
            self.controller.start()
            self.assertTrue(thread.call_args.kwargs["daemon"])
        self.assertGreater(observed[0], 0)
        with patch("gui.auto_update.Thread") as thread:
            self.controller.start()
        thread.assert_not_called()
        self.assertEqual(24, int(self.controller.settings.value("interval_hours")))

    def test_24_hour_boundary_and_corrupt_clock(self):
        settings = self.controller.settings
        settings.setValue("last_check_utc", 100000)
        self.assertFalse(check_due(settings, 100001))
        self.assertFalse(check_due(settings, 186399))
        self.assertTrue(check_due(settings, 186400))
        self.assertTrue(check_due(settings, 99999))
        for value in ("bad", "nan", "inf", -1):
            settings.setValue("last_check_utc", value)
            self.assertTrue(check_due(settings, 100000))

    def test_later_survives_restart_and_cached_notes_retranslate(self):
        self.deliver(offer())
        self.controller.remind_later()
        self.controller.settings.setValue("last_check_utc", time.time())
        self.controller.settings.sync()
        other = AutoUpdateController(self.window)
        self.addCleanup(other.timer.stop)
        with patch("gui.auto_update.Thread") as thread:
            other.start()
        thread.assert_not_called()
        other.poll()
        self.assertTrue(other.notification.isHidden())
        other.remind_at = time.time() - 1
        other.poll()
        self.assertFalse(other.notification.isHidden())
        self.assertIn("99.0.0", other.label.text())
        set_language(Language.EN_US, persist=False)
        self.assertIn("New changes", other.notes.toPlainText())

    def test_notes_are_inline_and_handoff_is_explicit(self):
        self.deliver(offer())
        self.controller.toggle_notes()
        self.assertFalse(self.controller.notes.isHidden())
        self.assertIsNone(self.app.activeModalWidget())
        self.window.check_software_updates.assert_not_called()
        self.controller.open_update()
        self.window.check_software_updates.assert_called_once()
        self.controller.poll()
        self.assertTrue(self.controller.notification.isHidden())

    def test_notification_is_separate_nonmodal_window_without_main_layout_space(self):
        self.assertEqual(0, self.window.centralWidget().layout().count())
        self.deliver(offer())
        self.app.processEvents()
        notification = self.controller.notification
        self.assertTrue(notification.isWindow())
        self.assertFalse(notification.isModal())
        self.assertEqual(Qt.WindowModality.NonModal, notification.windowModality())
        self.assertTrue(notification.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating))
        self.assertIsNone(self.app.activeModalWidget())
        self.assertTrue(self.window.isEnabled())
        self.assertEqual(0, self.window.centralWidget().layout().count())

    def test_close_and_escape_defer_instead_of_reopening_on_next_poll(self):
        for action in (lambda: self.controller.notification.close(),
                       lambda: QTest.keyClick(self.controller.notification, Qt.Key.Key_Escape)):
            with self.subTest(action=action):
                self.controller.remind_at = 0
                self.deliver(offer())
                action()
                self.controller.poll()
                self.assertTrue(self.controller.notification.isHidden())
                self.assertGreater(self.controller.remind_at, time.time() + 23 * 3600)
                saved = update_settings(Path(self.temp.name))
                self.assertEqual(self.controller.remind_at, float(saved.value("remind_after_utc")))

    def test_visible_notification_hides_during_measurement_then_returns(self):
        self.deliver(offer())
        self.assertTrue(self.controller.notification.isVisible())
        self.window._measurement_worker = object()
        self.controller.poll()
        self.assertTrue(self.controller.notification.isHidden())
        self.assertEqual(0, self.controller.remind_at)
        self.window._measurement_worker = None
        self.controller.poll()
        self.assertTrue(self.controller.notification.isVisible())

    def test_setting_cancel_and_apply_persist_and_hide(self):
        self.deliver(offer())
        dialog = GeneralSettingsDialog(self.window)
        dialog.auto_update_checkbox.setChecked(False)
        dialog.reject()
        self.assertTrue(self.controller.settings.value("enabled", True, type=bool))
        dialog._apply()
        self.assertFalse(update_settings(Path(self.temp.name)).value("enabled", True, type=bool))
        self.assertTrue(self.controller.notification.isHidden())

    def test_corrupt_cache_ignored_without_dialog(self):
        self.controller.settings.setValue("cached_offer", '{"sha":"../../invalid"}')
        self.controller.settings.setValue("enabled", False)
        with self.assertLogs("gui.auto_update"):
            self.controller.start()
        self.assertIsNone(self.controller.offer)

    def test_deadline_discards_late_result(self):
        results = Queue()
        self.controller.results = results
        self.controller.deadline = time.monotonic() - 1
        with self.assertLogs("gui.auto_update"):
            self.controller.poll()
        results.put(offer())
        self.controller.poll()
        self.assertIsNone(self.controller.offer)

    def test_real_worker_does_not_freeze_gui_or_require_join(self):
        entered, release = Event(), Event()
        identities = []
        def fetch(**kwargs):
            identities.append(get_ident())
            self.assertEqual(5, kwargs["timeout"])
            entered.set()
            release.wait(3)
            return offer()
        with patch("gui.auto_update.check_latest", side_effect=fetch):
            try:
                self.controller.start()
                self.assertTrue(entered.wait(1))
                heartbeat = []
                QTimer.singleShot(0, lambda: heartbeat.append(True))
                self.app.processEvents()
                self.assertEqual([True], heartbeat)
                self.assertNotEqual(get_ident(), identities[0])
                self.window.close()
            finally:
                release.set()
                deadline = time.monotonic() + 2
                while self.controller.results.empty() and time.monotonic() < deadline:
                    time.sleep(0.01)


class MetadataTimeoutTests(unittest.TestCase):
    def test_timeout_reaches_both_fixed_metadata_requests(self):
        from core import software_update as update
        history = {"schema_version": 1, "releases": offer().releases}
        with patch.object(update, "_json_url", side_effect=[{"sha": "a" * 40}, history]) as fetch:
            update.check_latest(timeout=5)
        self.assertEqual([5, 5], [call.kwargs["timeout"] for call in fetch.call_args_list])
        self.assertIn("/" + "a" * 40 + "/release_history.json", fetch.call_args.args[0])

    def test_timeout_passed_to_urlopen_and_oversized_metadata_rejected(self):
        import io
        from core import software_update as update
        with patch.object(update, "urlopen", return_value=io.BytesIO(b'{}')) as request:
            update._json_url("https://api.github.com/example", timeout=5)
        self.assertEqual(5, request.call_args.kwargs["timeout"])
        with patch.object(update, "_request", return_value=io.BytesIO(b" " * (2 * 1024 * 1024 + 1))):
            with self.assertRaises(update.UpdateError):
                update._json_url("https://api.github.com/example", timeout=5)
