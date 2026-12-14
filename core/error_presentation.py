from __future__ import annotations

"""Present observed event evidence without inferring a physical root cause."""

from typing import TYPE_CHECKING

from .error_context import sanitize_text
from .error_registry import Severity
from .i18n import tr

if TYPE_CHECKING:
    from .error_reporter import ErrorEvent


def event_summary(event: ErrorEvent) -> str:
    context = event.context
    lines: list[str] = []
    # A supplied translation is already specific (e.g. measured Voc/Jsc limits).
    if event.message_key:
        lines.append(sanitize_text(event.message))
    if context.actual and sanitize_text(context.actual) not in lines:
        lines.append(tr("errors.observed.actual", value=context.actual))
    if (context.exception_message and context.exception_message != context.actual
            and sanitize_text(context.exception_message) not in lines):
        lines.append(tr("errors.observed.exception", kind=context.exception_type or "", value=context.exception_message))
    if not lines:
        lines.extend((sanitize_text(event.message), tr("errors.observed.no_reply")))
    for field in ("operation", "channel", "instrument", "resource", "recipe", "sample_id",
                  "command", "expected", "source_mode", "setpoint", "compliance"):
        value = getattr(context, field)
        if value:
            if field == "operation":
                key = f"errors.operation.{value}"
                translated = tr(key)
                if translated != f"[{key}]":
                    value = f"{translated} ({value})"
            lines.append(tr(f"errors.observed.{field}", value=value))
    for field in ("selected_smu_channel", "physical_relay_channel", "output_state_after_abort",
                  "routing_final_state", "white_light_final_state"):
        if context.extra.get(field):
            lines.append(tr(f"errors.observed.{field}", value=context.extra[field]))
    if context.extra.get("raw_samples"):
        measurement = context.extra.get("measurement_type", "")
        unit = {"Voc": "V", "Jsc": "mA/cm²"}.get(measurement, "")
        lines.append(tr("errors.observed.samples", measurement=measurement,
                        unit=unit, value=context.extra["raw_samples"]))
    return sanitize_text("\n\n".join(dict.fromkeys(lines)))


def event_actions(event: ErrorEvent) -> tuple[str, ...]:
    if event._has_measured_polarity_limit_failure:
        return event.solutions
    if event.severity is Severity.CRITICAL or event.code.startswith("SMU-"):
        return (tr("errors.observed.action_safety"),)
    if event.code == "MEAS-101":
        return (tr("errors.observed.action_preflight"),)
    if event.code in {"CFG-101", "REC-101", "REC-201", "FILE-201"}:
        return (tr("errors.observed.action_data"),)
    # No speculative checklist when the event provides no diagnosis.
    return (tr("errors.observed.action_report"),)
