from __future__ import annotations

from email import policy
from email.parser import BytesParser
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import get_ident
from time import monotonic
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
import zipfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEvent, QSettings, QThreadPool
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QMainWindow

from core.error_report_bundle import (RecentLogBuffer, collect_logs, create_error_bundle,
                                     mailto_url, save_email_draft, save_email_text)
from core.error_reporter import ErrorReporter
from core.i18n import Language, configure_i18n, set_language
from gui.dialogs.error_dialog import ErrorDialog
from gui.error_center import ErrorCenterDialog
from gui.error_report import ErrorReportController, ErrorReportDialog
from tests.qt_test_utils import ensure_qapplication


class ErrorBundleTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.logs = self.root / "logs"
        self.logs.mkdir()
        self.payload = {"error_code": "CAM-203", "event_id": "test-event",
                        "screenshot_status": "captured", "context": {"api_key": "hidden-secret"}}

    def bundle(self, **kwargs):
        return create_error_bundle(self.root / "reports", self.payload,
            'Command: password="diagnostic-secret"', "at the error", b"png-bytes", self.logs, **kwargs)

    def test_archive_has_matching_metadata_screenshot_and_redacted_logs(self):
        path = self.logs / "luminescence_system.log"
        original = 'Authorization: Bearer log-secret\n'
        path.write_text(original)
        (self.logs / "old.zip").write_bytes(b"not a log")
        archive_path = self.bundle()
        self.assertEqual("CAM-203.zip", archive_path.name)
        with zipfile.ZipFile(archive_path) as archive:
            self.assertIsNone(archive.testzip())
            metadata = json.loads(archive.read("report.json"))
            self.assertEqual("test-event", metadata["event_id"])
            self.assertEqual("[REDACTED]", metadata["context"]["api_key"])
            self.assertEqual(b"png-bytes", archive.read("screenshot.png"))
            self.assertEqual(b"at the error", archive.read("event/at_error.log"))
            self.assertNotIn(b"log-secret", archive.read("logs/luminescence_system.log"))
            self.assertNotIn(b"diagnostic-secret", archive.read("diagnostics.txt"))
            self.assertNotIn("logs/old.zip", archive.namelist())
        self.assertEqual(original, path.read_text())

    def test_same_error_code_never_overwrites_previous_event(self):
        first = self.bundle()
        previous = first.read_bytes()
        second = self.bundle()
        self.assertNotEqual(first.parent, second.parent)
        self.assertEqual(previous, first.read_bytes())

    def test_missing_logs_and_screenshot_are_explicit(self):
        target = create_error_bundle(self.root / "reports", dict(self.payload, screenshot_status="unavailable"),
            "details", "", None, self.root / "missing")
        with zipfile.ZipFile(target) as archive:
            self.assertNotIn("screenshot.png", archive.namelist())
            metadata = json.loads(archive.read("report.json"))
            self.assertEqual("unavailable", metadata["screenshot_status"])
            self.assertEqual("log_directory_unavailable", metadata["logs"][0]["status"])

    def test_invalid_error_code_cannot_escape_report_directory(self):
        self.payload["error_code"] = "../secret"
        with self.assertRaises(ValueError):
            self.bundle()
        self.assertFalse((self.root / "reports").exists())

    def test_failed_zip_does_not_leave_a_partial_attachment(self):
        with patch("core.error_report_bundle.zipfile.ZipFile.writestr", side_effect=OSError("disk full")):
            with self.assertRaisesRegex(OSError, "disk full"):
                self.bundle()
        self.assertEqual([], list((self.root / "reports").rglob("*.zip")))
        self.assertEqual([], list((self.root / "reports").rglob("*.tmp")))

    def test_log_limits_keep_tail_and_disclose_omissions_in_inventory(self):
        (self.logs / "first.log").write_text("old\n" + "new line\n" * 50)
        (self.logs / "second.log").write_text("another")
        os.utime(self.logs / "first.log", (2000000000, 2000000000))
        with patch("core.error_report_bundle.MAX_LOG_FILE", 40), patch("core.error_report_bundle.MAX_LOG_FILES", 1):
            files, inventory = collect_logs(self.logs)
        self.assertEqual(1, len(files))
        self.assertIn("Earlier log content omitted", files["logs/first.log"])
        self.assertTrue(inventory[0]["truncated"])
        self.assertEqual("omitted_size_limit", inventory[1]["status"])

    def test_active_log_is_flushed_without_changing_rotation(self):
        handler = RotatingFileHandler(self.logs / "active.log", maxBytes=200, backupCount=1)
        logging.getLogger().addHandler(handler)
        try:
            handler.handle(logging.LogRecord("test", logging.ERROR, __file__, 1, "failure", (), None))
            files, _ = collect_logs(self.logs)
            self.assertIn("failure", files["logs/active.log"])
        finally:
            logging.getLogger().removeHandler(handler)
            handler.close()

    def test_mailto_preserves_unicode_newlines_and_escapes_query_characters(self):
        body = "錯誤 & 檢查\n下一行 #?+"
        parsed = urlsplit(mailto_url("user@example.com", "主旨 & test", body))
        self.assertEqual("user@example.com", parsed.path)
        self.assertEqual({"subject": ["主旨 & test"], "body": [body]}, parse_qs(parsed.query))
        with self.assertRaises(ValueError):
            mailto_url("user@example.com\r\nBcc:other@example.com", "subject", "body")

    def test_saved_mime_draft_embeds_exact_zip_and_preserves_editable_text(self):
        attachment = self.bundle()
        save_email_text(attachment.parent, "recipient@example.com", "錯誤回報", "已補充的內文\nSteps: 1")
        draft = save_email_draft(attachment, "recipient@example.com", "錯誤回報", "已補充的內文\nSteps: 1")
        message = BytesParser(policy=policy.default).parsebytes(draft.read_bytes())
        self.assertEqual("1", message["X-Unsent"])
        self.assertEqual("錯誤回報", message["Subject"])
        self.assertIn("已補充的內文", message.get_body(preferencelist=("plain",)).get_content())
        part = next(message.iter_attachments())
        self.assertEqual("CAM-203.zip", part.get_filename())
        self.assertEqual(attachment.read_bytes(), part.get_payload(decode=True))
        self.assertIn("已補充的內文", (attachment.parent / "email.txt").read_text("utf-8"))

    def test_background_mime_creation_does_not_overwrite_newer_email_text(self):
        attachment = self.bundle()
        save_email_text(attachment.parent, "recipient@example.com", "new subject", "latest edited message")
        save_email_draft(attachment, "recipient@example.com", "older subject", "older worker snapshot")
        text = (attachment.parent / "email.txt").read_text("utf-8")
        self.assertIn("latest edited message", text)
        self.assertNotIn("older worker snapshot", text)

    def test_recent_log_buffer_is_bounded_and_redacts_exception_credentials(self):
        handler = RecentLogBuffer(limit=150)
        for n in range(15):
            handler.handle(logging.LogRecord("test", logging.ERROR, __file__, 1,
                f"{n}: token=private-value " + "x" * 60, (), None))
        snapshot = handler.snapshot()
        self.assertNotIn("private-value", snapshot)
        self.assertIn("14:", snapshot)
        self.assertLessEqual(len(snapshot), 151)


class ErrorReportGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ensure_qapplication()

    def setUp(self):
        configure_i18n(None)
        self.temp = TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.window = QMainWindow()
        self.window.setObjectName("reportTestWindow")
        self.window.resize(800, 500)
        self.window.settings = QSettings(str(self.root / "settings.ini"), QSettings.Format.IniFormat)
        self.window.error_reporter = ErrorReporter(parent=self.window)
        self.window.settings_menu = self.window.menuBar().addMenu("Settings")
        self.controller = ErrorReportController(self.window, self.root / "logs", self.root / "reports")
        self.window.show()
        self.app.processEvents()

    def tearDown(self):
        QThreadPool.globalInstance().waitForDone(10000)
        self.app.processEvents()
        logging.getLogger().removeHandler(self.controller.log_buffer)
        for dialog in list(self.controller.dialogs.values()):
            dialog.close()
        self.window.close()
        self.window.deleteLater()
        QApplication.clipboard().clear()
        # processEvents alone does not drain DeferredDelete. Destroy these test
        # windows while Python/Qt are live, rather than during native shutdown.
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.processEvents()
        self.temp.cleanup()
        configure_i18n(None)

    def dialog(self):
        event = self.window.error_reporter.report("CAM-203", present=False)
        self.controller.open_report(event)
        dialog = self.controller.dialogs[event.event_id]
        self.app.processEvents()
        return event, dialog

    def wait_task(self, dialog):
        deadline = monotonic() + 15
        while dialog.task is not None and monotonic() < deadline:
            self.app.processEvents()
        self.assertIsNone(dialog.task, dialog.status.text())

    def test_event_capture_precedes_presentation_and_later_report_does_not_recapture(self):
        seen = []
        self.window.error_reporter.presenter = lambda event: seen.append(event.event_id in self.controller.snapshots)
        event = self.window.error_reporter.report("CAM-203")
        self.assertEqual([True], seen)
        snapshot = self.controller.snapshots[event.event_id]
        self.assertFalse(snapshot["image"].isNull())
        with patch.object(self.window, "grab", side_effect=AssertionError("must not recapture")):
            self.controller.open_report(event)
        dialog = self.controller.dialogs[event.event_id]
        self.assertEqual(snapshot["payload"]["screenshot_captured_at"], dialog.record["payload"]["screenshot_captured_at"])

    def test_background_zip_and_clipboard_file_and_text_are_ready_for_any_mail_app(self):
        event, dialog = self.dialog()
        gui_thread = get_ident()
        from gui.error_report import create_error_bundle as original
        worker_threads = []
        def work(*args, **kwargs):
            worker_threads.append(get_ident())
            return original(*args, **kwargs)
        dialog.subject.setText("使用者修改的標題")
        dialog.body.setPlainText("使用者已填入重現步驟")
        with patch("gui.error_report.create_error_bundle", side_effect=work):
            dialog.prepare_bundle()
            self.wait_task(dialog)
        self.assertNotEqual(gui_thread, worker_threads[0])
        self.assertEqual("CAM-203.zip", dialog.attachment.name)
        with zipfile.ZipFile(dialog.attachment) as archive:
            self.assertEqual(event.event_id, json.loads(archive.read("report.json"))["event_id"])
            self.assertIn("screenshot.png", archive.namelist())
        dialog.buttons["copy_subject"].click()
        self.assertEqual("使用者修改的標題", QApplication.clipboard().text())
        dialog.buttons["copy_body"].click()
        self.assertEqual("使用者已填入重現步驟", QApplication.clipboard().text())
        dialog.copy_attachment()
        self.assertEqual(dialog.attachment, Path(QApplication.clipboard().mimeData().urls()[0].toLocalFile()))
        self.assertIn("使用者已填入重現步驟", (dialog.attachment.parent / "email.txt").read_text("utf-8"))

    def test_screenshot_opt_out_rebuilds_and_missing_screenshot_is_not_fabricated(self):
        _, dialog = self.dialog()
        dialog.prepare_bundle()
        self.wait_task(dialog)
        first = dialog.attachment
        dialog.include_screenshot.setChecked(False)
        self.assertFalse(first.exists())
        self.assertIsNone(dialog.attachment)
        self.assertFalse(dialog.buttons["copy_attachment"].isEnabled())
        dialog.prepare_bundle()
        self.wait_task(dialog)
        self.assertNotEqual(first.parent, dialog.attachment.parent)
        with zipfile.ZipFile(dialog.attachment) as archive:
            self.assertNotIn("screenshot.png", archive.namelist())
            self.assertEqual("excluded_by_user", json.loads(archive.read("report.json"))["screenshot_status"])

    def test_closed_report_is_removed_from_controller(self):
        event, dialog = self.dialog()
        dialog.close()
        self.assertNotIn(event.event_id, self.controller.dialogs)

    def test_open_mail_requires_recipient_and_never_claims_sent_or_attached(self):
        _, dialog = self.dialog()
        dialog.prepare_bundle()
        self.wait_task(dialog)
        with patch("gui.error_report.QDesktopServices.openUrl", return_value=True) as open_url:
            dialog.recipient.clear()
            dialog.open_mail()
            open_url.assert_not_called()
            dialog.recipient.setText("support@example.com")
            dialog.open_mail()
            self.assertEqual("mailto", open_url.call_args.args[0].scheme())
            self.assertIn("尚未寄送", dialog.status.text())
            self.assertIn("附加檔案", dialog.status.text())

    def test_default_recipient_fills_missing_or_blank_settings_and_keeps_custom_address(self):
        for saved, expected in ((None, "Weihao.chiu@gmail.com"), ("  ", "Weihao.chiu@gmail.com"),
                                ("other@example.com", "other@example.com")):
            with self.subTest(saved=saved):
                if saved is None:
                    self.window.settings.remove("error_report/recipient")
                else:
                    self.window.settings.setValue("error_report/recipient", saved)
                _, dialog = self.dialog()
                self.assertEqual(expected, dialog.recipient.text())
                self.assertFalse(dialog.recipient.isReadOnly())

    def test_eml_does_not_launch_mail_after_dialog_is_closed(self):
        _, dialog = self.dialog()
        dialog.prepare_bundle()
        self.wait_task(dialog)
        with patch("gui.error_report.QDesktopServices.openUrl") as open_url:
            dialog.open_eml()
            dialog.close()
            self.wait_task(dialog)
            open_url.assert_not_called()
        self.assertTrue((dialog.attachment.parent / "email.eml").is_file(), dialog.status.text())

    def test_language_change_keeps_user_edits_and_translates_actions(self):
        _, dialog = self.dialog()
        dialog.subject.setText("my subject")
        dialog.body.setPlainText("my steps")
        set_language(Language.EN_US, persist=False)
        self.assertEqual("my subject", dialog.subject.text())
        self.assertEqual("my steps", dialog.body.toPlainText())
        self.assertEqual("Copy ZIP Attachment", dialog.buttons["copy_attachment"].text())

    def test_escape_keeps_edited_message_and_long_paths_do_not_widen_dialog(self):
        _, dialog = self.dialog()
        dialog.prepare_bundle()
        self.wait_task(dialog)
        dialog.path_label.setText(str(dialog.attachment.parent / ("long-" * 80 + ".zip")))
        self.app.processEvents()
        self.assertLessEqual(dialog.width(), 900)
        dialog.body.setPlainText("reproduction steps saved on Escape")
        dialog.reject()
        self.assertIn("reproduction steps saved on Escape", (dialog.attachment.parent / "email.txt").read_text("utf-8"))

    def test_evicted_event_is_reported_without_a_current_screenshot(self):
        first = self.window.error_reporter.report("CAM-203", present=False)
        with patch("gui.error_report.MAX_CAPTURE_COUNT", 1):
            self.window.error_reporter.report("CAM-203", present=False)
        self.assertNotIn(first.event_id, self.controller.snapshots)
        with patch.object(self.window, "grab", side_effect=AssertionError("must not recapture")):
            self.controller.open_report(first)
        dialog = self.controller.dialogs[first.event_id]
        self.assertTrue(dialog.record["image"].isNull())
        self.assertFalse(dialog.include_screenshot.isEnabled())

    def test_open_report_retains_reviewed_screenshot_after_cache_eviction(self):
        event, dialog = self.dialog()
        with patch("gui.error_report.MAX_CAPTURE_BYTES", 0):
            self.window.error_reporter.report("CAM-203", present=False)
        self.assertTrue(self.controller.snapshots[event.event_id]["image"].isNull())
        self.assertFalse(dialog.record["image"].isNull())
        self.assertEqual("captured", dialog.record["payload"]["screenshot_status"])

    def test_history_callback_keeps_exact_event_for_repeated_code(self):
        called = []
        center = ErrorCenterDialog(self.window.error_reporter, report_opener=called.append)
        first = self.window.error_reporter.report("CAM-203", present=False)
        second = self.window.error_reporter.report("CAM-203", present=False)
        center._on_history_selected(0, 0, -1, -1)
        center.report_button.click()
        self.assertIs(first, called[0])
        self.assertNotEqual(first.event_id, second.event_id)
        center.close()

    def test_error_dialog_callback_receives_original_event(self):
        event = self.window.error_reporter.report("CAM-203", present=False)
        called = []
        dialog = ErrorDialog(event, report_opener=called.append)
        dialog.report_button.click()
        self.assertEqual([event], called)
        dialog.close()


if __name__ == "__main__":
    unittest.main()
