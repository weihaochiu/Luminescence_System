from __future__ import annotations

import os
import threading
import time
import unittest
from dataclasses import replace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QDialogButtonBox, QWidget
from core.i18n import i18n, Language
from gui.measurement_worker import MeasurementCancelled
from gui.polarity_measurement import PolarityMeasurementError, PolarityMeasurementResult, PolarityWiringSession, SampleStatistics, WiringSelection
from gui.el_matrix_hardware import ELMatrixHardwareAdapter
from gui.polarity_wiring import WIRING_CHOICES, WIRING_GROUPS, PolarityWiringBridge, PolarityWiringDialog, WiringDiagram, WiringRequest
from gui.smu_control import SMUOwnership
from tests import test_smu_manual_sequence as sequence


def low_result():
    settings = sequence.ManualSMUSequenceTests.sampling_settings()
    return PolarityMeasurementResult(
        "INVALID", None, SampleStatistics((-0.000001,), -0.000001, 0, 0, 0, "median"),
        SampleStatistics((0.0001,), 0.0001, 0, 0, 0, "median"),
        settings.snapshot(), "Voc below minimum",
    )


class WiringControlTests(unittest.TestCase):
    def setUp(self):
        self.h = sequence.ManualSMUSequenceTests()
        self.h.setUp()
        self.control, self.driver = self.h.control, self.h.driver
        self.driver.voc_v = 0.0001
        self.driver.jsc_current_a = -0.0000001

    def tearDown(self):
        self.h.tearDown()

    def manual(self, mode="CC"):
        return self.control.request_manual_output_sequence(
            "Ch1", mode, 0.006 if mode == "CC" else 0.8,
            2.0 if mode == "CC" else 0.02, 2.0,
            self.h.select_channel, self.h.verify_channel, self.h.clear_channels,
            lambda: self.h.events.append("LIGHT_ON"),
            lambda: self.h.events.append("LIGHT_OFF"), self.h.sampling_settings(),
        )

    def recipe(self, channel="CH2", session=None, check_cancel=lambda: None):
        return self.control.recipe_polarity_measurement(
            self.h.sampling_settings(), 2.0, channel=channel, wiring_session=session,
            light_on=lambda: self.h.events.append("LIGHT_ON"),
            light_off=lambda: self.h.events.append("LIGHT_OFF"),
            check_cancel=check_cancel, wait_ms=lambda _: None, status=lambda _: None,
        )

    def test_channel_scope_prompts_each_channel(self):
        self.control.acquire_recipe()
        session = PolarityWiringSession()
        calls = []
        def select(result, channel, check):
            calls.append(channel)
            return WiringSelection("nip_red_p" if channel == "CH1" else "pin_red_n")
        self.control.wiring_selector = select
        first = self.recipe("CH1", session)
        second = self.recipe("CH2", session)
        self.assertEqual(["CH1", "CH2"], calls)
        self.assertEqual((1, -1), (first["polarity_factor"], second["polarity_factor"]))
        self.assertEqual("CHANNEL", second["manual_wiring_scope"])
        self.assertEqual("CH2", second["manual_wiring_origin_channel"])
        self.assertFalse(second["manual_wiring_reused"])
        self.assertIsNone(session.selection)

    def test_all_scope_reuses_each_wiring_with_current_channel_samples(self):
        self.control.acquire_recipe()
        for choice in (*WIRING_CHOICES, *WIRING_GROUPS):
            with self.subTest(choice=choice.key):
                session, calls = PolarityWiringSession(), []
                self.control.wiring_selector = lambda *args: calls.append(1) or WiringSelection(choice.key, "MEASUREMENT")
                first = self.recipe("CH1", session)
                self.driver.voc_v = .0002
                second = self.recipe("CH3", session)
                self.assertEqual(1, len(calls))
                self.assertEqual(choice.factor, second["polarity_factor"])
                self.assertEqual("MEASUREMENT", second["manual_wiring_scope"])
                self.assertEqual("CH1", second["manual_wiring_origin_channel"])
                self.assertTrue(second["manual_wiring_reused"])
                self.assertEqual(first["manual_confirmed_at"], second["manual_confirmed_at"])
                self.assertEqual(.0002, second["Voc"]["representative"])
                for mode, level, compliance in (("CV", .8, .02), ("CC", .006, 2)):
                    self.assertEqual(level * choice.factor, self.control.recipe_output(mode, level, compliance))
                    self.control.recipe_output_off()

    def test_all_scope_preserves_automatic_success_and_quality_failures(self):
        self.control.acquire_recipe()
        session = PolarityWiringSession()
        self.control.wiring_selector = lambda *args: WiringSelection("nip_red_n", "MEASUREMENT")
        self.recipe("CH1", session)
        self.control.wiring_selector = lambda *args: self.fail("Unexpected prompt")
        self.driver.voc_v = .8
        self.driver.jsc_current_a = -.002
        result = self.recipe("CH2", session)
        self.assertEqual("AUTOMATIC", result["polarity_source"])
        self.assertEqual(1, result["polarity_factor"])
        self.driver.jsc_samples = [-.002, .002, -.002, -.002, -.002]
        with self.assertRaises(PolarityMeasurementError):
            self.recipe("CH3", session)
        self.assertFalse(self.driver.output)

    def test_roi_scope_transfers_only_with_current_run_results(self):
        self.control.acquire_recipe()
        roi = ELMatrixHardwareAdapter(self.control, None, None, self.h.sampling_settings())
        calls = []
        self.control.wiring_selector = lambda *args: calls.append(1) or WiringSelection("red_n", "MEASUREMENT")
        first = self.recipe("CH1", roi.wiring_session)
        run = ELMatrixHardwareAdapter(self.control, None, None, self.h.sampling_settings())
        run.wiring_session = PolarityWiringSession.from_prepared_results([first])
        result = self.recipe("CH4", run.wiring_session)
        self.assertTrue(result["manual_wiring_reused"])
        self.assertEqual(1, len(calls))
        self.control.safe_shutdown()
        self.control.acquire_recipe()
        next_run = ELMatrixHardwareAdapter(self.control, None, None, self.h.sampling_settings())
        self.recipe("CH1", next_run.wiring_session)
        self.assertEqual(2, len(calls))
        self.assertIsNone(PolarityWiringSession.from_prepared_results([]).selection)
        self.assertIsNone(PolarityWiringSession.from_prepared_results([
            {**first, "manual_wiring_scope": "CHANNEL"}]).selection)

    def test_cancelled_all_scope_selection_is_not_saved(self):
        self.control.acquire_recipe()
        session = PolarityWiringSession()
        cancelled = threading.Event()
        def select(*args):
            cancelled.set()
            return WiringSelection("nip_red_p", "MEASUREMENT")
        def check():
            if cancelled.is_set():
                raise MeasurementCancelled()
        self.control.wiring_selector = select
        with self.assertRaises(MeasurementCancelled):
            self.recipe("CH1", session, check)
        self.assertIsNone(session.selection)
        self.assertFalse(self.driver.output)

    def test_all_scope_does_not_leak_between_manual_operations(self):
        calls = []
        self.control.wiring_selector = lambda *args: calls.append(1) or WiringSelection("nip_red_p", "MEASUREMENT")
        for _ in range(2):
            self.assertTrue(self.manual())
            self.h.wait_until(lambda: not self.control.is_busy)
            saved = self.control.last_manual_polarity_snapshot
            self.assertEqual("MEASUREMENT", saved["manual_wiring_scope"])
            self.assertFalse(saved["manual_wiring_reused"])
            self.control.request_manual_off()
            self.h.wait_for_abort()
        self.assertEqual(2, len(calls))

    def test_manual_all_wirings_both_source_modes_and_audit(self):
        for mode in ("CC", "CV"):
            for choice in (*WIRING_CHOICES, *WIRING_GROUPS):
                with self.subTest(mode=mode, choice=choice.key):
                    def select(result, channel, check):
                        check()
                        self.assertFalse(self.driver.output)
                        self.assertEqual("Ch1", channel)
                        self.assertEqual("LIGHT_OFF", self.h.events[-1])
                        return choice.key
                    self.control.wiring_selector = select
                    self.assertTrue(self.manual(mode))
                    self.h.wait_until(lambda: not self.control.is_busy)
                    self.assertTrue(self.driver.output)
                    level = 0.006 if mode == "CC" else 0.8
                    compliance = 2.0 if mode == "CC" else 0.02
                    self.assertIn((mode, level * choice.factor, compliance), self.h.events)
                    saved = self.control.last_manual_polarity_snapshot
                    self.assertEqual(choice.key, saved["manual_wiring"])
                    self.assertEqual("MANUAL_WIRING", saved["polarity_source"])
                    self.assertEqual("INVALID", saved["automatic_validity_result"])
                    self.assertEqual(0.0001, saved["Voc"]["representative"])
                    self.assertTrue(saved["manual_confirmed_at"])
                    self.assertTrue(self.control.request_manual_off())
                    self.h.wait_for_abort()

    def test_recipe_all_wirings_both_source_modes_and_audit(self):
        for choice in (*WIRING_CHOICES, *WIRING_GROUPS):
            for mode in ("CC", "CV"):
                with self.subTest(choice=choice.key, mode=mode):
                    self.control.acquire_recipe()
                    self.control.wiring_selector = lambda result, channel, check: choice.key
                    result = self.recipe()
                    self.assertEqual(choice.factor, result["polarity_factor"])
                    self.assertEqual("COMPLETED", result["polarity_check_status"])
                    self.assertEqual("INVALID", result["automatic_validity_result"])
                    self.assertIn("Voc", result["failure_reason"])
                    level = 0.006 if mode == "CC" else 0.8
                    actual = self.control.recipe_output(mode, level, 2 if mode == "CC" else .02)
                    self.assertEqual(level * choice.factor, actual)
                    self.control.safe_shutdown(SMUOwnership.RECIPE)

    def test_low_jsc_and_both_low_also_prompt(self):
        for voc in (0.8, 0.0001):
            self.driver.voc_v = voc
            self.driver.jsc_current_a = -0.0000001
            calls = []
            self.control.wiring_selector = lambda result, channel, check: calls.append(result) or "nip_red_p"
            self.assertTrue(self.manual())
            self.h.wait_until(lambda: not self.control.is_busy)
            self.assertEqual(1, len(calls))
            self.assertTrue(self.driver.output)
            self.control.request_manual_off()
            self.h.wait_for_abort()

    def test_auto_success_never_prompts(self):
        self.driver.voc_v = 0.8
        self.driver.jsc_current_a = -.002
        self.control.wiring_selector = lambda *args: self.fail("Unexpected prompt")
        self.assertTrue(self.manual())
        self.h.wait_until(lambda: not self.control.is_busy)
        self.assertTrue(self.driver.output)
        self.assertEqual("AUTOMATIC", self.control.last_manual_polarity_snapshot["polarity_source"])

    def test_manual_cancel_never_enables_formal_output(self):
        self.control.wiring_selector = lambda *args: None
        self.assertTrue(self.manual())
        self.h.wait_for_abort()
        self.assertFalse(self.driver.output)
        self.assertEqual(2, self.driver.output_on_attempts)
        self.assertIsNone(self.h.active_channel)

    def test_recipe_cancel_is_cancellation(self):
        self.control.acquire_recipe()
        self.control.wiring_selector = lambda *args: None
        with self.assertRaises(MeasurementCancelled):
            self.recipe()
        self.assertFalse(self.driver.output)
        self.assertIsNone(self.control.polarity.factor)

    def test_recipe_selected_direction_obeys_asymmetric_limits(self):
        self.control.acquire_recipe()
        self.control.wiring_selector = lambda *args: "nip_red_n"
        self.recipe()
        self.control.safety.limits = replace(self.control.safety.limits, minimum_voltage_v=-.1)
        with self.assertRaises(ValueError):
            self.control.recipe_output("CV", .8, .02)
        self.assertFalse(self.driver.output)
        self.assertEqual(2, self.driver.output_on_attempts)

    def test_light_off_failure_after_selection_prevents_output(self):
        self.control.acquire_recipe()
        self.control.wiring_selector = lambda *args: "nip_red_p"
        calls = []
        def light_off():
            calls.append(1)
            if len(calls) == 3:
                raise RuntimeError("White light OFF unconfirmed")
        with self.assertRaisesRegex(RuntimeError, "White light"):
            self.control.recipe_polarity_measurement(
                self.h.sampling_settings(), 2, channel="CH1", light_on=lambda: None,
                light_off=light_off, check_cancel=lambda: None,
                wait_ms=lambda _: None, status=lambda _: None,
            )
        self.assertFalse(self.driver.output)
        self.assertIsNone(self.control.polarity.factor)

    def test_stale_manual_answer_after_stop_or_emergency_is_rejected(self):
        for emergency in (False, True):
            if emergency:
                self.h.tearDown()
                self.h.setUp()
                self.control, self.driver = self.h.control, self.h.driver
                self.driver.voc_v = .0001
            entered, release = threading.Event(), threading.Event()
            def select(*args):
                entered.set()
                release.wait(2)
                return "nip_red_p"
            self.control.wiring_selector = select
            self.manual()
            self.assertTrue(entered.wait(2))
            if emergency:
                self.control.request_emergency_off()
            else:
                self.control.request_manual_off()
            release.set()
            self.h.wait_until(lambda: not self.control.is_busy)
            self.assertFalse(self.driver.output)
            self.assertEqual(2, self.driver.output_on_attempts)

    def test_routing_changed_during_selection_blocks_output(self):
        def select(*args):
            self.h.active_channel = "Ch2"
            return "nip_red_p"
        self.control.wiring_selector = select
        self.manual()
        self.h.wait_for_abort()
        self.assertFalse(self.driver.output)
        self.assertEqual(2, self.driver.output_on_attempts)

    def test_other_failures_never_prompt(self):
        for failure in ("communication", "variation", "sign", "off", "invalid", "nan"):
            with self.subTest(failure=failure):
                prompts = []
                self.control.wiring_selector = lambda *args: prompts.append(args) or "nip_red_p"
                self.driver.fail_measurement = failure == "communication"
                self.driver.unconfirm_after_temporary_on = failure == "off"
                self.driver.voc_v = .8
                self.driver.jsc_current_a = .002 if failure == "invalid" else -.002
                self.driver.jsc_samples = {
                    "variation": [-.001, -.001, -.005, -.001, -.001],
                    "sign": [-.002, .002, -.002, -.002, -.002],
                    "nan": [float("nan")],
                }.get(failure, [])
                self.control.acquire_recipe()
                with self.assertRaises(Exception):
                    self.recipe()
                self.assertEqual([], prompts)
                self.assertFalse(self.driver.output)
                # Recreate after intentionally latched hardware failures.
                self.driver.unconfirm_after_temporary_on = False
                self.h.tearDown()
                self.h.setUp()
                self.control, self.driver = self.h.control, self.h.driver

    def test_invalid_choice_and_output_change_block_resume(self):
        for choice in ("invalid", "nip_red_p"):
            self.control.acquire_recipe()
            def select(*args):
                if choice != "invalid":
                    self.driver.query_returns_unknown = True
                return choice
            self.control.wiring_selector = select
            with self.assertRaises(Exception):
                self.recipe()
            self.assertEqual(2, self.driver.output_on_attempts)
            self.driver.query_returns_unknown = False
            self.h.tearDown()
            self.h.setUp()
            self.control, self.driver = self.h.control, self.h.driver
            self.driver.voc_v = .0001


class WiringDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_selection_required_and_mapping_exact(self):
        dialog = PolarityWiringDialog(WiringRequest(low_result(), "Ch1"))
        self.assertIsNone(dialog.selected_wiring)
        self.assertEqual(0, dialog.scopes.checkedId())
        self.assertFalse(dialog.buttons.button(QDialogButtonBox.StandardButton.Ok).isEnabled())
        self.assertEqual(2, len(dialog.choices.buttons()))
        self.assertCountEqual(WIRING_CHOICES, [diagram.choice for diagram in dialog.findChildren(WiringDiagram)])
        for index, expected in enumerate(("red_n", "red_p")):
            group = WIRING_GROUPS[index]
            self.assertEqual((-1, 1)[index], group.factor)
            self.assertEqual(((0, 2), (1, 3))[index], group.diagram_indices)
            self.assertTrue(all(WIRING_CHOICES[i].factor == group.factor for i in group.diagram_indices))
            dialog.choices.button(index).click()
            self.assertEqual(expected, dialog.selected_wiring)
            self.assertEqual(WiringSelection(expected), dialog.selected_selection)
            self.assertTrue(dialog.buttons.button(QDialogButtonBox.StandardButton.Ok).isEnabled())
            self.assertEqual(1, sum(button.isChecked() for button in dialog.choices.buttons()))
        dialog.close()

    def test_both_languages_show_complete_diagrams_and_scope_controls(self):
        previous_language = i18n.language
        self.addCleanup(lambda: i18n.set_language(previous_language))
        for language in (Language.ZH_TW, Language.EN_US):
            i18n.set_language(language)
            dialog = PolarityWiringDialog(WiringRequest(low_result(), "CH1"))
            dialog.show()
            self.app.processEvents()
            for diagram in dialog.findChildren(WiringDiagram):
                self.assertTrue(diagram.parentWidget().rect().contains(diagram.geometry()))
            for radio in dialog.scopes.buttons():
                self.assertTrue(dialog.rect().contains(radio.geometry()))
            dialog.close()

    def pump(self, predicate):
        deadline = time.monotonic() + 2
        while not predicate() and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(.005)
        self.assertTrue(predicate())

    def test_bridge_confirm_from_gui_thread(self):
        parent = QWidget()
        bridge = PolarityWiringBridge(parent)
        answers = []
        thread = threading.Thread(target=lambda: answers.append(bridge.select(low_result(), "Ch3", lambda: None)))
        thread.start()
        self.pump(lambda: bool(bridge.dialogs))
        dialog = next(iter(bridge.dialogs))
        dialog.choices.button(0).click()
        dialog.scopes.button(1).click()
        dialog.accept()
        thread.join(2)
        self.assertEqual([WiringSelection("red_n", "MEASUREMENT")], answers)
        parent.close()

    def test_bridge_cancellation_closes_dialog_and_rejects_late_answer(self):
        parent = QWidget()
        bridge = PolarityWiringBridge(parent)
        cancelled = threading.Event()
        errors = []
        def check():
            if cancelled.is_set():
                raise MeasurementCancelled()
        def run():
            try:
                bridge.select(low_result(), "Ch4", check)
            except MeasurementCancelled:
                errors.append("cancelled")
        thread = threading.Thread(target=run)
        thread.start()
        self.pump(lambda: bool(bridge.dialogs))
        cancelled.set()
        self.pump(lambda: not bridge.dialogs)
        thread.join(2)
        self.assertEqual(["cancelled"], errors)
        parent.close()
