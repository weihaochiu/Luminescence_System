from __future__ import annotations

"""Background Recipe lifecycle wiring with centralized SMU cleanup."""

import json
from pathlib import Path
from typing import Any

from PySide6.QtCore import QThread
from PySide6.QtWidgets import QMessageBox

from core.i18n import tr

from .camera_capture_bridge import CameraCaptureBridge
from .dark_iv_chart import DarkIVChartDialog
from .error_reporting import report_error
from .camera_exposure import ExposureMode, constrained_exposure_range_us
from .el_matrix_hardware import ELMatrixHardwareAdapter
from .el_matrix_plan import ELMatrixPlan, format_duration, format_finish_time
from .el_matrix_preflight import collect_preflight_errors, collect_preflight_warnings
from .el_matrix_runner import (
    DarkIVPointProgress,
    DarkIVScanCompleted,
    ELMatrixRunner,
    MatrixRuntimeProgress,
)
from .measurement_snapshot import build_el_matrix_snapshot, snapshot_payload
from .measurement_progress_dialog import MeasurementProgressDialog
from .measurement_execution_plan import (
    build_measurement_execution_plan,
    effective_matrix_capture_axes,
)
from .measurement_worker import MeasurementProgress, MeasurementWorker
from .pixel_csv_postprocessor import (
    PixelCSVPostprocessError,
    PixelCSVPostprocessor,
    PixelCSVProgress,
    verified_safe_shutdown,
)
from .polarity_settings import PolarityMeasurementSettings
from .recipe_store import Recipe
from .recipe_roi import validate_channel_rois, channel_roi_warnings
from .recipe_roi_excitation import run_el_roi_selection
from .numeric import format_voltage_number
from .smu_control import SMUInterlockError, SMUOwnership


def _best_effort_routing_off(self: Any, source: str) -> bool:
    try:
        return bool(self.relay_service.safe_smu_output_channels_off(source))
    except Exception as exc:
        self.status_message.setText(tr("relay.safe_off_failed", reason=exc))
        return False


def _effective_capture_counts(self: Any, recipe: Recipe) -> dict[str, int]:
    try:
        return ELMatrixPlan(
            recipe,
            global_safety=self.smu_manager.control.safety.limits,
        ).capture_counts()
    except ValueError:
        return recipe.matrix_capture_counts()


