from __future__ import annotations

"""Safety-authoritative multi-channel EL Matrix measurement runner."""

import json
import logging
import traceback
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from pathlib import Path
from time import monotonic, sleep
from typing import Any, Callable, Mapping, Protocol
from uuid import uuid4

import numpy as np
from PySide6.QtGui import QImage
from core.i18n import tr

from .el_matrix_plan import ELMatrixPlan, MatrixCapture
from .measurement_output import (
    append_manifest,
    capture_timestamp,
    sanitize_filename,
    save_matrix_capture,
    sha256_file,
)
from .recipe_roi import crop_channel_frame, validate_channel_rois
from .recipe_pl_runner import PLRunnerMixin
from .measurement_execution_plan import build_measurement_execution_plan
from .measurement_snapshot import (
    build_el_matrix_snapshot,
    save_el_matrix_snapshot,
    snapshot_payload,
    bind_run_directory,
)
from .output_atomic import atomic_csv, atomic_json, append_point_csv
from .recipe_store import ChannelRecipe, Recipe
from .numeric import format_voltage_number
from .dark_iv_chart import save_dark_iv_plot_png
from .camera_sdk_diagnostics import exception_hresult


LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class CapturedFrame:
    image: QImage
    timestamp: datetime
    camera_temperature_c: float | None = None
    camera_metadata: dict[str, Any] = field(default_factory=dict)
    scientific_image: Any | None = None


@dataclass(frozen=True)
class MatrixRuntimeProgress:
    phase: str
    current: int
    total: int
    message: str = ""
    channel: str = ""
    sample_id: str = ""
    channel_index: int = 0
    channel_total: int = 0
    output_mode: str | None = None
    current_density_ma_cm2: float | None = None
    commanded_voltage_v: float | None = None
    gain_percent: int | None = None
    exposure_ms: float | None = None
    repeat_index: int = 0
    repeat_total: int = 0
    channel_completed: int = 0
    channel_capture_total: int = 0
    remaining_captures: int = 0
    remaining_time_s: float = 0.0
    estimated_finish: datetime | None = None
    estimate_mode: str = "matrix"
    remaining_ae_conditions: int = 0


@dataclass(frozen=True)
class DarkIVPointProgress:
    channel: str
    sample_id: str
    current: int
    total: int
    row: Mapping[str, Any]


@dataclass(frozen=True)
class DarkIVScanCompleted:
    channel: str
    sample_id: str
    total: int
    png_path: str


class ELMatrixHardware(Protocol):
    def set_channel_roi(self, roi: tuple[int, int, int, int], check_cancel: Callable[[], None]) -> None: ...
    def prepare_shared_dark(self) -> None: ...
    def route_channel(self, logical_channel: str, check_cancel: Callable[[], None]) -> None: ...
    def run_polarity(self, channel: ChannelRecipe, check_cancel: Callable[[], None]) -> dict[str, Any]: ...
    def apply_polarity_factor(self, factor: int) -> None: ...
    def prepare_channel_dark(self) -> None: ...
    def run_dark_iv(
        self,
        settings: Any,
        check_cancel: Callable[[], None],
        report_point: Callable[[Mapping[str, Any]], None],
    ) -> list[dict[str, Any]]: ...
    def set_current(self, current_a: float, voltage_compliance_v: float) -> float: ...
    def set_voltage(self, voltage_v: float, current_compliance_ma: float) -> float: ...
    def readback(self) -> Any: ...
    def capture(self, exposure_ms: float, gain_percent: int, timeout_s: float,
                check_cancel: Callable[[], None]) -> CapturedFrame: ...
    def auto_exposure(self, settings: Any, check_cancel: Callable[[], None]) -> dict[str, Any]: ...
    def output_off(self) -> None: ...
    def clear_routing(self) -> None: ...
    def safe_shutdown(self) -> Mapping[str, bool]: ...


def interruptible_wait(seconds: float, check_cancel: Callable[[], None]) -> None:
    deadline = monotonic() + max(0.0, seconds)
    while True:
        check_cancel()
        remaining = deadline - monotonic()
        if remaining <= 0:
            return
        sleep(min(0.05, remaining))


