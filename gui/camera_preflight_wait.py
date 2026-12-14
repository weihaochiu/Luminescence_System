"""Bounded owner-thread wait for the first verified frame after a restart."""
from __future__ import annotations

from time import monotonic
from typing import Callable

from PySide6.QtCore import QEventLoop, QTimer
from core.i18n import tr


def wait_for_camera_validation(controller, *, timeout_s: float = 5.0,
                               check_active: Callable[[], None] | None = None) -> bool:
    """Allow queued SDK frames to arrive without re-entering this wait.

    Call before building a camera snapshot, and again after interactive ROI
    preparation. The caller must retain its operation lock across the wait.
    A timeout leaves preflight to report the authoritative readiness failure.
    """
    if getattr(controller, "_preflight_validation_wait_active", False):
        raise RuntimeError("Camera verification is already pending")
    controller._preflight_validation_wait_active = True
    try:
        deadline = monotonic() + max(0.0, float(timeout_s))
        announced = False
        while controller.is_open:
            if check_active is not None:
                check_active()
            if controller.capture_metadata().get("ScientificMeasurementReady") is True:
                return True
            if getattr(controller, "_scientific_pull_error_reported", False):
                return False
            remaining = deadline - monotonic()
            if remaining <= 0:
                return False
            if not announced:
                controller.status_changed.emit(tr("camera.status_waiting_validation"))
                announced = True
            loop = QEventLoop()
            QTimer.singleShot(max(1, min(25, int(remaining * 1000))), loop.quit)
            loop.exec(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
        return False
    finally:
        controller._preflight_validation_wait_active = False
