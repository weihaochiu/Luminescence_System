"""Keep recovered configuration visible and block excitation until reviewed."""
from __future__ import annotations

from core.i18n import tr
from .error_reporting import report_error


def configuration_errors(window) -> list[str]:
    errors = []
    for name in ("recipe_store", "relay_settings_store", "polarity_settings_store"):
        store = getattr(window, name, None)
        error = getattr(store, "load_error", "")
        if isinstance(error, str) and error:
            errors.append(tr("settings.recovery_detail", path=getattr(store, "path", name), detail=error))
    return errors


def ensure_configuration_ready(window) -> bool:
    errors = configuration_errors(window)
    if errors:
        report_error(window, "CFG-101", context={"operation": "configuration_recovery",
                     "actual": [tr("settings.recovery_required"), *errors]})
        return False
    return True


def require_relay_configuration_idle(window) -> None:
    from .relay_controller import RelayError
    control = window.smu_manager.control
    owner = getattr(control.ownership, "value", control.ownership)
    if (control.is_busy or owner != "IDLE"
            or getattr(window, "_measurement_thread", None) is not None
            or getattr(window, "_measurement_starting", False)):
        raise RelayError(tr("relay.configuration_busy"))
