from __future__ import annotations

"""Fail-closed application shutdown coordination and operator confirmation."""

import logging
from time import monotonic
from typing import Any

from PySide6.QtGui import QCloseEvent
from PySide6.QtCore import QCoreApplication, QEventLoop
from PySide6.QtWidgets import QMessageBox

from core.i18n import tr
from core.error_context import sanitize_text


LOG = logging.getLogger(__name__)


def closeEvent(self: Any, event: QCloseEvent) -> None:  # noqa: N802 - Qt API name
    event.ignore()
    if self._close_in_progress:
        return
    updating = getattr(self, "_pending_software_update", None) is not None
    if updating:
        from .software_update import operation_active
        if operation_active(self):
            self._pending_software_update = None
            QMessageBox.warning(self, tr("update.title"), tr("update.busy"))
            return
    self._close_in_progress = True
    try:
        cancel_capture = getattr(self, "_cancel_auto_capture", None)
        if callable(cancel_capture):
            cancel_capture()
    except Exception:
        LOG.exception("Auto-capture cancellation failed during close")
    try:
        self.manual_smu_panel.flush_persistent_settings()
    except Exception as exc:
        LOG.exception("Manual SMU settings flush failed during application close")
        if updating:
            self._cancel_close_after_safety_failure(event)
            QMessageBox.warning(self, tr("update.title"), tr("errors.observed.failure_detail",
                                summary=tr("update.error.settings"), detail=sanitize_text(exc)))
            return
    self.setEnabled(False)
    self._cancel_measurement_for_emergency()
    self.smu_monitor.stop()
    thread = getattr(self, "_measurement_thread", None)
    if thread is not None and thread.isRunning():
        # Latch OFF before waiting on a worker blocked in device I/O. Do not
        # close the camera or dismantle services while that worker is alive.
        actions = [getattr(getattr(self.smu_manager, "control", None), "request_emergency_off", None),
                   lambda: self.relay_service.safe_white_light_off("application_close"),
                   lambda: self.relay_service.safe_smu_output_channels_off("application_close")]
        light = getattr(self, "light_service", None)
        if light is not None:
            actions.append(lambda: light.verify_dark(zero=True))
        for action in actions:
            if action is not None:
                try:
                    action()
                except Exception:
                    LOG.exception("Early close safety action failed; OFF remains unconfirmed")
    if not _wait_for_measurement_stop(self):
        control = getattr(self.smu_manager, "control", None)
        if control is not None:
            control.request_emergency_off()
        self._cancel_close_after_safety_failure(event)
        QMessageBox.warning(self, tr("errors.severity.warning"), tr("measurement.close_wait_timeout"))
        return

    while not self.smu_manager.confirm_safe_for_close():
        if updating:
            self._cancel_close_after_safety_failure(event)
            QMessageBox.warning(self, tr("update.title"), tr("errors.observed.shutdown_smu",
                                detail=sanitize_text(getattr(getattr(self.smu_manager, "control", None), "fault_reason", "unconfirmed") or "unconfirmed")))
            return
        decision = self._unsafe_smu_close_decision()
        if decision == "retry":
            continue
        if decision == "force" and self._confirm_forced_close():
            LOG.critical("FORCED_APPLICATION_EXIT_WITH_UNCONFIRMED_SMU_OUTPUT")
            try:
                self.emergency_manager.trigger("forced application exit")
            except Exception:
                LOG.exception("Forced-exit emergency cleanup failed")
            light = getattr(self, "light_service", None)
            if light is not None and not light.shutdown():
                QMessageBox.warning(self, tr("light.settings"), tr("light.close_unconfirmed"))
                self._cancel_close_after_safety_failure(event)
                return
            relay_controller = getattr(self, "relay_controller", None)
            relay_required = bool(relay_controller is not None and (
                relay_controller.connected or relay_controller.last_raw_status is not None))
            if relay_required and not self.relay_service.shutdown():
                self._cancel_close_after_safety_failure(event)
                QMessageBox.warning(self, tr("errors.severity.warning"), tr("errors.observed.shutdown_relay"))
                return
            self.smu_manager.shutdown(force=True)
            self.controller.close_camera()
            event.accept()
            return
        self._cancel_close_after_safety_failure(event)
        return

    light = getattr(self, "light_service", None)
    if light is not None and not light.shutdown():
        QMessageBox.warning(self, tr("light.settings"), tr("light.close_unconfirmed"))
        self._cancel_close_after_safety_failure(event)
        return
    relay_controller = getattr(self, "relay_controller", None)
    relay_required = bool(relay_controller is not None and (
        relay_controller.connected or relay_controller.last_raw_status is not None))
    relay_ok = self.relay_service.shutdown()
    if relay_required and not relay_ok:
        self._cancel_close_after_safety_failure(event)
        QMessageBox.warning(self, tr("update.title"), tr("errors.observed.shutdown_relay"))
        return
    smu_ok = self.smu_manager.shutdown(safety_confirmed=True)
    if updating and smu_ok is False:
        self._cancel_close_after_safety_failure(event)
        QMessageBox.warning(self, tr("update.title"), tr("errors.observed.shutdown_session"))
        return
    self.controller.close_camera()
    if updating:
        try:
            from .software_update import launch_installer
            launch_installer(self)
        except Exception as exc:
            LOG.exception("Software update handoff failed")
            self._cancel_close_after_safety_failure(event)
            QMessageBox.warning(self, tr("update.title"), tr("errors.observed.failure_detail",
                                summary=tr("update.error.handoff"), detail=sanitize_text(exc)))
            return
    event.accept()


