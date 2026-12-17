from __future__ import annotations

import os
import threading
import time
import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from core.i18n import Language, configure_i18n, set_language, tr
from gui.instrument_state_manager import InstrumentStateManager, SMUInstrumentState, SMUUIState
from gui.keysight_b2900 import KeysightB2900Driver
from gui.main_window_devices import MainWindowDeviceMixin
from gui.polarity_settings import PolarityMeasurementSettings
from gui.smu_base import SMUDevice
from gui.smu_control import (
    SMUControlManager, SMUInterlockError, SMUOperationState, SMUOutputState, SMUOwnership,
)
from gui.smu_manual_panel import ManualSMUPanel
from tests.test_smu_manual_sequence import SequenceSMU


class LiveResource:
    """SCPI device double that records power at every parameter write."""

    def __init__(self, source: str = "CURR", level: float = 0.04, compliance: float = 3.0):
        self.source = source
        self.level = level
        self.compliance = compliance
        self.writes: list[str] = []
        self.powers: list[float] = []
        self.bad_compliance_readback = False
        self.bad_level_readback = False

    def query(self, command: str) -> str:
        if command == ":SOUR:FUNC:MODE?":
            return self.source
        if command.endswith(":PROT?"):
            if self.bad_compliance_readback and self.writes:
                return "0.12345"
            return str(self.compliance)
        if command == f":SOUR:{self.source}?":
            return str(self.level + 0.1 if self.bad_level_readback else self.level)
        raise AssertionError(f"Unexpected query: {command}")

    def write(self, command: str) -> None:
        self.writes.append(command)
        if command.startswith(":SENS:") and ":PROT " in command:
            self.compliance = float(command.split()[-1])
        elif command.startswith(f":SOUR:{self.source} "):
            self.level = float(command.split()[-1])
        else:
            raise AssertionError(f"Live update must not change mode/OUTPUT: {command}")
        self.powers.append(abs(self.level * self.compliance))


class KeysightLiveUpdateTests(unittest.TestCase):
    def test_cc_and_cv_transitions_keep_output_and_bound_intermediate_power(self) -> None:
        for source, old_level, old_limit, level, limit in (
            ("CURR", 0.04, 3.0, 0.03, 5.0),
            ("CURR", 0.03, 5.0, 0.05, 3.0),
            ("VOLT", 3.0, 0.04, 5.0, 0.03),
            ("VOLT", 5.0, 0.03, -3.0, 0.05),
        ):
            with self.subTest(source=source, level=level, limit=limit):
                resource = LiveResource(source, old_level, old_limit)
                driver = KeysightB2900Driver(resource, SMUDevice("USB", supported=True))
                update = (driver.update_current_source_parameters if source == "CURR"
                          else driver.update_voltage_source_parameters)
                update(level, limit, check_cancel=lambda: None)
                self.assertEqual(2, len(resource.writes))
                self.assertEqual(level, resource.level)
                self.assertEqual(limit, resource.compliance)
                self.assertLessEqual(max(resource.powers), 0.150000001)

    def test_mode_mismatch_is_rejected_before_writes(self) -> None:
        resource = LiveResource("VOLT")
        driver = KeysightB2900Driver(resource, SMUDevice("USB"))
        with self.assertRaisesRegex(RuntimeError, "source mode"):
            driver.update_current_source_parameters(0.005, 2, check_cancel=lambda: None)
        self.assertEqual([], resource.writes)

    def test_compliance_and_level_readback_failures_are_not_accepted(self) -> None:
        for field in ("bad_compliance_readback", "bad_level_readback"):
            with self.subTest(field=field):
                resource = LiveResource()
                setattr(resource, field, True)
                driver = KeysightB2900Driver(resource, SMUDevice("USB"))
                with self.assertRaisesRegex(RuntimeError, "verification failed"):
                    driver.update_current_source_parameters(0.005, 2, check_cancel=lambda: None)

    def test_stop_between_parameter_writes_cancels_remaining_write(self) -> None:
        resource = LiveResource()
        driver = KeysightB2900Driver(resource, SMUDevice("USB"))

        def cancel_after_write() -> None:
            if resource.writes:
                raise RuntimeError("stopped")

        with self.assertRaisesRegex(RuntimeError, "stopped"):
            driver.update_current_source_parameters(0.005, 2, check_cancel=cancel_after_write)
        self.assertEqual(1, len(resource.writes))