class _RuntimeETA:
    def __init__(self, plan: ELMatrixPlan, *, clock: Callable[[], float] | None = None) -> None:
        self.plan = plan
        self.clock = clock or monotonic
        self.active_started: float | None = None
        self.active_budget_s = 0.0
        self.remaining_exposure_s = sum(plan.exposure_sequence_after(0))
        self.remaining_captures = plan.estimate().overall_captures
        self.observed_overhead_s = plan.matrix.estimated_capture_overhead_s
        self.samples = 0
        self.remaining_fixed_s = max(
            0.0, plan.estimate().total_time_s - self.remaining_exposure_s
            - self.remaining_captures * self.observed_overhead_s,
        )
        self.unresolved_conditions = len(plan.unresolved_auto) if plan.mixed else plan.auto_unresolved_conditions
        self._dark_count = plan.capture_counts()["shared_dark"]
        self._condition_bound_s = sum(plan.exposures_ms) / 1000.0
        self._dark_exposure_s = (self._dark_count * self._condition_bound_s / len(plan.exposures_ms)
                                 if plan.exposures_ms and plan.matrix.exposure_mode == "auto" else 0.0)
        if plan.mixed:
            self._dark_exposure_s = self._mixed_dark_budget()

    def _mixed_dark_budget(self) -> float:
        from .recipe_ae_stops import upper_exposures_ms
        if not self.plan.matrix.dark_frame_enabled:
            return 0.0
        return (sum(exposure / 1000 * repeat for (_gain, exposure), repeat in self.plan.resolved_dark_profiles.items())
                + sum(sum(upper_exposures_ms(settings.auto_exposure_stops, settings.auto_max_exposure_ms))
                      / 1000 * settings.repeat for settings in self.plan.unresolved_auto))

    @property
    def estimate_mode(self) -> str:
        if not self.plan.mixed and self.plan.matrix.exposure_mode != "auto":
            return "matrix"
        return "auto_upper_bound" if self.unresolved_conditions else "auto_resolved"

    def begin_fixed(self, seconds: float) -> None:
        self.active_started = self.clock()
        self.active_budget_s = max(0.0, seconds)

    def finish_fixed(self) -> None:
        self.consume_fixed(self.active_budget_s)
        self.active_started = None
        self.active_budget_s = 0.0

    def begin_capture(self, exposure_s: float) -> None:
        self.begin_fixed(exposure_s + self.observed_overhead_s)

    def resolve_auto_exposure(self, exposure_s: float,
                              profiles: Mapping[tuple[int, float], Any], settings: Any = None) -> None:
        """Replace this condition's EL/Dark bounds as soon as AE resolves."""
        if self.plan.mixed:
            from .recipe_ae_stops import upper_exposures_ms
            settings = settings or self.plan.matrix
            maximum_s = sum(upper_exposures_ms(settings.auto_exposure_stops, settings.auto_max_exposure_ms)) / 1000
            self.plan.resolve_condition(settings, profiles)
            self.unresolved_conditions = len(self.plan.unresolved_auto)
            dark_count = self.plan.capture_counts()["shared_dark"]
            dark_exposure_s = self._mixed_dark_budget()
            self.remaining_captures += dark_count - self._dark_count
            self.remaining_exposure_s = max(0.0, self.remaining_exposure_s
                + dark_exposure_s - self._dark_exposure_s - settings.repeat * (maximum_s - exposure_s))
            self._dark_count, self._dark_exposure_s = dark_count, dark_exposure_s
            return
        self.unresolved_conditions = max(0, self.unresolved_conditions - 1)
        self.plan.auto_dark_profiles = tuple(profiles)
        self.plan.auto_unresolved_conditions = self.unresolved_conditions
        maximum_s = self._condition_bound_s
        dark_count = dark_exposure_s = 0
        if self.plan.matrix.dark_frame_enabled:
            dark_count = (self.unresolved_conditions * len(self.plan.exposures_ms)
                          + len(profiles)) * self.plan.repeat
            dark_exposure_s = self.plan.repeat * (
                self.unresolved_conditions * maximum_s
                + sum(exposure / 1000.0 for _gain, exposure in profiles)
            )
        self.remaining_captures += dark_count - self._dark_count
        self.remaining_exposure_s = max(0.0,
            self.remaining_exposure_s + dark_exposure_s - self._dark_exposure_s
            - self.plan.repeat * (maximum_s - exposure_s))
        self._dark_count, self._dark_exposure_s = dark_count, dark_exposure_s

    def complete_capture(self, exposure_s: float, elapsed_s: float) -> None:
        self.active_started = None
        self.active_budget_s = 0.0
        overhead = max(0.0, elapsed_s - exposure_s)
        self.samples += 1
        alpha = 1.0 / min(self.samples, 20)
        self.observed_overhead_s += alpha * (overhead - self.observed_overhead_s)
        self.remaining_exposure_s = max(0.0, self.remaining_exposure_s - exposure_s)
        self.remaining_captures = max(0, self.remaining_captures - 1)

    def consume_fixed(self, seconds: float) -> None:
        self.remaining_fixed_s = max(0.0, self.remaining_fixed_s - max(0.0, seconds))

    def remaining_s(self) -> float:
        active_elapsed_s = (max(0.0, self.clock() - self.active_started)
                            if self.active_started is not None else 0.0)
        return max(0.0, (
            self.remaining_exposure_s
            + self.remaining_captures * self.observed_overhead_s
            + self.remaining_fixed_s
        ) - min(active_elapsed_s, self.active_budget_s))


def _execution_order(recipe: Recipe) -> list[dict[str, Any]]:
    return build_measurement_execution_plan(recipe).to_dict()["steps"]