def _wait_for_measurement_stop(self: Any, timeout_s: float = 2.0) -> bool:
    """Drain queued cleanup without allowing a new operator action or teardown."""
    if (getattr(self, "_measurement_starting", False)
            or getattr(self, "_preflight_in_progress", False)):
        LOG.warning("Close deferred while measurement preparation is active")
        return False
    deadline = monotonic() + timeout_s
    while True:
        thread = getattr(self, "_measurement_thread", None)
        if thread is None:
            return True
        try:
            if not thread.isRunning():
                return True
            if monotonic() >= deadline:
                LOG.error("Close deferred: measurement worker did not stop within %.1f s", timeout_s)
                return False
            QCoreApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents, 10)
            thread.wait(10)
        except RuntimeError:
            # deleteLater ran while processing the finished signal.
            return True


def _unsafe_smu_close_decision(self: Any) -> str:
    reporter = getattr(self, "error_reporter", None)
    if reporter is not None:
        reporter.report(
            "SMU-203",
            context={
                "operation": "application_close",
                "expected": "verified OUTPUT OFF before application exit",
                "actual": getattr(self.smu_manager.control, "fault_reason", "unconfirmed"),
            },
            present=False,
        )
    box = QMessageBox(self)
    box.setIcon(QMessageBox.Icon.Critical)
    box.setWindowTitle(tr("errors.SMU-203.title"))
    box.setText(tr("errors.close_smu_unconfirmed"))
    box.setInformativeText(sanitize_text(getattr(self.smu_manager.control, "fault_reason", "unconfirmed") or "unconfirmed"))
    retry = box.addButton(tr("common.retry_safe_shutdown"), QMessageBox.ButtonRole.ActionRole)
    cancel = box.addButton(tr("common.cancel_close"), QMessageBox.ButtonRole.RejectRole)
    force = box.addButton(tr("common.force_exit"), QMessageBox.ButtonRole.DestructiveRole)
    box.setDefaultButton(cancel)
    box.exec()
    clicked = box.clickedButton()
    if clicked is retry:
        return "retry"
    if clicked is force:
        return "force"
    return "cancel"


def _confirm_forced_close(self: Any) -> bool:
    answer = QMessageBox.warning(
        self,
        tr("common.confirm_force_exit"),
        tr("errors.force_exit_warning"),
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
        QMessageBox.StandardButton.Cancel,
    )
    return answer is QMessageBox.StandardButton.Yes


def _cancel_close_after_safety_failure(self: Any, event: QCloseEvent) -> None:
    self._pending_software_update = None
    self._close_in_progress = False
    self.setEnabled(True)
    if self.smu_manager.is_connected:
        self.smu_monitor.start()
    event.ignore()


def attach_close_handlers(cls: type[Any]) -> None:
    for function in (
        closeEvent,
        _unsafe_smu_close_decision,
        _confirm_forced_close,
        _cancel_close_after_safety_failure,
    ):
        setattr(cls, function.__name__, function)