def start_background_measurement(
    self: Any, run: Any, *, acquire_recipe_ownership: bool = True
) -> bool:
    from .configuration_recovery import ensure_configuration_ready
    if acquire_recipe_ownership and not ensure_configuration_ready(self):
        return False
    if self._measurement_thread is not None:
        raise RuntimeError("Measurement is already running")
    if getattr(self, "_measurement_starting", False):
        return False
    control = self.smu_manager.control
    if acquire_recipe_ownership and control.ownership is SMUOwnership.MANUAL:
        detail = tr("measurement.manual_output_shutdown_detail") if control.output_enabled else ""
        answer = QMessageBox.question(
            self,
            tr("measurement.manual_smu_active"),
            tr("measurement.manual_smu_active_question", detail=detail),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return False
    if acquire_recipe_ownership:
        if hasattr(self, "light_service"):
            self._measurement_starting = True
            try:
                if not self._prepare_light_for_measurement("recipe"):
                    return False
            finally:
                self._measurement_starting = False
        try:
            self.emergency_manager.begin_operator_operation()
            control.prepare_recipe_start(close_manual=True)
        except SMUInterlockError as exc:
            if hasattr(self, "light_service"):
                self.light_service.set_locked("recipe", False)
            self.show_smu_error(str(exc))
            return False
    thread = QThread(self)
    worker = MeasurementWorker(run)
    worker.moveToThread(thread)
    thread.started.connect(worker.execute)
    worker.progress_changed.connect(self._on_measurement_progress)
    worker.finished.connect(self._on_measurement_finished)
    worker.cancelled.connect(self._on_measurement_cancelled)
    worker.failed.connect(self._on_measurement_failed)
    for signal in (worker.finished, worker.cancelled, worker.failed):
        signal.connect(thread.quit)
    thread.finished.connect(worker.deleteLater)
    thread.finished.connect(thread.deleteLater)
    thread.finished.connect(self._clear_measurement_worker)
    self._measurement_thread = thread
    self._measurement_worker = worker
    self._measurement_hardware_active = acquire_recipe_ownership
    if acquire_recipe_ownership:
        _set_measurement_controls_locked(self, True)
    self.stop_measurement_button.setEnabled(acquire_recipe_ownership)
    self.start_measurement_button.setEnabled(False)
    thread.start()
    return True


def _set_measurement_controls_locked(self: Any, locked: bool) -> None:
    names = (
        "white_light_button", "relay_settings_action", "recipe_manager_action",
        "polarity_settings_action", "resolution_combo",
        "camera_auto_exposure_settings_action",
        "exposure_mode_combo", "exposure_spin", "gain_spin", "apply_manual_button",
        "capture_button", "auto_capture_button", "capture_action", "auto_capture_action",
        "connect_action", "manual_smu_panel", "device_panel", "measurement_path_button",
        "measurement_path_edit",
        "rotation_control", "select_dn_roi_button", "clear_dn_roi_button",
    )
    if locked:
        cancel_selection = getattr(getattr(self, "image_view", None), "cancel_roi_selection", None)
        if callable(cancel_selection):
            cancel_selection()
        states: list[tuple[Any, bool]] = []
        for name in names:
            control = getattr(self, name, None)
            if control is not None and hasattr(control, "setEnabled"):
                states.append((control, bool(control.isEnabled())))
                control.setEnabled(False)
        for control in getattr(
            getattr(self, "measurement_control_bar", None),
            "sample_id_edits",
            {},
        ).values():
            states.append((control, bool(control.isEnabled())))
            control.setEnabled(False)
        self._measurement_locked_controls = states
        self._cancel_auto_capture()
        if self.controller.is_open:
            self.controller.switch_to_manual_exposure()
        return
    if self.emergency_manager.is_active or self.smu_manager.control.ownership in (
        SMUOwnership.FAULT, SMUOwnership.EMERGENCY,
    ):
        return
    for control, enabled in getattr(self, "_measurement_locked_controls", []):
        control.setEnabled(enabled)
    self._measurement_locked_controls = []


def stop_background_measurement(self: Any) -> None:
    if not getattr(self, "_measurement_hardware_active", False):
        return
    if self._measurement_worker is not None:
        self._measurement_worker.request_cancel()
    smu_safe = self.smu_manager.control.safe_shutdown(SMUOwnership.RECIPE)
    if smu_safe:
        _best_effort_routing_off(self, "stop_measurement")
    self.relay_service.safe_white_light_off("stop_measurement")
    if hasattr(self, "light_service"):
        self.light_service.off()


def emergency_stop_measurement(self: Any) -> None:
    workflow = "Recipe / measurement" if self._measurement_worker is not None else "idle / manual"
    report = self.emergency_manager.trigger(workflow)
    if report.pending:
        self.status_message.setText(tr("measurement.emergency_pending"))
        return
    self.manual_smu_panel.reset_for_output_off()
    self._update_white_light_control()
    failed = "; ".join(report.failures)
    failure_suffix = tr("measurement.emergency_failures", failures=failed) if failed else ""
    self.status_message.setText(tr("measurement.emergency_completed", failures=failure_suffix))


def _cancel_measurement_for_emergency(self: Any) -> None:
    if self._measurement_worker is not None:
        self._measurement_worker.request_cancel()


def _stop_camera_for_emergency(self: Any) -> None:
    self._cancel_auto_capture()
    self.controller.close_camera()


def _on_measurement_progress(
    self: Any,
    progress: (
        MeasurementProgress
        | MatrixRuntimeProgress
        | DarkIVPointProgress
        | DarkIVScanCompleted
        | PixelCSVProgress
    ),
) -> None:
    dialog = getattr(self, "_measurement_progress_dialog", None)
    if isinstance(progress, DarkIVPointProgress):
        dark_iv_dialog = getattr(self, "_dark_iv_progress_dialog", None)
        if dark_iv_dialog is None:
            dark_iv_dialog = DarkIVChartDialog(self)
            self._dark_iv_progress_dialog = dark_iv_dialog
        dark_iv_dialog.add_point(progress)
        self.status_message.setText(tr(
            "dark_iv.runtime_status",
            channel=progress.channel,
            current=progress.current,
            total=progress.total,
        ))
        return
    if isinstance(progress, DarkIVScanCompleted):
        dark_iv_dialog = getattr(self, "_dark_iv_progress_dialog", None)
        if dark_iv_dialog is not None:
            dark_iv_dialog.mark_complete(progress.png_path)
        self.status_message.setText(tr(
            "dark_iv.saved_status",
            channel=progress.channel,
            path=progress.png_path,
        ))
        return
    if isinstance(progress, PixelCSVProgress):
        self._measurement_hardware_active = False
        self.stop_measurement_button.setEnabled(False)
        if dialog is not None:
            dialog.update_postprocess_progress(progress)
        self.status_message.setText(tr("progress.pixel_csv_status", current=progress.current, total=progress.total, percent=f"{progress.percent:.1f}"))
        return
    if isinstance(progress, MatrixRuntimeProgress):
        if dialog is not None:
            dialog.update_progress(progress)
        self.status_message.setText(tr("progress.runtime", phase=progress.phase, current=progress.current, total=progress.total))
        return
    suffix = f" — {progress.message}" if progress.message else ""
    self.status_message.setText(tr("progress.runtime_details", phase=progress.phase, current=progress.current, total=progress.total, details=suffix))


def _on_measurement_finished(self: Any, result: object) -> None:
    shutdown = result.get("safe_shutdown") if isinstance(result, dict) else None
    hardware_completed = bool(
        isinstance(result, dict) and result.get("hardware_measurement_completed") is True
    )
    if not hardware_completed or not verified_safe_shutdown(shutdown):
        message = tr("measurement.safe_shutdown_failed")
        self.status_message.setText(message)
        dialog = getattr(self, "_measurement_progress_dialog", None)
        if dialog is not None:
            dialog.set_failed(message)
        dark_iv_dialog = getattr(self, "_dark_iv_progress_dialog", None)
        if dark_iv_dialog is not None:
            dark_iv_dialog.mark_failed(message)
        report_error(
            self,
            "SMU-203",
            context={
                "operation": "measurement_completion_safe_shutdown",
                "expected": "verified SMU OUTPUT OFF and all routing OFF",
                "actual": shutdown,
            },
        )
        return
    self._measurement_hardware_active = False
    self._last_measurement_result = dict(result)
    if self.emergency_manager.is_active:
        self.status_message.setText(tr("measurement.aborted_emergency"))
        dialog = getattr(self, "_measurement_progress_dialog", None)
        if dialog is not None:
            dialog.set_aborted(tr("measurement.aborted_emergency"))
        return
    else:
        postprocess = result.get("postprocess", {})
        post_status = str(postprocess.get("status", "not_requested"))
        if post_status not in {"completed", "not_requested"}:
            reason = str(postprocess.get("error", tr("progress.postprocess_failed")))
            self.status_message.setText(tr("progress.postprocess_failed"))
            self._pixel_csv_retry_context = {
                "output_directory": result.get("output_directory"),
                "safe_shutdown": dict(shutdown),
                "base_result": dict(result),
            }
            dialog = getattr(self, "_measurement_progress_dialog", None)
            if dialog is not None:
                dialog.set_postprocess_failed(reason)
                dialog.show()
            return
        self._pixel_csv_retry_context = None
        self.status_message.setText(tr("measurement.completed"))
    dialog = getattr(self, "_measurement_progress_dialog", None)
    if dialog is not None:
        total = int(result.get("captures", 0)) if isinstance(result, dict) else 0
        dialog.set_complete(total)


def _on_measurement_cancelled(self: Any) -> None:
    if self.smu_manager.control.ownership is SMUOwnership.RECIPE:
        if self.smu_manager.control.safe_shutdown(SMUOwnership.RECIPE):
            _best_effort_routing_off(self, "measurement_cancelled")
            self.relay_service.safe_white_light_off("measurement_cancelled")
    self.status_message.setText(
        tr("measurement.aborted_emergency")
        if self.emergency_manager.is_active
        else tr("measurement.stopped_safely")
    )
    dialog = getattr(self, "_measurement_progress_dialog", None)
    if dialog is not None:
        if self.emergency_manager.is_active:
            dialog.set_aborted(tr("measurement.aborted_emergency"))
        else:
            dialog.set_stopped()
    dark_iv_dialog = getattr(self, "_dark_iv_progress_dialog", None)
    if dark_iv_dialog is not None:
        dark_iv_dialog.mark_aborted()


def _on_measurement_failed(self: Any, message: str) -> None:
    if self.smu_manager.control.ownership is SMUOwnership.RECIPE:
        if self.smu_manager.control.safe_shutdown(SMUOwnership.RECIPE):
            _best_effort_routing_off(self, "critical_exception_cleanup")
            self.relay_service.safe_white_light_off("critical_exception_cleanup")
    report_error(
        self,
        "MEAS-201",
        context={
            "operation": "el_matrix_measurement",
            "recipe": getattr(self.selected_recipe, "name", None),
            "actual": message,
        },
    )
    dialog = getattr(self, "_measurement_progress_dialog", None)
    if dialog is not None:
        if self.emergency_manager.is_active:
            dialog.set_aborted(tr("measurement.aborted_emergency"))
        else:
            dialog.set_failed(message)
    dark_iv_dialog = getattr(self, "_dark_iv_progress_dialog", None)
    if dark_iv_dialog is not None:
        dark_iv_dialog.mark_failed(message)


def _validate_camera_matrix(self: Any) -> list[str]:
    recipe = self.selected_recipe
    if recipe is None:
        return [tr("measurement.recipe_not_selected")]
    errors = recipe.validate(self.smu_manager.control.safety.limits)
    if errors:
        return errors
    from .recipe_pl import validate_pl_camera
    errors.extend(validate_pl_camera(recipe, self.camera_info))
    if not recipe.el_matrix.enabled:
        return errors
    exposure_range = self.camera_info.get("exposure_range_us")
    gain_range = self.camera_info.get("gain_range")
    axes = effective_matrix_capture_axes(recipe)
    if (not axes.exposures_ms or axes.repeat < 1
            or (recipe.el_matrix.exposure_mode == "manual" and not axes.gains_percent)):
        errors.append(tr("measurement.validation.capture_conditions_empty"))
    elif max(axes.exposures_ms) / 1000.0 > recipe.el_matrix.capture_timeout_s:
        errors.append(tr("measurement.validation.timeout_exposure"))
    constrained_range = constrained_exposure_range_us(exposure_range)
    if constrained_range:
        low, high = (float(value) for value in constrained_range)
        if recipe.el_matrix.exposure_mode == "auto":
            from .recipe_ae_stops import native_baseline_range_us
            try:
                native_baseline_range_us(recipe.el_matrix.auto_exposure_stops,
                                  recipe.el_matrix.auto_max_exposure_ms, constrained_range)
            except ValueError:
                errors.append(tr("recipe.validation.auto_stops"))
        if any(not low <= value * 1000.0 <= high for value in axes.exposures_ms):
            errors.append(tr("measurement.validation.exposure_range", low=f"{low / 1000:g}", high=f"{high / 1000:g}"))
    else:
        errors.append(tr("measurement.validation.exposure_capability"))
    if gain_range:
        low, high = int(gain_range[0]), int(gain_range[1])
        if recipe.el_matrix.exposure_mode == "auto":
            from .camera_exposure import SDK_AUTO_EXPOSURE_MAX_GAIN_PERCENT
            high = min(high, SDK_AUTO_EXPOSURE_MAX_GAIN_PERCENT)
        if any(not low <= value <= high for value in axes.gains_percent):
            errors.append(tr("measurement.validation.gain_range", low=low, high=high))
    else:
        errors.append(tr("measurement.validation.gain_capability"))
    return errors


def _measurement_summary(self: Any, plan: ELMatrixPlan) -> str:
    recipe = plan.recipe
    estimate = plan.estimate()
    execution = build_measurement_execution_plan(
        recipe, self.smu_manager.control.safety.limits
    )
    order = " → ".join(step.title for step in execution.steps)
    samples = " / ".join(
        f"{channel.channel}={plan.sample_ids.get(channel.channel, '')}"
        for channel in plan.channels
    )
    if recipe.el_matrix.output_mode == "voltage":
        electrical = tr(
            "measurement.voltage_values",
            values=", ".join(
                format_voltage_number(value) for value in recipe.el_matrix.voltage_v
            ),
        )
    else:
        electrical = tr(
            "measurement.current_density_values",
            values=", ".join(
                f"{value:g}" for value in recipe.el_matrix.current_density_ma_cm2
            ),
        )
    summary = tr(
        "measurement.summary",
        order=order,
        channels=" / ".join(channel.channel for channel in plan.channels),
        channel_count=len(plan.channels),
        samples=samples,
        electrical=electrical,
        gains=(tr("recipe.auto_gain") if recipe.el_matrix.exposure_mode == "auto"
               and recipe.el_matrix.auto_gain_mode == "auto"
               else ", ".join(str(value) for value in plan.gains_percent)),
        exposures=(tr("recipe.auto_exposure") if recipe.el_matrix.exposure_mode == "auto"
                   else ", ".join(f"{value:g}" for value in plan.exposures_ms)),
        repeat=plan.repeat,
        shared_dark=estimate.shared_dark_captures,
        per_channel=estimate.el_per_channel,
        el_total=estimate.total_el_captures,
        total=estimate.overall_captures,
        exposure_time=format_duration(estimate.exposure_time_s),
        total_time=format_duration(estimate.total_time_s),
        output_on_time=format_duration(estimate.output_on_per_setpoint_s),
        finish_time=format_finish_time(estimate.estimated_finish),
    )
    if recipe.el_matrix.enabled and recipe.el_matrix.exposure_mode == "auto":
        summary += "\n" + tr("recipe.ae_stops") + ": " + ", ".join(
            f"{value:+g}" for value in recipe.el_matrix.auto_exposure_stops)
        summary += "\n\n" + tr("recipe.estimate_auto") + "\n" + tr(
            "recipe.estimate_auto_budget", duration=format_duration(estimate.auto_exposure_time_s),
        )
        summary += "\n\n" + tr("recipe.ae_warning")
    if recipe.pl.modes():
        summary += "\n\n" + tr("recipe.pl.summary", channel=recipe.pl.light_channel,
            intensity=recipe.pl.light_intensity, modes=" → ".join(mode.replace("_", "-") for mode, _settings in recipe.pl.modes()),
            count=estimate.total_pl_captures)
    return summary + "\n\n" + tr("recipe.estimate_scope")


def _select_recipe_rois(self: Any, recipe: Recipe) -> dict | None:
    """Own the instruments for polarity-checked EL ROI preparation."""
    control = self.smu_manager.control
    rois = None
    error = None
    locked = False
    old_roi = self.controller.auto_exposure_roi
    state = dict(self.controller.capture_metadata())
    self._measurement_starting = True
    try:
        if control.ownership is SMUOwnership.MANUAL:
            answer = QMessageBox.question(
                self, tr("measurement.manual_smu_active"),
                tr("measurement.manual_smu_active_question", detail=""),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return None
        self.emergency_manager.begin_operator_operation()
        control.prepare_recipe_start(close_manual=True)
        _set_measurement_controls_locked(self, True)
        locked = True
        if hasattr(self, "light_service") and not self._prepare_light_for_measurement("recipe_roi"):
            raise RuntimeError(tr("light.dark_unconfirmed"))
        if not control.confirm_output_off_for_routing():
            raise RuntimeError(tr("preflight.smu_off_unconfirmed"))
        if not self.relay_service.safe_smu_output_channels_off("recipe_roi"):
            raise RuntimeError(tr("recipe.roi_routing_failed"))
        if not self.controller.reset_auto_exposure_roi():
            raise RuntimeError(tr("camera.roi_sdk_verification_failed"))
        rois = run_el_roi_selection(self, recipe)
        if rois is not None and not self.emergency_manager.is_active:
            current = self.controller.capture_metadata()
            rois = validate_channel_rois(
                rois, [channel.channel for channel in recipe.enabled_channels()],
                int(current["ImageWidth"]), int(current["ImageHeight"]),
            )
    except Exception as exc:
        error = str(exc)
    finally:
        try:
            if not self.relay_service.safe_white_light_off("recipe_roi_cleanup"):
                raise RuntimeError(tr("recipe.roi_light_off_failed"))
        except Exception as exc:
            error = "; ".join(filter(None, (error, str(exc))))
            rois = None
        try:
            if self.controller.is_open and not self.emergency_manager.is_active:
                if not self.controller.disable_auto_exposure_for_formal_measurement():
                    raise RuntimeError(tr("camera.roi_sdk_verification_failed"))
                restored = (self.controller.set_auto_exposure_roi(*old_roi)
                            if old_roi is not None else self.controller.reset_auto_exposure_roi())
                if not restored:
                    raise RuntimeError(tr("camera.roi_sdk_verification_failed"))
                # Preview AE is temporary. Return to the pre-dialog manual
                # exposure; formal Recipe steps will own subsequent settings.
                self.controller.restore_exposure_state({**state, "AutoExposureMode": "manual"})
        except Exception as exc:
            error = "; ".join(filter(None, (error, str(exc))))
            rois = None
        try:
            if control.ownership is SMUOwnership.RECIPE:
                if not control.safe_shutdown(SMUOwnership.RECIPE):
                    raise RuntimeError(tr("measurement.safe_shutdown_failed"))
        except Exception as exc:
            error = "; ".join(filter(None, (error, str(exc))))
            rois = None
        finally:
            if hasattr(self, "light_service"):
                self.light_service.set_locked("recipe_roi", False)
            if locked:
                _set_measurement_controls_locked(self, False)
            self._measurement_starting = False
            self._update_white_light_control()
    if error:
        report_error(self, "MEAS-101", context={"operation": "recipe_roi", "actual": error})
    return rois


def begin_el_matrix_measurement(self: Any) -> None:
    from .configuration_recovery import ensure_configuration_ready
    if not ensure_configuration_ready(self):
        return
    if getattr(self, "_preflight_in_progress", False) or getattr(self, "_close_in_progress", False):
        return
    self._preflight_in_progress = True
    try:
        _begin_el_matrix_measurement(self)
    finally:
        self._preflight_in_progress = False


def _wait_for_camera_preflight(self: Any) -> bool:
    from .camera_preflight_wait import wait_for_camera_validation
    emergency = getattr(self, "emergency_manager", None)
    generation = emergency.generation if emergency is not None else None
    def check_active():
        if getattr(self, "_close_in_progress", False) or (emergency is not None and emergency.generation != generation):
            raise SMUInterlockError(tr("measurement.aborted_emergency"))
    try:
        if wait_for_camera_validation(self.controller, check_active=check_active):
            return True
        detail = tr("camera.validation_wait_timeout")
    except Exception as exc:
        detail = str(exc)
    report_error(self, "CAM-202", context={"operation": "camera_validation_wait", "actual": detail})
    return False


def _begin_el_matrix_measurement(self: Any) -> None:
    if getattr(self, "_measurement_starting", False) or getattr(self, "_measurement_thread", None) is not None:
        return
    if self.selected_recipe is not None:
        missing = self.measurement_control_bar.missing_sample_channels()
        if missing:
            report_error(
                self,
                "MEAS-101",
                context={"operation": "preflight", "channel": ", ".join(missing),
                         "actual": tr("preflight.missing_sample_ids", channels=", ".join(missing))},
            )
            return
    errors = _validate_camera_matrix(self)
    if errors:
        report_error(
            self,
            "MEAS-101",
            context={"operation": "camera_matrix_validation", "actual": errors},
        )
        return
    recipe = self.selected_recipe
    if recipe is None:
        return
    output_root = self.measurement_path_edit.text().strip()
    if not output_root:
        report_error(
            self,
            "MEAS-101",
            context={"operation": "output_preflight", "actual": tr("preflight.output_not_selected")},
        )
        return
    resolution_id = recipe.output.resolution_id
    if resolution_id.startswith("sdk:"):
        self.controller.set_resolution(int(resolution_id.split(":", 1)[1]))
    elif resolution_id == "full":
        self.controller.set_resolution(0)
    sample_ids = self.measurement_control_bar.sample_ids()
    plan = ELMatrixPlan(
        recipe,
        sample_ids=sample_ids,
        global_safety=self.smu_manager.control.safety.limits,
    )
    warnings = collect_preflight_warnings(recipe,
        max_recipe_time_s=self.max_recipe_time_s, max_output_time_s=self.max_output_time_s,
        global_safety=self.smu_manager.control.safety.limits)
    answer = QMessageBox.question(
        self,
        tr("measurement.confirm_matrix"),
        _measurement_summary(self, plan) + ("\n\n" + "\n".join(warnings) if warnings else ""),
        QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel,
        QMessageBox.StandardButton.Cancel,
    )
    if answer != QMessageBox.StandardButton.Ok:
        return
    # Formal Recipe capture owns Exposure/Gain. Disable native SDK AE and
    # require an authoritative OFF readback before any camera configuration.
    if not self.controller.disable_auto_exposure_for_formal_measurement():
        report_error(
            self,
            "CAM-202",
            context={
                "operation": "disable_auto_exposure_for_measurement",
                "expected": "SDK auto exposure OFF",
                "actual": "unconfirmed",
            },
        )
        return
    self._active_exposure_mode = ExposureMode.MANUAL
    self._set_exposure_mode_ui(ExposureMode.MANUAL)
    if not _wait_for_camera_preflight(self):
        return
    camera_snapshot = dict(self.controller.capture_metadata())
    exposure_us, gain = self.controller.current_exposure()
    camera_snapshot.update({
        "ExposureCapabilityUs": self.camera_info.get("exposure_range_us"),
        "GainCapability": self.camera_info.get("gain_range"),
        "ExposureReadbackUs": exposure_us,
        "GainReadback": gain,
    })
    selected = self.device_panel.selected_smu()
    smu_metadata = self.smu_manager.connection_metadata(
        selected.visa_address if selected is not None else ""
    )
    relay_mapping = self.relay_service.smu_output_mapping()
    snapshot_recipe = Recipe.from_dict(recipe.to_dict())
    execution_plan = build_measurement_execution_plan(
        snapshot_recipe,
        self.smu_manager.control.safety.limits,
    )
    snapshot = build_el_matrix_snapshot(
        snapshot_recipe,
        execution_order=execution_plan.to_dict()["steps"],
        camera=camera_snapshot,
        smu=smu_metadata,
        relay_mapping=relay_mapping,
        polarity_settings=self.polarity_settings_store.settings,
        sample_ids=sample_ids,
        global_safety=self.smu_manager.control.safety.limits,
        output_directory=output_root,
    )
    frozen_recipe = Recipe.from_dict(
        snapshot_payload(snapshot)["recipe"]["complete_snapshot"]
    )
    current_camera = dict(self.controller.capture_metadata())
    current_camera.update({
        "exposure_range_us": self.camera_info.get("exposure_range_us"),
        "gain_range": self.camera_info.get("gain_range"),
    })
    preflight = collect_preflight_errors(
        frozen_recipe,
        smu_metadata=smu_metadata,
        smu_output_confirmed_off=self.smu_manager.control.confirm_output_off_for_routing(),
        relay_connected=self.relay_controller.connected,
        relay_settings=self.relay_settings_store.settings,
        camera_connected=self.controller.is_open,
        camera_snapshot=camera_snapshot,
        current_camera=current_camera,
        output_root=output_root,
        sample_ids=sample_ids,
        global_safety=self.smu_manager.control.safety.limits,
        light_metadata=(self.light_service.metadata_fields()["GSP4H"] if hasattr(self, "light_service") else None),
    )
    if preflight:
        report_error(
            self,
            "MEAS-101",
            context={"operation": "el_matrix_preflight", "actual": preflight,
                     "resource": output_root, "recipe": recipe.name},
        )
        return
    if frozen_recipe.el_matrix.enabled or frozen_recipe.pl.modes():
        channel_rois = _select_recipe_rois(self, frozen_recipe)
        if channel_rois is None:
            return
        roi_warnings = channel_roi_warnings(channel_rois)
        if roi_warnings and QMessageBox.question(self, tr("errors.severity.warning"), "\n".join(roi_warnings),
                QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Ok:
            return
        camera_snapshot["ChannelROIs"] = channel_rois
        camera_snapshot["ROISelection"] = getattr(self, "_recipe_roi_preparation", {})
    # Rebuild the immutable snapshot so selected source geometry is covered by
    # its hash and cannot change while a measurement is running.
    snapshot = build_el_matrix_snapshot(
        snapshot_recipe, execution_order=execution_plan.to_dict()["steps"],
        camera=camera_snapshot, smu=smu_metadata, relay_mapping=relay_mapping,
        polarity_settings=self.polarity_settings_store.settings, sample_ids=sample_ids,
        global_safety=self.smu_manager.control.safety.limits, output_directory=output_root,
    )
    # Recheck readiness after the interactive wait; selection can last minutes.
    if not _wait_for_camera_preflight(self):
        return
    current_camera = dict(self.controller.capture_metadata())
    current_camera.update({
        "exposure_range_us": self.camera_info.get("exposure_range_us"),
        "gain_range": self.camera_info.get("gain_range"),
    })
    preflight = collect_preflight_errors(
        frozen_recipe, smu_metadata=self.smu_manager.connection_metadata(
            selected.visa_address if selected is not None else ""),
        smu_output_confirmed_off=self.smu_manager.control.confirm_output_off_for_routing(),
        relay_connected=self.relay_controller.connected,
        relay_settings=self.relay_settings_store.settings, camera_connected=self.controller.is_open,
        camera_snapshot=camera_snapshot, current_camera=current_camera, output_root=output_root,
        sample_ids=sample_ids,
        global_safety=self.smu_manager.control.safety.limits,
        light_metadata=(self.light_service.metadata_fields()["GSP4H"] if hasattr(self, "light_service") else None),
    )
    if preflight:
        report_error(self, "MEAS-101", context={"operation": "post_roi_preflight", "actual": preflight,
                                              "resource": output_root, "recipe": recipe.name})
        return
    bridge = getattr(self, "_camera_capture_bridge", None)
    if bridge is None:
        bridge = CameraCaptureBridge(self.controller, self)
        self._camera_capture_bridge = bridge
    polarity_snapshot = snapshot_payload(snapshot)["polarity"]["system_settings"]["settings"]
    hardware = ELMatrixHardwareAdapter(
        self.smu_manager.control,
        self.relay_service,
        bridge,
        PolarityMeasurementSettings.from_dict(polarity_snapshot),
        light_service=getattr(self, "light_service", None),
    )
    prepared_polarities = snapshot_payload(snapshot).get("camera", {}).get("ROISelection", {}).get("polarity", {})
    from .polarity_measurement import PolarityWiringSession
    try:
        hardware.wiring_session = PolarityWiringSession.from_prepared_results(prepared_polarities.values())
    except (ValueError, TypeError, KeyError) as exc:
        report_error(self, "MEAS-101", context={"operation": "prepared_polarity_validation", "actual": str(exc)})
        return
    dialog = MeasurementProgressDialog(recipe.name, self)
    dialog.stop_requested.connect(self.stop_background_measurement)
    dialog.retry_pixel_csv_requested.connect(self.retry_pixel_csv_postprocess)
    self._measurement_progress_dialog = dialog
    dark_iv_dialog = getattr(self, "_dark_iv_progress_dialog", None)
    if dark_iv_dialog is not None:
        dark_iv_dialog.reset()
        dark_iv_dialog.hide()
    elif recipe.dark_iv.enabled:
        self._dark_iv_progress_dialog = DarkIVChartDialog(self)
    dialog.show()
    def run(progress: Any, cancelled: Any) -> object:
        runner = ELMatrixRunner(
            recipe,
            hardware,
            output_root,
            report_progress=progress,
            is_cancel_requested=cancelled,
            measurement_snapshot=snapshot,
            sample_ids=sample_ids,
            global_safety=self.smu_manager.control.safety.limits,
            max_recipe_time_s=self.max_recipe_time_s,
            max_output_time_s=self.max_output_time_s,
            prepared_polarity_results=prepared_polarities,
        )
        result = runner.run()
        if not verified_safe_shutdown(result.get("safe_shutdown")):
            raise RuntimeError("Pixel CSV blocked: safe shutdown was not fully verified")
        if frozen_recipe.output.export_pixel_csv:
            progress(PixelCSVProgress(
                current=0,
                total=0,
                percent=0.0,
                remaining_time_s=0.0,
                estimated_finish=None,
                message=tr("progress.pixel_csv_starting"),
            ))
            try:
                result["postprocess"] = PixelCSVPostprocessor(
                    result["output_directory"], result["safe_shutdown"]
                ).run(progress)
            except PixelCSVPostprocessError as exc:
                status_path = Path(result["output_directory"]) / "postprocess_status.json"
                status = {"status": "failed", "error": str(exc)}
                if status_path.is_file():
                    try:
                        status = json.loads(status_path.read_text(encoding="utf-8"))
                    except (OSError, ValueError):
                        pass
                status["error"] = str(exc)
                result["postprocess"] = status
        else:
            result["postprocess"] = {"status": "not_requested", "total_files": 0}
        return result

    self._recipe_rois_active = True
    if not start_background_measurement(self, run):
        self._recipe_rois_active = False
        dialog.set_stopped()
        dialog.close()


def retry_pixel_csv_postprocess(self: Any) -> None:
    context = getattr(self, "_pixel_csv_retry_context", None)
    if not context or self._measurement_thread is not None:
        return
    output_directory = context.get("output_directory")
    shutdown = context.get("safe_shutdown")
    if not output_directory or not verified_safe_shutdown(shutdown):
        self.status_message.setText(tr("progress.pixel_csv_retry_requires_safe_shutdown"))
        return
    dialog = getattr(self, "_measurement_progress_dialog", None)
    if dialog is not None:
        dialog.set_hardware_complete_starting_postprocess()
        dialog.show()

    def run(progress: Any, _cancelled: Any) -> object:
        result = dict(context.get("base_result", {}))
        try:
            result["postprocess"] = PixelCSVPostprocessor(
                output_directory, shutdown
            ).run(progress)
        except PixelCSVPostprocessError as exc:
            status_path = Path(output_directory) / "postprocess_status.json"
            status = {"status": "failed", "error": str(exc)}
            if status_path.is_file():
                try:
                    status = json.loads(status_path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    pass
            status["error"] = str(exc)
            result["postprocess"] = status
        result["hardware_measurement_completed"] = True
        result["safe_shutdown"] = dict(shutdown)
        result["output_directory"] = str(output_directory)
        return result

    start_background_measurement(self, run, acquire_recipe_ownership=False)


def _clear_measurement_worker(self: Any) -> None:
    self._measurement_worker = None
    self._measurement_thread = None
    self._measurement_hardware_active = False
    if hasattr(self, "light_service"):
        self.light_service.set_locked("recipe", False)
    if getattr(self, "_recipe_rois_active", False):
        self._recipe_rois_active = False
        if self.controller.is_open and not self.emergency_manager.is_active:
            roi = getattr(self, "_live_view_dn_roi", None)
            if roi is None:
                self.controller.reset_auto_exposure_roi()
            else:
                selection = getattr(getattr(self, "image_view", None), "pixel_selection", None)
                if (selection is not None and selection.source_bounds == roi
                        and not selection.is_source_rectangle):
                    self.controller.set_display_auto_exposure_roi(selection)
                else:
                    self.controller.set_auto_exposure_roi(*roi)
    self.stop_measurement_button.setEnabled(False)
    _set_measurement_controls_locked(self, False)
    self._update_measurement_controls()


def attach_measurement_handlers(cls: type[Any]) -> None:
    for function in (
        start_background_measurement,
        _set_measurement_controls_locked,
        _best_effort_routing_off,
        _effective_capture_counts,
        stop_background_measurement,
        emergency_stop_measurement,
        _cancel_measurement_for_emergency,
        _stop_camera_for_emergency,
        _on_measurement_progress,
        _on_measurement_finished,
        _on_measurement_cancelled,
        _on_measurement_failed,
        retry_pixel_csv_postprocess,
        _clear_measurement_worker,
        _validate_camera_matrix,
        _measurement_summary,
        begin_el_matrix_measurement,
    ):
        setattr(cls, function.__name__, function)