class ELMatrixRunner(PLRunnerMixin):
    def __init__(
        self,
        recipe: Recipe,
        hardware: ELMatrixHardware,
        output_root: str | Path,
        *,
        report_progress: Callable[[MatrixRuntimeProgress], None],
        is_cancel_requested: Callable[[], bool],
        report_frame: Callable[[QImage], None] | None = None,
        now: Callable[[], datetime] = lambda: datetime.now().astimezone(),
        measurement_snapshot: Mapping[str, Any] | None = None,
        sample_ids: Mapping[str, str] | None = None,
        global_safety: Any | None = None,
        max_recipe_time_s: float = 1800.0,
        max_output_time_s: float = 600.0,
        prepared_polarity_results: Mapping[str, Any] | None = None,
    ) -> None:
        supplied_sample_ids = dict(sample_ids or {})
        extra_channels = set(supplied_sample_ids) - {channel.channel for channel in recipe.enabled_channels()}
        if extra_channels:
            raise ValueError(f"Sample IDs contain disabled or unknown channels: {sorted(extra_channels)}")
        self.sample_ids = {
            channel.channel: supplied_sample_ids.get(channel.channel)
            or channel.channel
            for channel in recipe.enabled_channels()
        }
        self.global_safety = global_safety
        self.max_recipe_time_s = float(max_recipe_time_s)
        self.max_output_time_s = float(max_output_time_s)
        self._prepared_polarities = dict(prepared_polarity_results or {})
        if measurement_snapshot is None:
            isolated = Recipe.from_dict(recipe.to_dict())
            measurement_snapshot = build_el_matrix_snapshot(
                isolated,
                execution_order=_execution_order(isolated),
                camera={}, smu={}, relay_mapping={}, polarity_settings={},
                sample_ids=self.sample_ids,
                global_safety=global_safety,
            )
        else:
            isolated = Recipe.from_dict(
                snapshot_payload(measurement_snapshot)["recipe"]["complete_snapshot"]
            )
            frozen_samples = {item["channel"]: item["sample_id"]
                              for item in measurement_snapshot["channels"]}
            if sample_ids is None:
                self.sample_ids = frozen_samples
            elif self.sample_ids != frozen_samples:
                raise ValueError("Sample IDs do not match the measurement snapshot")
        self.snapshot = measurement_snapshot
        self.recipe = isolated
        camera = snapshot_payload(self.snapshot).get("camera", {})
        self.channel_rois = None
        if "ChannelROIs" in camera:
            self.channel_rois = validate_channel_rois(
                camera["ChannelROIs"], [item.channel for item in isolated.enabled_channels()],
                int(camera["ImageWidth"]), int(camera["ImageHeight"]),
            )
        self._roi_source_size = (camera.get("ImageWidth"), camera.get("ImageHeight"))
        self.plan = ELMatrixPlan(
            isolated,
            sample_ids=self.sample_ids,
            global_safety=global_safety,
        )
        self.execution_plan = build_measurement_execution_plan(
            isolated,
            global_safety,
        )
        frozen_order = snapshot_payload(self.snapshot).get("execution_order", [])
        if frozen_order != self.execution_plan.to_dict()["steps"]:
            raise ValueError(
                "Measurement snapshot execution order does not match the runtime plan"
            )
        self.hardware = hardware
        self.output_root = Path(output_root)
        self.report_progress = report_progress
        self.is_cancel_requested = is_cancel_requested
        self.report_frame = report_frame or (lambda _frame: None)
        self.now = now
        self.run_id = self.now().strftime("%Y%m%d_%H%M%S") + "_" + uuid4().hex[:8]
        self.run_directory = self.output_root / self.run_id
        self.snapshot = bind_run_directory(self.snapshot, self.run_directory)
        self._completed = 0
        self._eta = _RuntimeETA(self.plan)
        self._polarity: dict[str, dict[str, Any]] = {}
        self._run_started = 0.0
        self._output_started: float | None = None
        self._last_progress: MatrixRuntimeProgress | None = None
        self._last_progress_at = monotonic()
        self._dark_completed: dict[tuple[int, float], int] = {}
        self._auto_dark_profiles: dict[tuple[int, float], dict[str, Any]] = {}
        self._active_ae_metadata: dict[str, Any] = {}
        self._active_capture_settings = self.plan.matrix
        self._excitation_history: list[dict[str, Any]] = []
        self._dark_sources_logged: set[str] = set()

    def _record_excitation(self, event: str, channel: str = "", **details) -> None:
        self._excitation_history.append({"event": event, "channel": channel,
                                        "timestamp": self.now().isoformat(), **details})

    def check_cancel(self) -> None:
        if self.is_cancel_requested():
            from .measurement_worker import MeasurementCancelled
            raise MeasurementCancelled()
        if self._run_started and monotonic() - self._run_started > self.max_recipe_time_s:
            raise RuntimeError("Runtime watchdog: max_recipe_time_s exceeded")
        if (
            self._output_started is not None
            and monotonic() - self._output_started > self.max_output_time_s
        ):
            raise RuntimeError(
                "Runtime watchdog: max_output_time_s exceeded for electrical setpoint"
            )
        if self._last_progress is not None and monotonic() - self._last_progress_at >= 1.0:
            remaining, finish = self._progress_time()
            self._report_runtime_progress(replace(
                self._last_progress, remaining_time_s=remaining, estimated_finish=finish,
            ))

    def run(self) -> dict[str, Any]:
        self._run_started = monotonic()
        result: dict[str, Any] | None = None
        failure = None
        try:
            self.run_directory.mkdir(parents=True, exist_ok=False)
            save_el_matrix_snapshot(
                self.run_directory / "measurement_snapshot.json", self.snapshot
            )
            if "polarity" in self.execution_plan.keys:
                self._run_all_polarities()
            else:
                self._configure_recipe_polarity()
            if self.plan.matrix.dark_frame_enabled and self.plan.resolved_dark_profiles:
                self._ensure_dark_profiles(self.plan.resolved_dark_profiles, self.plan.repeat,
                                           source_mode="EL", channel=None)
            for channel_index, channel in enumerate(self.plan.channels, start=1):
                self._run_channel(channel, channel_index)
            self.check_cancel()
            final_manifest = self._write_final_files_manifest()
            result = {
                "run_id": self.run_id,
                "output_directory": str(self.run_directory),
                "captures": self._completed,
                "snapshot_sha256": self.snapshot["snapshot_sha256"],
                "final_manifest": str(final_manifest),
                "completed_at": self.now().isoformat(timespec="seconds"),
            }
        except Exception as exc:
            failure = exc
            from .measurement_worker import MeasurementCancelled
            if not isinstance(exc, MeasurementCancelled):
                self._record_failure(exc)
            raise
        finally:
            self._output_started = None
            try:
                shutdown_result = self.hardware.safe_shutdown()
            except Exception as cleanup:
                self._record_failure(failure or cleanup, cleanup=cleanup)
                if failure is not None:
                    raise RuntimeError(f"{failure}; Safe shutdown failed: {cleanup}") from failure
                raise
            finally:
                if self.run_directory.is_dir():
                    try:
                        self._write_final_files_manifest()
                    except Exception:
                        LOG.exception("Could not update final file inventory after shutdown")
                        if failure is None:
                            raise
        normalized = dict(shutdown_result)
        required = (
            "smu_output_off", "routing_off", "white_light_off",
            "ownership_released", "ok",
        )
        if (not all(normalized.get(name) is True for name in required)
                or normalized.get("gsp4h_light_off", True) is not True):
            raise RuntimeError("Safe shutdown did not satisfy every post-processing gate")
        if result is None:
            raise RuntimeError("Hardware measurement ended without a result")
        result["hardware_measurement_completed"] = True
        result["safe_shutdown"] = normalized
        return result

    def _record_failure(self, error: Exception, *, cleanup: Exception | None = None) -> None:
        progress = self._last_progress
        code = exception_hresult(error)
        payload = {
            "run_id": self.run_id,
            "phase": getattr(progress, "phase", "Initialization"),
            "channel": getattr(progress, "channel", ""),
            "sample_id": getattr(progress, "sample_id", ""),
            "completed_captures": self._completed,
            "error_type": type(error).__name__,
            "error": str(error),
            "hresult": f"0x{code:08X}" if code is not None else None,
            "traceback": "".join(traceback.format_exception(type(error), error, error.__traceback__)),
        }
        if cleanup is not None:
            payload["safe_shutdown_error"] = str(cleanup)
        LOG.error("MEASUREMENT_FAILED %s", payload,
                  exc_info=(type(error), error, error.__traceback__))
        try:
            (self.run_directory / "measurement_failure.json").write_text(
                json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            LOG.exception("Could not save measurement failure diagnostics")

    def _route(self, channel: ChannelRecipe, channel_index: int, phase: str) -> None:
        self.check_cancel()
        self._phase(phase, f"Routing {channel.channel}", channel, channel_index)
        self.hardware.output_off()
        self.hardware.clear_routing()
        self._eta.begin_fixed(self.plan.matrix.estimated_routing_transition_s)
        self.hardware.route_channel(channel.channel, self.check_cancel)
        self._eta.finish_fixed()

    def _run_all_polarities(self) -> None:
        for index, channel in enumerate(self.plan.channels, start=1):
            self._route(channel, index, "Polarity Routing")
            self._phase("Polarity Check", channel.channel, channel, index)
            self._record_excitation("polarity_white_light", channel.channel,
                                    prepared=channel.channel in self._prepared_polarities)
            self._eta.begin_fixed(self.plan.matrix.estimated_polarity_duration_s)
            result = (self._prepared_polarities.get(channel.channel)
                      or self.hardware.run_polarity(channel, self.check_cancel))
            factor = result.get("polarity_factor")
            if result.get("polarity_check_status") != "COMPLETED" or factor not in (-1, 1):
                raise RuntimeError(f"{channel.channel} polarity could not be reliably determined")
            self._polarity[channel.channel] = dict(result)
            self._save_polarity(channel, result)
            self._eta.finish_fixed()
        self.hardware.output_off()
        self.hardware.clear_routing()

    def _configure_recipe_polarity(self) -> None:
        factor = 1 if self.recipe.geometry.forward_polarity == "positive" else -1
        for channel in self.plan.channels:
            self._polarity[channel.channel] = {
                "polarity_check_status": "CONFIGURED",
                "polarity_result": self.recipe.geometry.forward_polarity,
                "polarity_factor": factor,
                "polarity_timestamp": None,
            }

    def _save_polarity(self, channel: ChannelRecipe, result: Mapping[str, Any]) -> None:
        sample_id = self.sample_ids[channel.channel]
        folder = self.run_directory / f"{channel.channel}_{sanitize_filename(sample_id)}"
        folder.mkdir(parents=True, exist_ok=True)
        payload = dict(result)
        payload.update({
            "Channel": channel.channel,
            "SampleID": sample_id,
            "DeviceAreaCm2": channel.area_cm2,
            "SnapshotSha256": self.snapshot["snapshot_sha256"],
        })
        (folder / "polarity.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def _ensure_dark_profiles(self, profiles, repeats, *, source_mode, channel) -> bool:
        if not self.plan.matrix.dark_frame_enabled:
            return False
        profiles = tuple(profiles)
        self.plan.register_dark_profiles(profiles, repeats)
        for gain, exposure in profiles:
            source_row = {
                "Gain": gain, "ExposureMs": exposure, "RequiredRepeats": repeats,
                "SourceMeasurementType": source_mode,
                "Channel": "ALL" if channel is None else channel.channel,
                "ExposureMode": getattr(self._active_capture_settings, "exposure_mode", "auto"),
                "AutoExposure": self._auto_dark_profiles.get((gain, exposure), {}),
            }
            source_key = json.dumps(source_row, sort_keys=True, ensure_ascii=False)
            if source_key not in self._dark_sources_logged:
                append_manifest(self.run_directory / "dark_profile_sources.csv", source_row)
                self._dark_sources_logged.add(source_key)
        missing = {profile: repeats for profile in profiles
                   if self._dark_completed.get(profile, 0) < repeats}
        if not missing:
            if channel is not None:
                restore = self.plan.matrix.estimated_routing_transition_s + (
                    self.recipe.pl.light_stabilization_s + self.recipe.pl.circuit_stabilization_s
                    if source_mode.startswith("PL_") else self.plan.matrix.stabilization_ms / 1000)
                self._eta.consume_fixed(self.plan.matrix.estimated_shared_dark_overhead_s
                                        + self.plan.matrix.shared_dark_stabilization_s + restore)
            return False
        self.check_cancel()
        self._output_started = None
        if source_mode.startswith("PL_"):
            self.hardware.stop_pl_light()
        self._eta.begin_fixed(self.plan.matrix.estimated_shared_dark_overhead_s
                              + self.plan.matrix.shared_dark_stabilization_s)
        self.hardware.prepare_shared_dark()
        self._record_excitation("all_excitation_removed_for_shared_dark",
                                "" if channel is None else channel.channel,
                                source_mode=source_mode)
        self.check_cancel()
        self._phase("Dark Stabilization", "Verified all excitation OFF; waiting before Shared Dark")
        interruptible_wait(self.plan.matrix.shared_dark_stabilization_s, self.check_cancel)
        self._eta.finish_fixed()
        self._run_shared_dark_once(missing)
        return True

    def _run_shared_dark_once(self, profiles) -> None:
        self._phase("Shared Dark", "Verified SMU, white light and routing OFF")
        applicable = [channel.channel for channel in self.plan.channels]
        dark_total = self.plan.estimate().shared_dark_captures
        dark_index = 0
        dark_total = sum(profiles.values())
        for (gain, exposure), repeats in profiles.items():
            for repeat_index in range(self._dark_completed.get((gain, exposure), 0) + 1, repeats + 1):
                dark_index += 1
                capture = MatrixCapture(
                    measurement_type="DARK",
                    channel="SHARED",
                    sample_id=", ".join(applicable),
                    area_cm2=None,
                    output_mode=None,
                    current_density_ma_cm2=None,
                    commanded_voltage_v=None,
                    commanded_physical_current_a=None,
                    commanded_physical_voltage_v=None,
                    gain_percent=gain,
                    exposure_ms=exposure,
                    repeat_index=repeat_index,
                    repeat_total=repeats,
                    channel_capture_index=dark_index,
                    channel_capture_total=dark_total,
                    overall_index=self._completed + 1,
                    overall_total=self.plan.estimate().overall_captures,
                )
                self._capture_and_save(capture, None, applicable)
                self._dark_completed[(gain, exposure)] = repeat_index

    def _run_channel(self, channel: ChannelRecipe, channel_index: int) -> None:
        if self.channel_rois is not None:
            self.check_cancel()
            self._phase("Channel ROI", channel.channel, channel, channel_index)
            self.hardware.set_channel_roi(self.channel_rois[channel.channel], self.check_cancel)
        self._route(channel, channel_index, "Channel Switching")
        polarity = self._polarity[channel.channel]
        self.hardware.apply_polarity_factor(int(polarity["polarity_factor"]))
        if self.recipe.dark_iv.enabled:
            self.hardware.prepare_channel_dark()
            self._phase("Dark Stabilization", channel.channel, channel, channel_index)
            self._eta.begin_fixed(self.recipe.dark_iv.dark_stabilization_s)
            interruptible_wait(self.recipe.dark_iv.dark_stabilization_s, self.check_cancel)
            self._eta.finish_fixed()
            self._eta.begin_fixed(max(0.0, self.recipe.dark_iv_estimated_time_s()
                                     - self.recipe.dark_iv.dark_stabilization_s))
            self._phase("Dark I-V", channel.channel, channel, channel_index)
            self._output_started = monotonic()
            repeat_total = max(1, int(self.recipe.dark_iv.repeat_count))
            point_total = self.recipe.dark_iv_point_count()
            points_per_repeat = max(1, point_total // repeat_total)

            def report_dark_iv_point(row: Mapping[str, Any]) -> None:
                sample = sanitize_filename(self.sample_ids[channel.channel])
                append_point_csv(self.run_directory / f"{channel.channel}_{sample}" / "DARK_IV" / "dark_iv.csv", dict(row))
                repeat_index = int(row.get("Repeat", 1))
                point_index = int(row.get("PointIndex", 1))
                current = (repeat_index - 1) * points_per_repeat + point_index
                self.report_progress(DarkIVPointProgress(
                    channel=channel.channel,
                    sample_id=self.sample_ids[channel.channel],
                    current=min(current, point_total),
                    total=point_total,
                    row=dict(row),
                ))

            try:
                rows = self.hardware.run_dark_iv(
                    self.recipe.dark_iv,
                    self.check_cancel,
                    report_dark_iv_point,
                )
            finally:
                self._output_started = None
            self._eta.finish_fixed()
            self._phase("Dark I-V Save", channel.channel, channel, channel_index)
            png_path = self._save_dark_iv(channel, rows)
            self.report_progress(DarkIVScanCompleted(
                channel=channel.channel,
                sample_id=self.sample_ids[channel.channel],
                total=len(rows),
                png_path=str(png_path),
            ))
            self.hardware.output_off()

        channel_capture_total = self.plan.estimate().el_per_channel + self.plan.pl_per_channel
        channel_completed = 0
        failure = None
        try:
            for setpoint in self.plan.electrical_setpoints:
                self.check_cancel()
                self._phase("EL Preparation", f"{channel.channel} — {setpoint}", channel, channel_index)
                self._record_excitation("EL_bias", channel.channel, setpoint=setpoint,
                                        output_mode=self.plan.matrix.output_mode)
                if self.plan.matrix.output_mode == "voltage":
                    density = None
                    voltage = float(setpoint)
                    physical_current_a = None
                    physical_voltage_v = float(self.hardware.set_voltage(
                        voltage,
                        self.plan.matrix.current_compliance_ma,
                    ))
                    condition = f"V={format_voltage_number(voltage)} V"
                else:
                    density = float(setpoint)
                    voltage = None
                    physical_voltage_v = None
                    current_ma = self.recipe.matrix_source_current_ma(channel, density)
                    physical_current_a = float(self.hardware.set_current(
                        current_ma / 1000.0,
                        self.plan.matrix.voltage_compliance_v,
                    ))
                    condition = f"J={density:g} mA/cm²"
                self._output_started = monotonic()
                self._eta.begin_fixed(self.plan.matrix.stabilization_ms / 1000.0)
                self._phase(
                    "Output Stabilization",
                    f"{channel.channel} — {condition}",
                    channel,
                    channel_index,
                )
                interruptible_wait(self.plan.matrix.stabilization_ms / 1000.0, self.check_cancel)
                self._eta.finish_fixed()
                if self.plan.matrix.exposure_mode == "auto":
                    self._eta.begin_fixed(self.plan.matrix.auto_timeout_s)
                    self._phase("Auto Exposure", f"{channel.channel} — {condition}", channel, channel_index)
                    self._record_excitation("EL_auto_exposure", channel.channel)
                    result = self.hardware.auto_exposure(self.plan.matrix, self.check_cancel)
                    self.check_cancel()
                    from .recipe_capture_profiles import resolve_capture_profiles
                    bracket_us, profiles, condition_metadata = resolve_capture_profiles(self.plan.matrix, result)
                    self._auto_dark_profiles.update(condition_metadata)
                    self._eta.finish_fixed()
                    self._eta.resolve_auto_exposure(sum(bracket_us) / 1_000_000.0,
                        condition_metadata if self.plan.mixed else self._auto_dark_profiles)
                    self._phase("Auto Exposure", tr("recipe.estimate_ae_locked"), channel, channel_index)
                else:
                    profiles = tuple((gain, exposure) for gain in self.plan.gains_percent
                                     for exposure in self.plan.exposures_ms)
                    self._active_ae_metadata = {}
                self.plan.register_dark_profiles(profiles, self.plan.repeat)
                if self.plan.matrix.exposure_mode == "auto":
                    changed = self._ensure_dark_profiles(profiles, self.plan.repeat, source_mode="EL", channel=channel)
                    if changed:
                        self.check_cancel()
                        self._route(channel, channel_index, "Restore EL after Shared Dark")
                        self._record_excitation("EL_bias_reapplied_after_dark", channel.channel)
                        self.hardware.apply_polarity_factor(int(polarity["polarity_factor"]))
                        if voltage is not None:
                            self.hardware.set_voltage(voltage, self.plan.matrix.current_compliance_ma)
                        else:
                            self.hardware.set_current(self.recipe.matrix_source_current_ma(channel, density) / 1000,
                                                      self.plan.matrix.voltage_compliance_v)
                        self._output_started = monotonic()
                        self._eta.begin_fixed(self.plan.matrix.stabilization_ms / 1000)
                        interruptible_wait(self.plan.matrix.stabilization_ms / 1000, self.check_cancel)
                        self._eta.finish_fixed()
                for gain, exposure in profiles:
                    if self.plan.matrix.exposure_mode == "auto":
                        self._active_ae_metadata = condition_metadata[(gain, exposure)]
                    for repeat_index in range(1, self.plan.repeat + 1):
                        channel_completed += 1
                        capture = MatrixCapture(
                            measurement_type="EL",
                            channel=channel.channel,
                            sample_id=self.sample_ids[channel.channel],
                            area_cm2=channel.area_cm2,
                            output_mode=self.plan.matrix.output_mode,
                            current_density_ma_cm2=density,
                            commanded_voltage_v=voltage,
                            commanded_physical_current_a=physical_current_a,
                            commanded_physical_voltage_v=physical_voltage_v,
                            gain_percent=gain,
                            exposure_ms=exposure,
                            repeat_index=repeat_index,
                            repeat_total=self.plan.repeat,
                            channel_index=channel_index,
                            channel_total=len(self.plan.channels),
                            channel_capture_index=channel_completed,
                            channel_capture_total=channel_capture_total,
                            overall_index=self._completed + 1,
                            overall_total=self.plan.estimate().overall_captures,
                        )
                        self._capture_and_save(capture, channel, None)
                self.check_cancel()
                self.hardware.output_off()
                self._output_started = None
            self._run_pl_channel(channel, channel_index)
        except Exception as exc:
            failure = exc
            raise
        finally:
            self._output_started = None
            try:
                self.hardware.output_off()
                self.hardware.clear_routing()
            except Exception as cleanup:
                if failure is not None:
                    raise RuntimeError(f"{failure}; Channel cleanup failed: {cleanup}") from failure
                raise

    def _save_dark_iv(self, channel: ChannelRecipe, rows: list[dict[str, Any]]) -> Path:
        sample_id = self.sample_ids[channel.channel]
        folder = self.run_directory / f"{channel.channel}_{sanitize_filename(sample_id)}" / "DARK_IV"
        folder.mkdir(parents=True, exist_ok=True)
        polarity = self._polarity[channel.channel]
        polarity_factor = int(polarity["polarity_factor"])
        if any(row.get("PolarityFactor") != polarity_factor for row in rows):
            raise RuntimeError(
                f"{channel.channel} Dark I-V polarity metadata is inconsistent"
            )
        csv_path = folder / "dark_iv.csv"
        fields = list(rows[0]) if rows else [
            "Repeat",
            "PointIndex",
            "SweepDirection",
            "SetVoltageV",
            "PolarityFactor",
            "CommandedVoltageV",
            "CommandedPhysicalVoltageV",
            "MeasuredVoltageV",
            "MeasuredCurrentA",
            "MeasuredPowerW",
            "ComplianceTripped",
        ]
        atomic_csv(csv_path, fields, rows)
        timestamp = capture_timestamp(self.now())
        settings = self.recipe.to_dict()["dark_iv"]
        footer_lines = (
            f"Timestamp: {timestamp} | Channel: {channel.channel} | "
            f"Sample ID: {sample_id} | Points: {len(rows)}",
            f"Sweep: {format_voltage_number(settings['start_v'])} to "
            f"{format_voltage_number(settings['stop_v'])} V | "
            f"Step: {format_voltage_number(settings['step_v'])} V | "
            f"Direction: {settings['direction']} | Repeat: {settings['repeat_count']}",
            f"Dwell: {settings['dwell_s']:g} s | NPLC: {settings['nplc']:g} | "
            f"Current compliance: {settings['current_compliance_ma']:g} mA | "
            f"Polarity factor: {polarity_factor:+d}",
            "Axes: X=device-coordinate measured Voltage (V) | "
            "Y=|Current| (A), log10; zero/invalid omitted | CSV: dark_iv.csv | "
            f"Snapshot SHA-256: {self.snapshot['snapshot_sha256'][:12]}",
        )
        png_path = save_dark_iv_plot_png(
            rows,
            folder / "dark_iv.png",
            channel=channel.channel,
            sample_id=sample_id,
            footer_lines=footer_lines,
        )
        metadata = {
            "MeasurementType": "DARK_IV",
            "Timestamp": timestamp,
            "Channel": channel.channel,
            "SampleID": sample_id,
            "DeviceAreaCm2": channel.area_cm2,
            "Polarity": polarity,
            "PolarityFactor": polarity_factor,
            "VoltageColumnSemantics": {
                "SetVoltageV": "recipe_device_coordinate",
                "CommandedVoltageV": "physical_smu_command",
                "CommandedPhysicalVoltageV": "physical_smu_command",
                "MeasuredVoltageV": "smu_readback",
            },
            "Settings": settings,
            "CsvPath": str(csv_path),
            "CsvSha256": sha256_file(csv_path),
            "PlotPngPath": str(png_path),
            "PlotPngSha256": sha256_file(png_path),
            "PlotAxes": {
                "X": "device-coordinate measured voltage (V)",
                "Y": "absolute measured current (A), logarithmic scale",
            },
            "PlotFooter": list(footer_lines),
            "SnapshotSha256": self.snapshot["snapshot_sha256"],
        }
        atomic_json(folder / "dark_iv.json", metadata)
        return png_path

    def _capture_and_save(self, capture: MatrixCapture, channel: ChannelRecipe | None,
                          applicable_channels: list[str] | None) -> np.ndarray:
        self.check_cancel()
        started = monotonic()
        self._eta.begin_capture(capture.exposure_ms / 1000.0)
        self._emit_capture_progress(capture, channel, in_progress=True)
        frame = self.hardware.capture(
            capture.exposure_ms, capture.gain_percent,
            (max([settings.capture_timeout_s for _mode, settings in self.recipe.pl.modes()]
                 + ([self.recipe.el_matrix.capture_timeout_s] if self.recipe.el_matrix.enabled else [20.0]))
             if capture.measurement_type == "DARK" else self._active_capture_settings.capture_timeout_s), self.check_cancel,
        )
        self.check_cancel()
        self.report_frame(frame.image)
        from .smu_control import SMUComplianceError
        compliance_error = None
        try:
            readback = self.hardware.readback() if capture.measurement_type in {"EL", "PL_SC"} else None
        except SMUComplianceError as exc:
            readback = exc.readback
            compliance_error = exc
        timestamp = capture_timestamp(frame.timestamp)
        metadata = self._metadata(capture, channel, applicable_channels, frame, readback, timestamp)
        folder, stem = self._output_location(capture, channel)
        output_stem = folder / stem
        # Full-resolution Pixel CSV is deliberately deferred until verified safe
        # shutdown.  Only durable capture products are written in this method.
        metadata["PixelCsvPaths"] = {}
        metadata["PixelCsvPostprocessStatus"] = (
            "pending" if self.recipe.output.export_pixel_csv else "not_requested"
        )
        source = np.asarray(frame.scientific_image)
        if self.channel_rois is None:
            products = [(None, source, output_stem)]
        else:
            if source.ndim != 2 or (source.shape[1], source.shape[0]) != self._roi_source_size:
                raise RuntimeError("Recipe ROI source resolution changed during measurement")
            targets = ([capture.channel] if channel is not None else list(self.channel_rois))
            products = [
                (name, crop_channel_frame(source, self.channel_rois[name]),
                 output_stem if channel is not None else
                 output_stem.parent / name / (output_stem.name + "_" + name + "_ROI" + name[2:]))
                for name in targets
            ]
        for name, pixels, target in products:
            self.check_cancel()
            product_metadata = dict(metadata)
            if capture.measurement_type != "DARK":
                from .scientific_dn import mean_effective_dn
                try:
                    product_metadata["CaptureROIMeanDN"] = mean_effective_dn(
                        pixels, int(metadata["SensorBitDepth"]), int(metadata.get("ContainerBitDepth", 16)),
                        metadata["RawValueAlignment"])
                    product_metadata["CaptureROIMeanPercent"] = (100 * product_metadata["CaptureROIMeanDN"]
                        / ((1 << int(metadata["SensorBitDepth"])) - 1))
                except (KeyError, TypeError, ValueError):
                    product_metadata["CaptureROIMeanDN"] = None
                    product_metadata["CaptureROIMeanPercent"] = None
                if product_metadata.get("RecipeAEStatus") == "FallbackClosestDN":
                    LOG.warning("RECIPE_AE_FALLBACK_CAPTURE channel=%s mode=%s reason=%s best_dn=%s actual_dn=%s exposure_ms=%s gain=%s",
                        capture.channel, capture.measurement_type, product_metadata.get("RecipeAEFallbackReason"),
                        product_metadata.get("RecipeAEBestMeanDN"), product_metadata["CaptureROIMeanDN"],
                        capture.exposure_ms, capture.gain_percent)
            if name is not None:
                product_metadata.update({
                    "Channel": name, "SampleID": self.sample_ids[name],
                    "ROIId": "ROI" + name[2:], "ChannelROI": list(self.channel_rois[name]),
                    "SourceImageWidth": source.shape[1], "SourceImageHeight": source.shape[0],
                    "ImageWidth": pixels.shape[1], "ImageHeight": pixels.shape[0],
                    "ScientificShape": list(pixels.shape),
                })
                if capture.measurement_type == "DARK":
                    product_metadata.update({"ApplicableChannels": [name], "DarkScope": "CHANNEL_ROI"})
            saved = save_matrix_capture(pixels, frame.image, target, product_metadata, self.recipe.output)
            product_metadata.update(saved.file_hashes)
            append_manifest(self.run_directory / "measurement_manifest.csv", product_metadata)
        elapsed = monotonic() - started
        self._completed += 1
        self._eta.complete_capture(capture.exposure_ms / 1000.0, elapsed)
        self._emit_capture_progress(capture, channel)
        if compliance_error is not None:
            raise compliance_error
        return source

    def _metadata(self, capture: MatrixCapture, channel: ChannelRecipe | None,
                  applicable_channels: list[str] | None, frame: CapturedFrame,
                  readback: Any, timestamp: str) -> dict[str, Any]:
        current_a = getattr(readback, "current_a", None) if readback is not None else None
        voltage_v = getattr(readback, "voltage_v", None) if readback is not None else None
        current_ma = None if current_a is None else float(current_a) * 1000.0
        measured_density = None if current_ma is None or channel is None else current_ma / channel.area_cm2
        current_mode = capture.output_mode == "current_density"
        calculated_current_ma = (
            self.recipe.matrix_source_current_ma(
                channel, float(capture.current_density_ma_cm2)
            )
            if current_mode and channel is not None
            and capture.current_density_ma_cm2 is not None
            else None
        )
        frame_exposure_us = frame.camera_metadata.get(
            "ExposureUsedUs", frame.camera_metadata.get("FrameExposureUs")
        )
        actual_exposure_ms = (
            float(frame_exposure_us) / 1000.0
            if frame_exposure_us is not None
            else float(capture.exposure_ms)
        )
        metadata: dict[str, Any] = {
            "RecipeName": self.recipe.name, "MeasurementRunID": self.run_id,
            "MeasurementType": capture.measurement_type, "Channel": capture.channel,
            "SampleID": capture.sample_id, "DeviceArea": None if channel is None else channel.area_cm2,
            "OutputMode": capture.output_mode,
            "SetCurrentDensityMaCm2": capture.current_density_ma_cm2,
            "CommandedCurrentDensity": capture.current_density_ma_cm2,
            "CalculatedSourceCurrentA": (
                None if calculated_current_ma is None else calculated_current_ma / 1000.0
            ),
            "CalculatedSourceCurrentMa": calculated_current_ma,
            "SetVoltageV": capture.commanded_voltage_v,
            # Backward-compatible EL field; its semantic is the actual physical
            # SMU command. SetVoltageV remains the device-coordinate condition.
            "CommandedVoltageV": capture.commanded_physical_voltage_v,
            "CommandedPhysicalVoltageV": capture.commanded_physical_voltage_v,
            "CommandedPhysicalCurrentA": capture.commanded_physical_current_a,
            "CommandedPhysicalCurrentMa": (
                None
                if capture.commanded_physical_current_a is None
                else capture.commanded_physical_current_a * 1000.0
            ),
            "MeasuredCurrentA": current_a,
            "MeasuredCurrentMa": current_ma,
            "MeasuredCurrentDensityMaCm2": measured_density,
            "MeasuredCurrentDensity": measured_density,
            "MeasuredVoltageV": voltage_v,
            "MeasuredVoltage": voltage_v,
            "MeasuredElectricalCoordinate": "physical_smu",
            "ElectricalReadbackTiming": "after_exposure" if readback is not None else "not_measured",
            "ComplianceTripped": bool(getattr(readback, "compliance_tripped", False)),
            "CaptureStatus": "compliance_tripped" if getattr(readback, "compliance_tripped", False) else "completed",
            "VoltageComplianceV": (
                self.plan.matrix.voltage_compliance_v if current_mode else None
            ),
            "VoltageCompliance": (
                self.plan.matrix.voltage_compliance_v if current_mode else None
            ),
            "CurrentComplianceMa": (
                self.plan.matrix.current_compliance_ma
                if capture.output_mode == "voltage" else None
            ),
            "Gain": capture.gain_percent,
            "Exposure": capture.exposure_ms,
            "RequestedExposureMs": capture.exposure_ms,
            "ActualExposureMs": actual_exposure_ms,
            "ExposureNormalizationMs": actual_exposure_ms,
            "RepeatIndex": capture.repeat_index, "RepeatTotal": capture.repeat_total,
            "CameraTemperature": frame.camera_temperature_c, "Timestamp": timestamp,
            "TimestampSemantics": "frame_received_after_exposure",
            "CameraTemperatureMeasurementTiming": "after_frame_received",
            "DarkScope": None, "SharedDark": False, "ApplicableChannels": [],
            "PolarityCheckEnabled": self.recipe.polarity.enabled, "PolarityCheckStatus": None,
            "Polarity": None, "PolarityFactor": None, "Jsc": None, "Voc": None,
            "PolarityTimestamp": None, "SnapshotSha256": self.snapshot["snapshot_sha256"],
            **frame.camera_metadata,
            "RecipeExposureMode": self.plan.matrix.exposure_mode,
            "RecipeAEGainMode": (self.plan.matrix.auto_gain_mode
                                 if self.plan.matrix.exposure_mode == "auto" else None),
            "RecipeAEConverged": (True if self.plan.matrix.exposure_mode == "auto" else None),
            **self._active_ae_metadata,
        }
        metadata["ActualGainPercent"] = (frame.camera_metadata.get("FrameGainPercent")
                                        or frame.camera_metadata.get("GainReadback"))
        metadata["ExcitationHistory"] = list(self._excitation_history)
        if capture.measurement_type == "DARK":
            for key in tuple(metadata):
                if key.startswith("RecipeAE"):
                    metadata.pop(key)
            metadata.update({"DarkScope": "SHARED_SUBSTRATE", "SharedDark": True,
                             "ApplicableChannels": applicable_channels or [],
                             "PolarityCheckEnabled": False,
                             "PolarityCheckStatus": "NOT_APPLICABLE",
                             "RecipeExposureMode": "manual",
                             "DarkExposureSource": "resolved_recipe_profiles",
                             "DarkProfileProvenancePath": str(self.run_directory / "dark_profile_sources.csv"),
                             "DarkAcquisitionTiming": "before_matching_formal_captures_after_possible_polarity_or_AE_excitation",
                             "DarkBracket": "PRE_ONLY",
                             "PersistenceCorrection": "NOT_APPLIED",
                             "DarkStabilizationS": self.plan.matrix.shared_dark_stabilization_s})
        else:
            polarity = self._polarity[capture.channel]
            metadata.update({"PolarityCheckStatus": polarity["polarity_check_status"],
                             "Polarity": polarity.get("polarity_result"),
                             "PolarityFactor": polarity["polarity_factor"],
                             "Jsc": polarity.get("Jsc"), "Voc": polarity.get("Voc"),
                             "JscSource": "polarity_check_statistics",
                             "VocSource": "polarity_check_statistics",
                             "PolarityDecision": dict(polarity),
                             "PLCaptureVocV": None,
                             "PLCaptureVocStatus": "not_measured_open_routing" if capture.measurement_type == "PL_OC" else "not_applicable",
                             "PolarityTimestamp": polarity.get("polarity_timestamp")})
        if capture.measurement_type in {"PL_OC", "PL_SC"}:
            metadata.update({"PLCircuit": "OC" if capture.measurement_type == "PL_OC" else "SC",
                "PLLightChannel": self.recipe.pl.light_channel, "PLLightIntensity": self.recipe.pl.light_intensity,
                "PLLightStabilizationS": self.recipe.pl.light_stabilization_s,
                "PLCircuitStabilizationS": self.recipe.pl.circuit_stabilization_s,
                "PLVoltageProtectionV": self.recipe.pl.voltage_protection_v,
                "CurrentComplianceMa": self.recipe.pl.current_compliance_ma if capture.measurement_type == "PL_SC" else None,
                "RecipeExposureMode": "auto", "RecipeAEGainMode": self._active_capture_settings.auto_gain_mode,
                "RecipeAEConverged": self._active_ae_metadata.get("RecipeAEConverged", True)})
        return metadata

    def _output_location(self, capture: MatrixCapture,
                         channel: ChannelRecipe | None) -> tuple[Path, str]:
        exposure = sanitize_filename(format(capture.exposure_ms, ".17g"))
        if channel is None:
            return self.run_directory / "DARK", (
                f"N{capture.overall_index:06d}_SHARED_DARK_G{capture.gain_percent}_"
                f"E{exposure}_R{capture.repeat_index}"
            )
        safe_sample = sanitize_filename(self.sample_ids[channel.channel])
        if capture.measurement_type in {"PL_OC", "PL_SC"}:
            mode = capture.measurement_type
            return self.run_directory / f"{channel.channel}_{safe_sample}" / mode, (
                f"N{capture.overall_index:06d}_{safe_sample}_{channel.channel}_{mode}_"
                f"LCH{self.recipe.pl.light_channel}_I{self.recipe.pl.light_intensity}_"
                f"G{capture.gain_percent}_E{exposure}_R{capture.repeat_index}")
        if capture.output_mode == "voltage":
            electrical = "V" + sanitize_filename(
                format_voltage_number(float(capture.commanded_voltage_v))
            )
        else:
            electrical = "J" + sanitize_filename(format(capture.current_density_ma_cm2, ".17g"))
        return self.run_directory / f"{channel.channel}_{safe_sample}" / "EL", (
            f"N{capture.overall_index:06d}_{safe_sample}_{channel.channel}_"
            f"{electrical}_G{capture.gain_percent}_E{exposure}_R{capture.repeat_index}"
        )

    def _write_final_files_manifest(self) -> Path:
        target = self.run_directory / "final_files_manifest.csv"
        files = sorted(path for path in self.run_directory.rglob("*") if path.is_file() and path != target and not path.name.endswith(".tmp"))
        atomic_csv(target, ("RelativePath", "AbsolutePath", "SizeBytes", "Sha256"),
            [{"RelativePath": str(path.relative_to(self.run_directory)),
                                 "AbsolutePath": str(path), "SizeBytes": path.stat().st_size,
                                 "Sha256": sha256_file(path)} for path in files])
        return target

    def _progress_time(self) -> tuple[float, datetime]:
        remaining = self._eta.remaining_s()
        finish = self.now() + timedelta(seconds=remaining)
        return remaining, finish

    def _report_runtime_progress(self, progress: MatrixRuntimeProgress) -> None:
        progress = replace(progress, estimate_mode=self._eta.estimate_mode,
                           remaining_ae_conditions=(self._eta.unresolved_conditions
                               if self.plan.matrix.exposure_mode == "auto" else 0))
        self._last_progress = progress
        self._last_progress_at = monotonic()
        self.report_progress(progress)

    def _emit_capture_progress(self, capture: MatrixCapture,
                               channel: ChannelRecipe | None, *, in_progress: bool = False) -> None:
        remaining_s, finish = self._progress_time()
        self._report_runtime_progress(MatrixRuntimeProgress(
            phase="Shared Dark" if channel is None else "EL", current=self._completed,
            total=self.plan.estimate().overall_captures, channel=capture.channel,
            sample_id=capture.sample_id, channel_index=capture.channel_index,
            channel_total=capture.channel_total,
            output_mode=capture.output_mode,
            current_density_ma_cm2=capture.current_density_ma_cm2,
            commanded_voltage_v=capture.commanded_voltage_v,
            gain_percent=capture.gain_percent, exposure_ms=capture.exposure_ms,
            repeat_index=capture.repeat_index, repeat_total=capture.repeat_total,
            channel_completed=max(0, capture.channel_capture_index - int(in_progress)),
            channel_capture_total=capture.channel_capture_total,
            remaining_captures=self.plan.estimate().overall_captures - self._completed,
            remaining_time_s=remaining_s, estimated_finish=finish,
        ))

    def _phase(self, phase: str, message: str, channel: ChannelRecipe | None = None,
               channel_index: int = 0) -> None:
        remaining_s, finish = self._progress_time()
        total = self.plan.estimate().overall_captures
        self._report_runtime_progress(MatrixRuntimeProgress(
            phase=phase, current=self._completed, total=total, message=message,
            channel="" if channel is None else channel.channel,
            sample_id="" if channel is None else self.sample_ids[channel.channel],
            channel_index=channel_index, channel_total=len(self.plan.channels),
            remaining_captures=total - self._completed,
            remaining_time_s=remaining_s, estimated_finish=finish,
        ))