class LiveSequenceSMU(SequenceSMU):
    def __init__(self, events):
        super().__init__(events)
        self.update_entered: threading.Event | None = None
        self.release_update: threading.Event | None = None
        self.after_update = lambda: None

    def _live_update(self, mode, value, compliance, check_cancel):
        if self.update_entered is not None:
            self.update_entered.set()
        if self.release_update is not None:
            self.release_update.wait(3)
        check_cancel()
        if self.fail_configuration:
            raise RuntimeError("live update failure")
        self.events.append(("LIVE", mode, value, compliance))
        self.after_update()

    def update_current_source_parameters(self, value, compliance, *, check_cancel):
        self._live_update("CC", value, compliance, check_cancel)

    def update_voltage_source_parameters(self, value, compliance, *, check_cancel):
        self._live_update("CV", value, compliance, check_cancel)


class ManualLiveControlTests(unittest.TestCase):
    def setUp(self) -> None:
        self.events = []
        self.driver = LiveSequenceSMU(self.events)
        self.control = SMUControlManager()
        self.control.bind_driver(self.driver, output_confirmed_off=True)
        self.active_channel = None
        self.applied = []
        self.control.command_applied.connect(self.capture_command, Qt.ConnectionType.DirectConnection)

    def capture_command(self, *args):
        self.applied.append(args)

    def tearDown(self) -> None:
        if self.driver.release_update is not None:
            self.driver.release_update.set()
        self.control.shutdown()

    def wait_idle(self) -> None:
        deadline = time.monotonic() + 3
        while self.control.is_busy and time.monotonic() < deadline:
            time.sleep(0.005)
        self.assertFalse(self.control.is_busy)

    def start(self, mode="CC", reversed_polarity=False) -> None:
        self.driver.jsc_current_a = 0.002 if reversed_polarity else -0.002
        self.driver.voc_v = -0.8 if reversed_polarity else 0.8

        def select(channel, check_cancel):
            check_cancel()
            self.active_channel = channel
            self.events.append(("ROUTE", channel))
            return 5

        def clear():
            self.active_channel = None
            self.events.append("CLEAR")

        self.assertTrue(self.control.request_manual_output_sequence(
            "Ch1", mode, 0.006 if mode == "CC" else 1.0, 2.0 if mode == "CC" else 0.01,
            1.0, select, lambda channel: 5 if channel == self.active_channel else None,
            clear, lambda: self.events.append("LIGHT_ON"),
            lambda: self.events.append("LIGHT_OFF"),
            PolarityMeasurementSettings(
                white_light_stabilization_ms=0, anti_flicker_enabled=False,
                jsc_settle_ms=0, jsc_sample_count=1, voc_settle_ms=0, voc_sample_count=1,
            ),
        ))
        self.wait_idle()
        self.assertTrue(self.control.output_enabled)
        self.events.clear()
        self.applied.clear()

    def test_cc_and_cv_use_session_polarity_without_output_cycle_or_remeasurement(self) -> None:
        for mode in ("CC", "CV"):
            for reverse in (False, True):
                with self.subTest(mode=mode, reverse=reverse):
                    self.start(mode, reverse)
                    value, limit = (0.009, 3.0) if mode == "CC" else (1.5, 0.015)
                    self.assertTrue(self.control.request_manual_update("Ch1", mode, value, limit))
                    self.wait_idle()
                    factor = -1 if reverse else 1
                    self.assertEqual([("LIVE", mode, value * factor, limit)],
                                     [event for event in self.events if event[0] != "QUERY_OUTPUT"])
                    self.assertEqual([(mode, value, value * factor, limit, factor)], self.applied)
                    self.assertTrue(self.driver.output)
                    self.assertIs(self.control.ownership, SMUOwnership.MANUAL)
                    self.assertTrue(self.control.request_manual_off())
                    self.wait_idle()

    def test_context_and_power_limits_reject_without_device_writes(self) -> None:
        self.start()
        for args, error in ((('Ch2', 'CC', 0.005, 2), SMUInterlockError),
                            (('Ch1', 'CV', 1, 0.01), SMUInterlockError),
                            (('Ch1', 'CC', 0.05, 5), ValueError),
                            (('Ch1', 'CC', float('nan'), 2), ValueError)):
            with self.subTest(args=args), self.assertRaises(error):
                self.control.request_manual_update(*args)
        self.assertEqual([], self.events)
        self.assertTrue(self.driver.output)

    def test_idle_recipe_and_emergency_cannot_update(self) -> None:
        with self.assertRaises(SMUInterlockError):
            self.control.request_manual_update("Ch1", "CC", 0.005, 2)
        self.control.prepare_recipe_start()
        with self.assertRaises(SMUInterlockError):
            self.control.request_manual_update("Ch1", "CC", 0.005, 2)
        self.control.safe_shutdown(SMUOwnership.RECIPE)
        self.start()
        self.control.request_emergency_off()
        with self.assertRaises(SMUInterlockError):
            self.control.request_manual_update("Ch1", "CC", 0.005, 2)
        self.wait_idle()

    def test_physical_polarity_mapping_also_obeys_asymmetric_safety_limits(self) -> None:
        self.start(reversed_polarity=True)
        self.control.safety.limits = replace(self.control.safety.limits, minimum_current_a=-0.007)
        with self.assertRaises(ValueError):
            self.control.request_manual_update("Ch1", "CC", 0.009, 2)
        self.assertEqual([], self.events)
        self.assertTrue(self.driver.output)

    def test_driver_failure_closes_output_and_does_not_publish_success(self) -> None:
        self.start()
        self.driver.fail_configuration = True
        self.assertTrue(self.control.request_manual_update("Ch1", "CC", 0.005, 2))
        self.wait_idle()
        self.assertFalse(self.driver.output)
        self.assertEqual([], self.applied)
        self.assertIsNone(self.active_channel)

    def test_output_off_or_unknown_is_never_turned_on_by_update(self) -> None:
        for unknown in (False, True):
            with self.subTest(unknown=unknown):
                self.start()
                self.driver.output = False
                self.driver.query_returns_unknown = unknown
                self.assertTrue(self.control.request_manual_update("Ch1", "CC", 0.005, 2))
                self.wait_idle()
                self.assertNotIn(("OUTPUT", True), self.events)
                self.assertFalse(any(event[0] == "LIVE" for event in self.events))
                self.assertEqual([], self.applied)

    def test_routing_mismatch_before_or_after_update_latches_fault(self) -> None:
        for after in (False, True):
            with self.subTest(after=after):
                if after:
                    # A fresh manager is required after the preceding latched fault.
                    self.control.shutdown()
                    self.setUp()
                self.start()
                if after:
                    self.driver.after_update = lambda: setattr(self, "active_channel", "Ch2")
                else:
                    self.active_channel = "Ch2"
                self.assertTrue(self.control.request_manual_update("Ch1", "CC", 0.005, 2))
                self.wait_idle()
                self.assertIs(self.control.ownership, SMUOwnership.FAULT)
                self.assertFalse(self.driver.output)
                self.assertEqual([], self.applied)

    def test_busy_returns_retry_and_stop_or_emergency_cancels_inflight_update(self) -> None:
        for emergency in (False, True):
            with self.subTest(emergency=emergency):
                self.start()
                self.driver.update_entered = threading.Event()
                self.driver.release_update = threading.Event()
                self.assertTrue(self.control.request_manual_update("Ch1", "CC", 0.008, 2))
                self.assertTrue(self.driver.update_entered.wait(1))
                self.assertFalse(self.control.request_manual_update("Ch1", "CC", 0.009, 2))
                stop = self.control.request_emergency_off if emergency else self.control.request_manual_off
                self.assertTrue(stop())
                self.driver.release_update.set()
                self.wait_idle()
                self.assertFalse(self.driver.output)
                self.assertFalse(any(event[0] == "LIVE" for event in self.events))
                self.assertNotIn(("OUTPUT", True), self.events)
                self.assertEqual([], self.applied)


class ManualLivePanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        configure_i18n(None)
        self.panel = ManualSMUPanel()
        self.panel.area_spin.setValue(2)
        self.panel.setpoint_spin.setValue(3)
        self.on = replace(
            SMUUIState.disconnected(), state=SMUInstrumentState.MANUAL_OUTPUT_ON,
            connected=True, supported=True, ownership=SMUOwnership.MANUAL,
            operation=SMUOperationState.OUTPUT_ON, output_enabled=True,
            output_state=SMUOutputState.ON, manual_off_enabled=True,
        )
        self.panel.apply_ui_state(self.on)
        self.panel.update_command("CC", 0.006, 0.006, 1.0, 1)
        self.requests = []
        self.panel.live_update_requested.connect(lambda *values: self.requests.append(values))

    def tearDown(self) -> None:
        self.panel.deleteLater()
        self.app.processEvents()
        configure_i18n(None)

    def test_on_state_unlocks_only_setpoint_and_compliance(self) -> None:
        self.assertTrue(self.panel.setpoint_spin.isEnabled())
        self.assertTrue(self.panel.compliance_spin.isEnabled())
        self.assertTrue(self.panel.output_button.isEnabled())
        for widget in (self.panel.channel_combo, self.panel.mode_combo, self.panel.area_spin):
            self.assertFalse(widget.isEnabled())

    def test_rapid_changes_coalesce_and_convert_area(self) -> None:
        self.panel.setpoint_spin.setValue(4)
        self.panel.setpoint_spin.setValue(5)
        self.panel.compliance_spin.setValue(2.5)
        self.assertEqual([], self.requests)
        QTest.qWait(360)
        self.assertEqual([("Ch1", "CC", 0.01, 2.5)], self.requests)

    def test_finishing_input_applies_immediately_and_reject_restores_verified_values(self) -> None:
        self.panel.setpoint_spin.setValue(6)
        self.panel.setpoint_spin.editingFinished.emit()
        self.assertEqual([("Ch1", "CC", 0.012, 1.0)], self.requests)
        self.panel.reject_live_update()
        self.assertEqual(3, self.panel.setpoint_spin.value())
        self.assertEqual(tr("smu.live_update_rejected"), self.panel.live_update_status.text())

    def test_cv_compliance_conversion_and_runtime_language(self) -> None:
        self.panel.apply_ui_state(replace(self.on, state=SMUInstrumentState.READY_MANUAL,
                                         output_enabled=False, manual_editable=True))
        self.panel.mode_combo.setCurrentIndex(1)
        self.panel.apply_ui_state(self.on)
        self.panel.setpoint_spin.setValue(1.5)
        self.panel.compliance_spin.setValue(4)
        set_language(Language.EN_US, persist=False)
        self.assertEqual(tr("smu.live_update_pending"), self.panel.live_update_status.text())
        self.panel.compliance_spin.editingFinished.emit()
        self.assertEqual([("Ch1", "CV", 1.5, 0.008)], self.requests)

    def test_returning_to_old_value_during_inflight_command_reapplies_latest_edit(self) -> None:
        self.panel.setpoint_spin.setValue(4)
        self.panel.setpoint_spin.editingFinished.emit()
        self.panel.setpoint_spin.setValue(3)
        self.panel.setpoint_spin.editingFinished.emit()
        self.assertEqual(1, len(self.requests))
        self.panel.update_command("CC", 0.008, 0.008, 1, 1)
        QTest.qWait(360)
        self.assertEqual(("Ch1", "CC", 0.006, 1), self.requests[-1])
        self.panel.update_command("CC", 0.006, 0.006, 1, 1)
        self.assertEqual(tr("smu.live_update_applied"), self.panel.live_update_status.text())

    def test_inflight_success_after_rejection_restores_newest_verified_value(self) -> None:
        self.panel.setpoint_spin.setValue(4)
        self.panel.setpoint_spin.editingFinished.emit()
        self.panel.setpoint_spin.setValue(100)
        self.panel.reject_live_update()
        self.assertEqual(3, self.panel.setpoint_spin.value())
        self.panel.update_command("CC", 0.008, 0.008, 1, 1)
        self.assertEqual(4, self.panel.setpoint_spin.value())
        self.assertEqual(tr("smu.live_update_rejected"), self.panel.live_update_status.text())
        self.assertFalse(self.panel._live_update_timer.isActive())

    def test_busy_retry_uses_latest_values_and_stop_cancels_pending_timer(self) -> None:
        control = SimpleNamespace(request_manual_update=Mock(return_value=False))
        host = SimpleNamespace(smu_manager=SimpleNamespace(control=control),
                               manual_smu_panel=self.panel, show_smu_error=Mock())
        self.panel.live_update_requested.connect(
            lambda *values: MainWindowDeviceMixin.request_manual_smu_update(host, *values))
        self.panel.setpoint_spin.setValue(4)
        self.panel.setpoint_spin.editingFinished.emit()
        control.request_manual_update.return_value = True
        self.panel.setpoint_spin.setValue(5)
        QTest.qWait(360)
        self.assertEqual(0.01, control.request_manual_update.call_args.args[2])
        self.panel.setpoint_spin.setValue(6)
        self.panel.output_button.click()
        QTest.qWait(360)
        self.assertEqual(2, control.request_manual_update.call_count)

    def test_validation_rejection_uses_central_error_and_restores_values(self) -> None:
        control = SimpleNamespace(request_manual_update=Mock(side_effect=ValueError("power limit")))
        host = SimpleNamespace(smu_manager=SimpleNamespace(control=control),
                               manual_smu_panel=self.panel, show_smu_error=Mock())
        self.panel.setpoint_spin.setValue(100)
        MainWindowDeviceMixin.request_manual_smu_update(host, "Ch1", "CC", 0.05, 5)
        self.assertEqual(3, self.panel.setpoint_spin.value())
        host.show_smu_error.assert_called_once_with("power limit")

    def test_mouse_stop_does_not_apply_uncommitted_keyboard_input_on_focus_out(self) -> None:
        stopped = Mock()
        self.panel.output_off_requested.connect(stopped)
        self.panel.show()
        self.panel.setpoint_spin.setFocus()
        self.app.processEvents()
        self.panel.setpoint_spin.lineEdit().selectAll()
        QTest.keyClicks(self.panel.setpoint_spin, "8")
        QTest.mouseClick(self.panel.output_button, Qt.MouseButton.LeftButton)
        self.app.processEvents()
        stopped.assert_called_once_with()
        self.assertEqual([], self.requests)
        self.assertFalse(self.panel._live_update_timer.isActive())

    def test_other_states_cancel_edits_without_emitting_output_requests(self) -> None:
        startup = Mock()
        self.panel.output_requested.connect(startup)
        for state, operation in ((SMUInstrumentState.AUTO_RUNNING, SMUOperationState.RECIPE_LOCKED),
                                 (SMUInstrumentState.TRANSITIONING, SMUOperationState.BUSY),
                                 (SMUInstrumentState.ERROR, SMUOperationState.FAULT),
                                 (SMUInstrumentState.OUTPUT_UNKNOWN, SMUOperationState.FAULT),
                                 (SMUInstrumentState.EMERGENCY_STOP, SMUOperationState.EMERGENCY),
                                 (SMUInstrumentState.DISCONNECTED, SMUOperationState.READY)):
            with self.subTest(state=state):
                self.panel.apply_ui_state(self.on)
                self.panel.setpoint_spin.setValue(self.panel.setpoint_spin.value() + 1)
                self.panel.apply_ui_state(replace(self.on, state=state, operation=operation))
                self.assertFalse(self.panel.setpoint_spin.isEnabled())
                self.assertFalse(self.panel.compliance_spin.isEnabled())
                self.assertFalse(self.panel._live_update_timer.isActive())
                self.panel.setpoint_spin.editingFinished.emit()
        self.assertEqual([], self.requests)
        startup.assert_not_called()

    def test_authoritative_state_only_enables_live_policy_for_manual_on(self) -> None:
        control = SMUControlManager()
        manager = InstrumentStateManager(control)
        try:
            manager.set_connected("B2901B", True)
            self.assertFalse(manager.current.manual_live_editable)
            manager.update_ownership(SMUOwnership.MANUAL.value)
            manager.update_output(True)
            manager.update_operation_state(SMUOperationState.OUTPUT_ON.value)
            self.assertTrue(manager.current.manual_live_editable)
            self.assertFalse(manager.current.manual_editable)
            manager.update_output_state(SMUOutputState.UNKNOWN.value)
            self.assertFalse(manager.current.manual_live_editable)
        finally:
            control.shutdown()


if __name__ == "__main__":
    unittest.main()
