from __future__ import annotations

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from core.error_reporter import ErrorReporter, format_diagnostics
from core.i18n import Language, configure_i18n, set_language
from gui.dialogs.error_dialog import ErrorDialog
from tests.qt_test_utils import ensure_qapplication


class ErrorDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = ensure_qapplication()

    def tearDown(self) -> None:
        configure_i18n(None)

    def _dialog(self, code: str = "SMU-203", *, with_handlers: bool = True) -> ErrorDialog:
        event = ErrorReporter().report(
            code,
            context={"channel": "CH1", "command": ":OUTP?", "expected": "OFF", "actual": "UNKNOWN"},
            present=False,
        )
        handlers = (
            {action: (lambda _event: True) for action in event.definition.actions}
            if with_handlers else {}
        )
        dialog = ErrorDialog(event, action_handlers=handlers)
        self.addCleanup(dialog.close)
        return dialog

    def test_zh_tw_and_en_us_rendering(self) -> None:
        configure_i18n(None)
        dialog = self._dialog()
        self.assertEqual("無法確認 SMU 輸出已關閉", dialog.title_label.text())
        self.assertIn("SMU-203", dialog.code_label.text())
        set_language(Language.EN_US, persist=False)
        self.assertEqual("Unable to Confirm SMU Output OFF", dialog.title_label.text())
        self.assertIn("Error Code: SMU-203", dialog.code_label.text())

    def test_critical_has_context_specific_buttons_and_no_ignore(self) -> None:
        dialog = self._dialog()
        self.assertEqual({"safe_shutdown", "reconnect"}, set(dialog.action_buttons))
        object_names = {button.objectName().casefold() for button in dialog.findChildren(type(dialog.copy_button))}
        self.assertFalse(any("ignore" in name or "continue" in name for name in object_names))

    def test_declared_action_without_handler_is_hidden(self) -> None:
        dialog = self._dialog(with_handlers=False)
        self.assertEqual({}, dialog.action_buttons)

    def test_action_runs_once_and_disables_buttons_while_verification_is_pending(self) -> None:
        called = []
        event = ErrorReporter().report("SMU-203", present=False)
        dialog = ErrorDialog(
            event,
            action_handlers={"safe_shutdown": lambda current: called.append(current.code) or True},
        )
        self.addCleanup(dialog.close)
        dialog.action_buttons["safe_shutdown"].click()
        self.assertEqual(["SMU-203"], called)
        self.assertFalse(dialog.action_buttons["safe_shutdown"].isEnabled())
        self.assertTrue(dialog.action_status_label.isVisibleTo(dialog))

        set_language(Language.EN_US, persist=False)
        self.assertIn("requested action has started", dialog.action_status_label.text())

    def test_technical_details_and_copy_diagnostics(self) -> None:
        dialog = self._dialog()
        self.assertFalse(dialog.details_edit.isVisible())
        dialog.toggle_details()
        self.assertFalse(dialog.details_edit.isHidden())
        expected = format_diagnostics(dialog.error_event)
        self.assertEqual(expected, dialog.details_edit.toPlainText())
        dialog.copy_diagnostics()
        self.assertEqual(expected, QApplication.clipboard().text())

    def test_low_polarity_signal_shows_values_without_opening_details(self) -> None:
        for suffix, zh_reason, en_reason in (
            ("voc", "Voc 電壓過低", "Voc voltage is too low"),
            ("jsc", "Jsc 電流密度過低", "Jsc current density is too low"),
            ("both", "Voc 電壓與 Jsc 電流密度皆過低", "both Voc voltage and Jsc current density are too low"),
        ):
            with self.subTest(suffix=suffix):
                configure_i18n(None)
                event = ErrorReporter().report(
                    "MEAS-202", present=False,
                    context={"Voc": {"samples": [0.0106451] * 5}},
                    message_key=f"polarity.error.low_signal_{suffix}",
                    message_args={
                        "voc_mv": "10.6451", "voc_minimum_mv": "100",
                        "jsc": "-0.00536858696", "jsc_minimum": "0.005",
                    },
                )
                dialog = ErrorDialog(event)
                self.addCleanup(dialog.close)
                self.assertIn(zh_reason, dialog.message_label.text())
                self.assertIn("10.6451 mV", dialog.message_label.text())
                self.assertIn("|Voc| ≥ 100 mV", dialog.message_label.text())
                self.assertIn("-0.00536858696 mA/cm²", dialog.message_label.text())
                self.assertTrue(dialog.details_edit.isHidden())
                self.assertTrue(dialog.causes_heading.isHidden())
                self.assertTrue(dialog.causes_label.isHidden())
                self.assertEqual(1, len(event.solutions))
                set_language(Language.EN_US, persist=False)
                self.assertIn(en_reason, dialog.message_label.text())
                self.assertIn("10.6451 mV", dialog.message_label.text())
                self.assertIn("|Jsc| ≥ 0.005 mA/cm²", dialog.message_label.text())
                dialog.copy_diagnostics()
                self.assertIn("10.6451 mV", QApplication.clipboard().text())
                self.assertIn("0.0106451", QApplication.clipboard().text())

    def test_generic_polarity_failure_shows_observation_without_speculative_causes(self) -> None:
        dialog = self._dialog("MEAS-202")
        self.assertTrue(dialog.causes_heading.isHidden())
        self.assertIn("UNKNOWN", dialog.message_label.text())
        self.assertTrue(dialog.error_event.causes)

    def test_every_error_code_shows_evidence_without_opening_details(self) -> None:
        from core.error_registry import default_error_registry
        from PySide6.QtCore import Qt
        for definition in default_error_registry.all():
            with self.subTest(code=definition.code):
                event = ErrorReporter().report(definition.code, present=False, context={
                    "actual": ["<device> rejected request", "token=secret"],
                    "operation": "el_matrix_preflight", "resource": "D:/captures",
                    "expected": "OFF", "command": ":OUTP?",
                }, exception=OSError("disk unavailable"))
                dialog = ErrorDialog(event)
                self.addCleanup(dialog.close)
                summary = dialog.message_label.text()
                for value in ("• <device> rejected request", "D:/captures", "OFF", ":OUTP?", "disk unavailable"):
                    self.assertIn(value, summary)
                self.assertNotIn("secret", summary)
                self.assertEqual(Qt.TextFormat.PlainText, dialog.message_label.textFormat())
                self.assertTrue(dialog.details_edit.isHidden())
                self.assertTrue(dialog.causes_heading.isHidden())

    def test_missing_diagnostics_is_explicit_and_language_switches(self) -> None:
        event = ErrorReporter().report("SYS-001", present=False)
        dialog = ErrorDialog(event)
        self.addCleanup(dialog.close)
        self.assertIn("尚不能確認底層原因", dialog.message_label.text())
        set_language(Language.EN_US, persist=False)
        self.assertIn("underlying cause is not yet confirmed", dialog.message_label.text())

    def test_unknown_operation_and_long_check_list_preserve_observed_values(self) -> None:
        event = ErrorReporter().report("MEAS-101", present=False, context={
            "actual": ["x" * 2100, "final blocker"], "operation": "future_driver_operation",
            "raw_samples": [-0.01, 0.02], "measurement_type": "Voc",
        })
        dialog = ErrorDialog(event)
        self.addCleanup(dialog.close)
        summary = dialog.message_label.text()
        self.assertIn("final blocker", summary)
        self.assertIn("future_driver_operation", summary)
        self.assertNotIn("[errors.operation.", summary)
        self.assertIn("-0.01", summary)
        self.assertIn("Voc", summary)
        self.assertIn("V", summary)

    def test_copy_diagnostics_never_copies_credentials(self) -> None:
        event = ErrorReporter().report(
            "SMU-201",
            context={"command": "Authorization: Basic dXNlcjpwYXNz"},
            exception=RuntimeError('"access_token":"clipboard-secret"'),
            present=False,
        )
        dialog = ErrorDialog(event)
        self.addCleanup(dialog.close)
        dialog.copy_diagnostics()
        copied = QApplication.clipboard().text()
        self.assertNotIn("dXNlcjpwYXNz", copied)
        self.assertNotIn("clipboard-secret", copied)
        self.assertIn("[REDACTED]", copied)

    def test_view_details_deep_link_callback_receives_code(self) -> None:
        opened: list[str] = []
        event = ErrorReporter().report("CAM-203", present=False)
        dialog = ErrorDialog(event, error_center_opener=opened.append)
        self.addCleanup(dialog.close)
        dialog.open_error_center()
        self.assertEqual(["CAM-203"], opened)


if __name__ == "__main__":
    unittest.main()
