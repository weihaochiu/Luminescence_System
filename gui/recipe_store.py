from __future__ import annotations

import json
import logging
import math
from copy import deepcopy
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime
from pathlib import Path
from typing import Any, TypeVar

from core.i18n import tr

from .camera_exposure import (
    OFFICIAL_EXPOSURE_MAX_US,
    OFFICIAL_EXPOSURE_MIN_US,
)
from .numeric import decimal_from_number, normalize_json_numbers, quantize_number
from .recipe_pl import PLRecipe, PLAutoExposureRecipe, finite_number
from .settings_validation import model_errors
from uuid import uuid4


LOG = logging.getLogger(__name__)
DEFAULT_RECIPE_AE_TIMEOUT_S = 120.0


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


T = TypeVar("T")


def _dataclass_from_dict(cls: type[T], data: dict[str, Any] | None) -> T:
    """Load known keys from a validated mapping."""
    if data is not None and not isinstance(data, dict):
        raise ValueError(f"{cls.__name__} must be a JSON object")
    source = data or {}
    allowed = {item.name for item in fields(cls)}
    return cls(**{key: value for key, value in source.items() if key in allowed})


@dataclass
class GeometryRecipe:
    active_area_cm2: float = 0.100
    device_id_required: bool = True
    forward_polarity: str = "positive"


@dataclass
class PolarityRecipe:
    """Recipe opt-in only; all measurement conditions are application-wide."""

    enabled: bool = True


@dataclass
class ChannelRecipe:
    """Logical substrate channel; physical relays remain hardware settings."""

    channel: str = "CH1"
    enabled: bool = False
    area_cm2: float = 0.100


def _default_channels() -> list[ChannelRecipe]:
    return [
        ChannelRecipe(f"CH{index}", index == 1, 0.100)
        for index in range(1, 5)
    ]


@dataclass
class ELMatrixRecipe:
    """One shared matrix executed for every enabled logical channel."""

    enabled: bool = True
    output_mode: str = "current_density"
    roi_current_density_ma_cm2: float = 2.0
    roi_voltage_v: float = 0.8
    current_density_ma_cm2: list[float] = field(
        default_factory=lambda: [2.0, 4.0, 6.0, 8.0, 10.0, 12.0]
    )
    voltage_v: list[float] = field(
        default_factory=lambda: [0.8, 1.0, 1.1, 1.2]
    )
    gains_percent: list[int] = field(default_factory=lambda: [100, 200, 300, 400, 500])
    exposure_mode: str = "manual"
    auto_gain_mode: str = "auto"
    auto_gain_percent: int = 100
    auto_target_percent: int = 50
    auto_max_exposure_ms: float = 15000.0
    auto_timeout_s: float = DEFAULT_RECIPE_AE_TIMEOUT_S
    auto_exposure_stops: list[float] = field(default_factory=lambda: [0.0])
    exposures_ms: list[float] = field(
        default_factory=lambda: [
            0.5, 1.0, 2.0, 5.0, 10.0, 20.0, 50.0, 100.0,
            200.0, 500.0, 1000.0, 2000.0, 5000.0, 10000.0, 15000.0,
        ]
    )
    repeat: int = 1
    voltage_compliance_v: float = 3.0
    current_compliance_ma: float = 20.0
    stabilization_ms: int = 0
    dark_frame_enabled: bool = True
    shared_dark_stabilization_s: float = 1.0
    capture_timeout_s: float = 20.0
    estimated_capture_overhead_s: float = 0.15
    estimated_polarity_duration_s: float = 8.0
    estimated_routing_transition_s: float = 0.5
    estimated_shared_dark_overhead_s: float = 1.0

    def active_electrical_setpoints(self) -> tuple[float, ...]:
        values = (
            self.voltage_v
            if self.output_mode == "voltage"
            else self.current_density_ma_cm2
        )
        return tuple(float(value) for value in values)

@dataclass
class DarkIVRecipe:
    enabled: bool = True
    dark_stabilization_s: float = 10.0
    start_v: float = -0.20
    stop_v: float = 1.20
    step_v: float = 0.02
    direction: str = "forward"
    dwell_s: float = 0.10
    current_compliance_ma: float = 20.0
    nplc: float = 1.0
    repeat_count: int = 1
    inter_scan_delay_s: float = 1.0
    return_to_zero: bool = True
    output_off_after: bool = True
    compliance_action: str = "abort"


@dataclass
class LegacyCameraRecipe:
    """Migration DTO for Recipe schema versions that had a camera page."""
    exposure_ms: float = 500.0
    gain_percent: int = 10
    frame_count: int = 3
    frame_interval_s: float = 0.10
    frame_handling: str = "save_all"
    resolution: str = "current"
    pixel_format: str = "RGB24"
    trigger_mode: str = "software"
    capture_timeout_s: float = 20.0


@dataclass
class LegacyELPoint:
    enabled: bool = True
    setpoint: float = 1.0
    dwell_s: float = 0.50
    exposure_ms: float = 500.0
    gain_percent: int = 10
    frame_count: int = 3
    frame_interval_s: float = 0.10


@dataclass
class LegacyELSweepRecipe:
    """Migration DTO for the removed per-row EL point model."""
    drive_mode: str = "current"
    setpoint_basis: str = "current_density"
    scan_direction: str = "ascending"
    repeat_count: int = 1
    inter_scan_delay_s: float = 1.0
    voltage_compliance_v: float = 3.0
    current_compliance_ma: float = 20.0
    return_to_zero: bool = True
    output_off_after: bool = True
    points: list[LegacyELPoint] = field(
        default_factory=lambda: [
            LegacyELPoint(setpoint=0.1),
            LegacyELPoint(setpoint=0.3),
            LegacyELPoint(setpoint=1.0),
            LegacyELPoint(setpoint=3.0),
            LegacyELPoint(setpoint=10.0),
            LegacyELPoint(setpoint=20.0),
        ]
    )


@dataclass
class OutputRecipe:
    resolution_id: str = "full"
    format_tiff: bool = True
    format_png: bool = False
    format_jpg: bool = False
    format_jpg_with_footer: bool = True
    save_raw_frames: bool = True
    save_summary_csv: bool = True
    save_json: bool = True
    save_recipe_snapshot: bool = True
    export_pixel_csv: bool = False
    pixel_csv_raw: bool = True
    pixel_csv_dark_corrected: bool = True
    pixel_csv_exposure_normalized: bool = False

    def selected_formats(self) -> tuple[str, ...]:
        return tuple(
            label
            for label, enabled in (
                ("TIFF", self.format_tiff),
                ("PNG", self.format_png),
                ("JPG", self.format_jpg),
                ("JPG with Footer", self.format_jpg_with_footer),
            )
            if enabled
        )


@dataclass
class Recipe:
    recipe_id: str = field(default_factory=lambda: str(uuid4()))
    name: str = "新 EL Recipe"
    description: str = ""
    measurement_type: str = "el_sequence"
    version: int = 1
    state: str = "draft"
    created_at: str = field(default_factory=_now)
    modified_at: str = field(default_factory=_now)
    geometry: GeometryRecipe = field(default_factory=GeometryRecipe)
    channels: list[ChannelRecipe] = field(default_factory=_default_channels)
    el_matrix: ELMatrixRecipe = field(default_factory=ELMatrixRecipe)
    pl: PLRecipe = field(default_factory=PLRecipe)
    polarity: PolarityRecipe = field(default_factory=PolarityRecipe)
    dark_iv: DarkIVRecipe = field(default_factory=DarkIVRecipe)
    output: OutputRecipe = field(default_factory=OutputRecipe)
    import_review_items: list[str] = field(default_factory=list)

    def clone(self) -> "Recipe":
        copied = deepcopy(self)
        copied.recipe_id = str(uuid4())
        copied.name = f"{self.name} - 複本"
        copied.version = 1
        copied.state = "draft"
        copied.created_at = _now()
        copied.modified_at = copied.created_at
        return copied

    def enabled_channels(self) -> list[ChannelRecipe]:
        order = {f"CH{index}": index for index in range(1, 5)}
        return sorted(
            (channel for channel in self.channels if channel.enabled),
            key=lambda channel: order.get(channel.channel, 99),
        )

    def matrix_source_current_ma(self, channel: ChannelRecipe, current_density: float) -> float:
        return quantize_number(
            decimal_from_number(current_density) * decimal_from_number(channel.area_cm2)
        )

    def dark_profiles(self) -> list[dict[str, Any]]:
        """Return the Shared Dark profiles required by the Matrix capture axes."""

        if not self.el_matrix.enabled:
            return []
        if self.el_matrix.exposure_mode == "auto":
            # Profiles are discovered from locked AE results during the run.
            return []
        profiles: dict[tuple[Any, ...], dict[str, Any]] = {}
        for gain in self.el_matrix.gains_percent:
            for exposure in self.el_matrix.exposures_ms:
                exposure = float(exposure)
                gain = int(gain)
                key = (round(exposure, 6), gain, self.output.resolution_id)
                profiles.setdefault(
                    key,
                    {
                        "profile_id": f"DARK_EXP{exposure:g}_GAIN{gain}",
                        "exposure_ms": exposure,
                        "gain_percent": gain,
                        "resolution": self.output.resolution_id,
                        "trigger_mode": "software",
                    },
                )
        return list(profiles.values())

    def dark_iv_point_count(self) -> int:
        if self.dark_iv.step_v <= 0:
            return 0
        count = int(math.floor(abs(self.dark_iv.stop_v - self.dark_iv.start_v) / self.dark_iv.step_v + 1e-9)) + 1
        if self.dark_iv.direction == "bidirectional":
            count = count * 2 - 1
        return count * max(1, self.dark_iv.repeat_count)

    def dark_iv_estimated_time_s(self) -> float:
        return (
            self.dark_iv.dark_stabilization_s
            + self.dark_iv_point_count()
            * (self.dark_iv.dwell_s + self.dark_iv.nplc / 50.0)
            + max(0, self.dark_iv.repeat_count - 1)
            * self.dark_iv.inter_scan_delay_s
        )

    def matrix_output_on_time_s(self) -> float:
        """Worst continuous OUTPUT ON interval from the formal runtime plan."""

        from .el_matrix_plan import ELMatrixPlan

        return ELMatrixPlan(self).estimate().output_on_per_setpoint_s

    def matrix_estimated_time_s(self) -> float:
        from .el_matrix_plan import ELMatrixPlan

        return ELMatrixPlan(self).estimate().total_time_s

    def matrix_worst_power_mw(self) -> float:
        if self.el_matrix.output_mode == "voltage":
            maximum_voltage = max(
                (abs(float(value)) for value in self.el_matrix.voltage_v),
                default=0.0,
            )
            return maximum_voltage * self.el_matrix.current_compliance_ma
        currents = [
            self.matrix_source_current_ma(channel, float(density))
            for channel in self.enabled_channels()
            for density in self.el_matrix.current_density_ma_cm2
        ]
        return max(currents, default=0.0) * self.el_matrix.voltage_compliance_v

    def validation_warnings(self) -> list[str]:
        warnings: list[str] = []
        if not self.el_matrix.enabled:
            return warnings
        if self.el_matrix.exposure_mode == "auto":
            return [tr("recipe.ae_warning")]
        if len(self.el_matrix.gains_percent) > 1 or len(self.el_matrix.exposures_ms) > 1:
            if len(self.el_matrix.gains_percent) > 1:
                warnings.append(tr("recipe.validation.multiple_gains_warning"))
            else:
                warnings.append(tr("recipe.validation.multiple_exposures_warning"))
        return warnings

    def _validate_el_matrix(self, global_safety: Any | None) -> list[str]:
        errors: list[str] = []
        enabled_channels = self.enabled_channels()
        matrix = self.el_matrix
        if matrix.output_mode not in {"current_density", "voltage"}:
            errors.append(tr("recipe.validation.output_mode"))
        elif matrix.output_mode == "current_density":
            if not matrix.current_density_ma_cm2 or any(
                not math.isfinite(float(value)) or float(value) <= 0
                for value in matrix.current_density_ma_cm2
            ):
                errors.append(tr("recipe.validation.current_density_values"))
        elif not matrix.voltage_v or any(
            not math.isfinite(float(value))
            for value in matrix.voltage_v
        ):
            errors.append(tr("recipe.validation.voltage_values"))
        if matrix.exposure_mode not in {"manual", "auto"}:
            errors.append(tr("recipe.validation.exposure_mode"))
        if matrix.exposure_mode == "auto":
            from .recipe_ae_stops import baseline_range_us, bracket_exposures_us
            try:
                _minimum, maximum = baseline_range_us(matrix.auto_exposure_stops, matrix.auto_max_exposure_ms)
                bracket_exposures_us(maximum, matrix.auto_exposure_stops)
            except (TypeError, ValueError, OverflowError):
                errors.append(tr("recipe.validation.auto_stops"))
            if matrix.auto_gain_mode not in {"auto", "fixed"}:
                errors.append(tr("recipe.validation.auto_gain_mode"))
            if matrix.auto_gain_mode == "fixed" and (
                not isinstance(matrix.auto_gain_percent, int)
                or isinstance(matrix.auto_gain_percent, bool)
                or not 100 <= matrix.auto_gain_percent <= 65535
            ):
                errors.append(tr("recipe.validation.auto_gain"))
            if (not isinstance(matrix.auto_target_percent, int)
                    or isinstance(matrix.auto_target_percent, bool)
                    or matrix.auto_target_percent not in (20, 30, 40, 50, 60, 70, 80)):
                errors.append(tr("recipe.validation.auto_target"))
            if (not isinstance(matrix.auto_max_exposure_ms, (float, int))
                    or isinstance(matrix.auto_max_exposure_ms, bool)
                    or not math.isfinite(matrix.auto_max_exposure_ms)
                    or not OFFICIAL_EXPOSURE_MIN_US <= matrix.auto_max_exposure_ms * 1000
                    <= OFFICIAL_EXPOSURE_MAX_US):
                errors.append(tr("recipe.validation.auto_max_exposure"))
            if (not isinstance(matrix.auto_timeout_s, (float, int))
                    or isinstance(matrix.auto_timeout_s, bool)
                    or not math.isfinite(matrix.auto_timeout_s)
                    or matrix.auto_timeout_s <= 0
                    or (isinstance(matrix.auto_max_exposure_ms, (float, int))
                        and matrix.auto_timeout_s <= matrix.auto_max_exposure_ms / 1000)):
                errors.append(tr("recipe.validation.auto_timeout"))
        if matrix.exposure_mode == "manual" and (not matrix.exposures_ms or any(
            not math.isfinite(float(value)) or float(value) <= 0
            for value in matrix.exposures_ms
        )):
            errors.append(tr("recipe.validation.exposure_values"))
        elif matrix.exposure_mode == "manual" and any(
            not OFFICIAL_EXPOSURE_MIN_US
            <= float(value) * 1000.0
            <= OFFICIAL_EXPOSURE_MAX_US
            for value in matrix.exposures_ms
        ):
            errors.append(
                tr(
                    "recipe.validation.exposure_official_range",
                    low=f"{OFFICIAL_EXPOSURE_MIN_US / 1000:g}",
                    high=f"{OFFICIAL_EXPOSURE_MAX_US / 1000:g}",
                )
            )
        if matrix.exposure_mode == "manual" and (not matrix.gains_percent or any(not 1 <= value <= 65535 for value in matrix.gains_percent)):
            errors.append(tr("recipe.validation.gain_values"))
        if matrix.repeat < 1:
            errors.append(tr("recipe.validation.repeat"))
        if matrix.stabilization_ms < 0:
            errors.append(tr("recipe.validation.stabilization"))
        if matrix.capture_timeout_s <= 0:
            errors.append(tr("recipe.validation.capture_timeout_positive"))
        longest_exposure_s = max(
            (float(value) / 1000.0 for value in matrix.exposures_ms), default=0.0
        ) if matrix.exposure_mode == "manual" else (
            matrix.auto_max_exposure_ms / 1000.0
            if isinstance(matrix.auto_max_exposure_ms, (float, int)) else 0.0
        )
        if matrix.capture_timeout_s < longest_exposure_s:
            errors.append(tr("recipe.validation.capture_timeout_exposure"))

        maximum_current_ma = float(
            getattr(global_safety, "maximum_current_a", 0.050)
        ) * 1000.0
        maximum_voltage_v = float(getattr(global_safety, "maximum_voltage_v", 5.0))
        maximum_power_mw = float(
            getattr(global_safety, "maximum_power_w", 0.150)
        ) * 1000.0
        maximum_voltage_compliance_v = float(
            getattr(global_safety, "maximum_voltage_compliance_v", maximum_voltage_v)
        )
        maximum_current_compliance_ma = float(
            getattr(global_safety, "maximum_current_compliance_a", 0.050)
        ) * 1000.0
        if matrix.output_mode == "current_density":
            if not math.isfinite(matrix.voltage_compliance_v) or not (
                0 < matrix.voltage_compliance_v <= maximum_voltage_compliance_v
            ):
                errors.append(tr("recipe.validation.voltage_compliance"))
            if any(
                self.matrix_source_current_ma(channel, float(density)) > maximum_current_ma
                for channel in enabled_channels
                for density in matrix.current_density_ma_cm2
            ):
                errors.append(tr("recipe.validation.source_current"))
        elif matrix.output_mode == "voltage":
            if any(
                not maximum_voltage_v >= float(voltage) >= float(
                    getattr(global_safety, "minimum_voltage_v", -maximum_voltage_v)
                )
                for voltage in matrix.voltage_v
                if math.isfinite(float(voltage))
            ):
                errors.append(tr("recipe.validation.voltage_safety"))
            if not math.isfinite(matrix.current_compliance_ma) or not (
                0 < matrix.current_compliance_ma <= maximum_current_compliance_ma
            ):
                errors.append(tr("recipe.validation.current_compliance"))
        if self.matrix_worst_power_mw() > maximum_power_mw:
            errors.append(tr("recipe.validation.compliance_power"))

        return errors

    def validate(
        self,
        global_safety: Any | None = None,
    ) -> list[str]:
        """Validate formal Recipe data against application-wide safety limits."""

        matrix = self.el_matrix
        if not isinstance(matrix, ELMatrixRecipe):
            return model_errors(self, path="recipe")
        checked = self
        errors = model_errors(self, path="recipe")
        if errors:
            if matrix.enabled and matrix.exposure_mode == "auto":
                from .recipe_ae_stops import baseline_range_us, bracket_exposures_us
                try:
                    _minimum, maximum = baseline_range_us(matrix.auto_exposure_stops, matrix.auto_max_exposure_ms)
                    bracket_exposures_us(maximum, matrix.auto_exposure_stops)
                except (TypeError, ValueError, OverflowError):
                    errors.append(tr("recipe.validation.auto_stops"))
            for name, key in (("voltage_v", "voltage_values"), ("current_density_ma_cm2", "current_density_values"),
                              ("exposures_ms", "exposure_values"), ("gains_percent", "gain_values")):
                values = getattr(checked.el_matrix, name)
                if (not isinstance(values, list) or any(not finite_number(value) for value in values)):
                    errors.append(tr(f"recipe.validation.{key}"))
            return errors
        # Retained values must remain usable when a mode is selected later.
        # Both retained electrical modes must also respect the safety limits.
        for name, low, high in (("stabilization_ms", 0, 3600000),
                                ("capture_timeout_s", .001, 86400),
                                ("auto_timeout_s", .001, 86400),
                                ("auto_gain_percent", 100, 65535)):
            if not low <= getattr(matrix, name) <= high:
                errors.append(tr("settings.validation.field", field=f"el_matrix.{name}"))
        for name, low, high in (("exposures_ms", OFFICIAL_EXPOSURE_MIN_US / 1000, OFFICIAL_EXPOSURE_MAX_US / 1000),
                                ("gains_percent", 1, 65535)):
            values = getattr(matrix, name)
            if (not values or len(values) > 10000 or len(values) != len(set(values))
                    or any(not low <= value <= high for value in values)):
                errors.append(tr("settings.validation.field", field=f"el_matrix.{name}"))
        if matrix.exposure_mode != "auto":
            # Reuse the AE limits on a copy without changing saved values.
            auto = deepcopy(self)
            auto.el_matrix.exposure_mode = "auto"
            errors.extend(auto._validate_el_matrix(global_safety))
        if not matrix.enabled:
            errors.extend(self._validate_el_matrix(global_safety))
        other = deepcopy(self)
        other.el_matrix.output_mode = "voltage" if matrix.output_mode == "current_density" else "current_density"
        errors.extend(other._validate_el_matrix(global_safety))
        for name in ("dark_stabilization_s", "dwell_s", "inter_scan_delay_s"):
            if not 0 <= getattr(self.dark_iv, name) <= 86400:
                errors.append(tr("settings.validation.field", field=f"dark_iv.{name}"))
        if not self.name.strip():
            errors.append(tr("recipe.validation.name_required"))
        if self.measurement_type != "el_sequence":
            errors.append(tr("recipe.validation.measurement_type"))
        if self.geometry.active_area_cm2 <= 0:
            errors.append(tr("recipe.validation.active_area"))
        if self.geometry.forward_polarity not in {"positive", "negative"}:
            errors.append(tr("settings.validation.field", field="geometry.forward_polarity"))
        if self.state not in {"draft", "active", "disabled"}:
            errors.append(tr("settings.validation.field", field="state"))
        expected_channels = [f"CH{index}" for index in range(1, 5)]
        if [channel.channel for channel in self.channels] != expected_channels:
            errors.append(tr("recipe.validation.channels_fixed"))
        enabled_channels = self.enabled_channels()
        if not enabled_channels:
            errors.append(tr("recipe.validation.channel_required"))
        for channel in enabled_channels:
            if not math.isfinite(channel.area_cm2) or channel.area_cm2 <= 0:
                errors.append(tr("recipe.validation.channel_area", channel=channel.channel))

        matrix = self.el_matrix
        for name in ("estimated_capture_overhead_s", "estimated_polarity_duration_s",
                     "estimated_routing_transition_s", "estimated_shared_dark_overhead_s"):
            if not 0 <= getattr(matrix, name) <= 86400:
                errors.append(tr("settings.validation.field", field=f"el_matrix.{name}"))
        if not 0 <= matrix.shared_dark_stabilization_s <= 3600:
            errors.append(tr("settings.validation.field", field="el_matrix.shared_dark_stabilization_s"))
        for name in ("voltage_v", "current_density_ma_cm2", "gains_percent", "exposures_ms", "auto_exposure_stops"):
            values = getattr(matrix, name)
            if len(values) != len(set(values)) or len(values) > 10000:
                errors.append(tr("settings.validation.field", field=f"el_matrix.{name}"))
        if not 1 <= matrix.repeat <= 999:
            errors.append(tr("recipe.validation.repeat"))
        if type(matrix.enabled) is not bool:
            errors.append(tr("recipe.pl.validation.enabled"))
        if matrix.enabled or self.pl.enabled:
            from .recipe_roi_excitation import validate_roi_excitation
            errors.extend(validate_roi_excitation(self, global_safety))
        if matrix.enabled:
            errors.extend(self._validate_el_matrix(global_safety))
        errors.extend(self.pl.validate(global_safety))

        maximum_current_ma = float(
            getattr(global_safety, "maximum_current_a", 0.050)
        ) * 1000.0
        maximum_voltage_v = float(getattr(global_safety, "maximum_voltage_v", 5.0))
        maximum_power_mw = float(
            getattr(global_safety, "maximum_power_w", 0.150)
        ) * 1000.0
        maximum_voltage_compliance_v = float(
            getattr(global_safety, "maximum_voltage_compliance_v", maximum_voltage_v)
        )
        maximum_current_compliance_ma = float(
            getattr(global_safety, "maximum_current_compliance_a", 0.050)
        ) * 1000.0
        if self.dark_iv.enabled:
            if (self.dark_iv.step_v > 0 and
                    abs(self.dark_iv.stop_v - self.dark_iv.start_v) / self.dark_iv.step_v + 1 > 100000):
                errors.append(tr("settings.validation.field", field="dark_iv.point_count (maximum 100000)"))
            if not 1 <= self.dark_iv.repeat_count <= 999:
                errors.append(tr("recipe.validation.dark_iv_timing"))
            if (self.dark_iv.return_to_zero is not True or self.dark_iv.output_off_after is not True
                    or self.dark_iv.compliance_action != "abort"):
                errors.append(tr("recipe.validation.safe_stop_required"))
            if self.dark_iv.step_v <= 0 or self.dark_iv.start_v == self.dark_iv.stop_v:
                errors.append(tr("recipe.validation.dark_iv_range"))
            if max(abs(self.dark_iv.start_v), abs(self.dark_iv.stop_v)) > maximum_voltage_v:
                errors.append(tr("recipe.validation.dark_iv_voltage"))
            if not 0 < self.dark_iv.current_compliance_ma <= maximum_current_compliance_ma:
                errors.append(tr("recipe.validation.dark_iv_compliance"))
            if self.dark_iv.direction not in {"forward", "reverse", "bidirectional"}:
                errors.append(tr("recipe.validation.dark_iv_direction"))
            if not math.isfinite(self.dark_iv.nplc) or not 0.001 <= self.dark_iv.nplc <= 100:
                errors.append(tr("recipe.validation.dark_iv_nplc"))
            if (
                self.dark_iv.dark_stabilization_s < 0
                or self.dark_iv.dwell_s < 0
                or self.dark_iv.inter_scan_delay_s < 0
                or self.dark_iv.repeat_count < 1
            ):
                errors.append(tr("recipe.validation.dark_iv_timing"))

        if not self.output.selected_formats():
            errors.append(tr("recipe.validation.output_format"))
        if not self.output.save_raw_frames:
            errors.append(tr("recipe.validation.capture_records"))
        if not self.output.save_summary_csv:
            errors.append(tr("recipe.validation.summary_csv"))
        if not self.output.save_json:
            errors.append(tr("recipe.validation.json_metadata"))
        if not self.output.save_recipe_snapshot:
            errors.append(tr("recipe.validation.recipe_snapshot"))
        if self.output.export_pixel_csv and not any((
            self.output.pixel_csv_raw,
            self.output.pixel_csv_dark_corrected,
            self.output.pixel_csv_exposure_normalized,
        )):
            errors.append(tr("recipe.validation.pixel_csv_content"))
        if self.output.export_pixel_csv and not self.output.format_tiff:
            errors.append(tr("recipe.validation.pixel_csv_tiff"))
        if (
            self.output.export_pixel_csv
            and (
                self.output.pixel_csv_dark_corrected
                or self.output.pixel_csv_exposure_normalized
            )
            and not self.el_matrix.dark_frame_enabled
        ):
            errors.append(tr("recipe.validation.pixel_csv_dark"))
        return errors

    def estimated_time_s(self) -> float:
        return self.matrix_estimated_time_s()

    def matrix_capture_counts(self) -> dict[str, int]:
        matrix = self.el_matrix
        channels = len(self.enabled_channels())
        per_channel = dark = 0
        if matrix.enabled:
            if matrix.exposure_mode == "auto":
                per_channel = len(matrix.active_electrical_setpoints()) * matrix.repeat * len(matrix.auto_exposure_stops)
                dark = channels * per_channel
            else:
                combinations = len(matrix.gains_percent) * len(matrix.exposures_ms) * matrix.repeat
                per_channel = len(matrix.active_electrical_setpoints()) * combinations
                dark = len({(gain, exposure) for gain in matrix.gains_percent for exposure in matrix.exposures_ms}) * matrix.repeat
        total_el = channels * per_channel
        total_pl = channels * sum(len(settings.auto_exposure_stops) * settings.repeat for _mode, settings in self.pl.modes())
        dark = dark + total_pl if matrix.dark_frame_enabled else 0
        return {"shared_dark": dark, "el_per_channel": per_channel,
                "total_el": total_el, "overall": total_el + total_pl + dark}

    def is_available(self) -> bool:
        return self.state == "active" and not self.validate()

    def to_dict(self) -> dict[str, Any]:
        return normalize_json_numbers(asdict(self))

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Recipe":
        if not isinstance(data, dict):
            raise ValueError("Recipe must be a JSON object")
        if errors := model_errors(data, raw=True, model_type=cls, path="recipe"):
            raise ValueError("; ".join(errors))
        if "safety" in data or "smu" in data:
            LOG.warning(
                "Legacy Recipe safety/SMU values were detected and ignored; they did "
                "not override application-wide safety settings"
            )
        if "hdr" in data:
            LOG.warning("Legacy HDR configuration was removed and ignored.")
        # V1 single-current Recipes are migrated into a one-point four-stage draft.
        old_camera = _dataclass_from_dict(LegacyCameraRecipe, data.get("camera"))
        el_data = data.get("el_sweep", {})
        if el_data:
            points = []
            for item in el_data.get("points", []):
                point = _dataclass_from_dict(LegacyELPoint, item)
                # Pre-V1.3.1 rows explicitly disabling the override inherited
                # the camera-page defaults. Missing flags belong to the new
                # explicit-per-row schema and must preserve the row values.
                if "use_camera_override" in item and not bool(item["use_camera_override"]):
                    point.exposure_ms = old_camera.exposure_ms
                    point.gain_percent = old_camera.gain_percent
                    point.frame_count = old_camera.frame_count
                    point.frame_interval_s = old_camera.frame_interval_s
                points.append(point)
            sweep = _dataclass_from_dict(LegacyELSweepRecipe, el_data)
            sweep.points = points
        else:
            old_smu = data.get("smu", {})
            point = LegacyELPoint(
                setpoint=float(old_smu.get("source_value", 10.0)),
                dwell_s=float(old_smu.get("settle_time_s", 1.0)),
                exposure_ms=old_camera.exposure_ms,
                gain_percent=old_camera.gain_percent,
                frame_count=old_camera.frame_count,
                frame_interval_s=old_camera.frame_interval_s,
            )
            sweep = LegacyELSweepRecipe(setpoint_basis="current", points=[point])
        original_measurement_type = str(data.get("measurement_type", "el_sequence"))
        measurement_type = original_measurement_type
        if original_measurement_type == "el_single_current":
            measurement_type = "el_sequence"
        output_data = dict(data.get("output") or {})
        # These records are unconditional runtime traceability products. Older
        # false values came from a misleading optional-looking UI and are ignored.
        for required_output in (
            "save_raw_frames", "save_summary_csv", "save_json", "save_recipe_snapshot"
        ):
            output_data[required_output] = True
        # V1.2.1 used one ambiguous save_csv flag. It represented the required
        # Dark I-V / EL summary tables, not full-resolution pixel matrices.
        if "save_summary_csv" not in output_data and "save_csv" in output_data:
            output_data["save_summary_csv"] = bool(output_data["save_csv"])
        legacy_format = str(output_data.get("image_format", "")).upper()
        if legacy_format and not any(
            key in output_data
            for key in (
                "format_tiff", "format_png", "format_jpg", "format_jpg_with_footer"
            )
        ):
            output_data.update({
                "format_tiff": legacy_format in {"TIF", "TIFF"},
                "format_png": legacy_format == "PNG",
                "format_jpg": legacy_format in {"JPG", "JPEG"},
                "format_jpg_with_footer": legacy_format in {
                    "TIF", "TIFF", "JPG", "JPEG"
                },
            })
        matrix_data = dict(data.get("el_matrix") or {})
        legacy_output_modes = {
            "定電流密度": "current_density",
            "固定電流密度": "current_density",
            "constant_current_density": "current_density",
            "current": "current_density",
            "定電壓": "voltage",
            "固定電壓": "voltage",
            "constant_voltage": "voltage",
        }
        raw_output_mode = str(matrix_data.get("output_mode", "current_density"))
        matrix_data["output_mode"] = legacy_output_modes.get(raw_output_mode, raw_output_mode)
        if "dark_frame_enabled" not in matrix_data and "shared_dark_enabled" in matrix_data:
            matrix_data["dark_frame_enabled"] = bool(matrix_data["shared_dark_enabled"])
        migration_ambiguous = False
        if (
            not any(
                key in matrix_data
                for key in (
                    "current_density_ma_cm2", "gains_percent", "exposures_ms"
                )
            )
            and (el_data or original_measurement_type == "el_single_current")
        ):
            legacy_points = [point for point in sweep.points if point.enabled]
            area = float((data.get("geometry") or {}).get("active_area_cm2", 0.100))
            basis = str(sweep.setpoint_basis)
            if basis in {"current", "current_density"} and legacy_points:
                densities = [
                    float(point.setpoint)
                    if basis == "current_density"
                    else float(point.setpoint) / max(area, 1e-12)
                    for point in legacy_points
                ]
                matrix_data["current_density_ma_cm2"] = list(dict.fromkeys(densities))
            elif basis == "voltage" and legacy_points:
                matrix_data["output_mode"] = "voltage"
                matrix_data["voltage_v"] = list(dict.fromkeys(
                    float(point.setpoint) for point in legacy_points
                ))
                matrix_data["current_compliance_ma"] = float(
                    sweep.current_compliance_ma
                )
            else:
                migration_ambiguous = True
                LOG.warning(
                    "Legacy voltage-driven EL points cannot be represented exactly by "
                    "the current-density Matrix; default Matrix points were retained"
                )
            if legacy_points:
                matrix_data["gains_percent"] = list(dict.fromkeys(
                    int(point.gain_percent) for point in legacy_points
                ))
                matrix_data["exposures_ms"] = list(dict.fromkeys(
                    float(point.exposure_ms) for point in legacy_points
                ))
                matrix_data["repeat"] = max(
                    1, max(int(point.frame_count) for point in legacy_points)
                )
                matrix_data["stabilization_ms"] = max(
                    0, round(max(float(point.dwell_s) for point in legacy_points) * 1000)
                )
                matrix_data["voltage_compliance_v"] = float(
                    sweep.voltage_compliance_v
                )
                combinations = (
                    len(
                        matrix_data.get("voltage_v", [])
                        if matrix_data.get("output_mode") == "voltage"
                        else matrix_data.get("current_density_ma_cm2", [])
                    )
                    * len(matrix_data["gains_percent"])
                    * len(matrix_data["exposures_ms"])
                )
                if combinations != len(legacy_points):
                    migration_ambiguous = True
                    LOG.warning(
                        "Legacy per-row EL points expanded into Matrix axes; Recipe was "
                        "migrated as draft for operator review"
                    )
        legacy_dark = data.get("dark_frames")
        if (
            isinstance(legacy_dark, dict)
            and "dark_frame_enabled" not in matrix_data
        ):
            matrix_data["dark_frame_enabled"] = bool(
                legacy_dark.get("save_master_dark", True)
            )
        raw_channels = data.get("channels")
        if isinstance(raw_channels, list):
            channels = [_dataclass_from_dict(ChannelRecipe, item) for item in raw_channels]
            if any(str(item.get("sample_id", "")).strip() for item in raw_channels):
                LOG.warning(
                    "Legacy Recipe Sample IDs were ignored; enter them in the Main Window"
                )
        else:
            # Legacy files cannot reliably supply four Sample IDs. Preserve the
            # old area only for CH1 and force review by leaving its ID empty.
            legacy_area = float((data.get("geometry") or {}).get("active_area_cm2", 0.100))
            channels = _default_channels()
            channels[0].area_cm2 = legacy_area
        legacy_states = {"草稿": "draft", "啟用": "active", "停用": "disabled"}
        legacy_polarities = {"正向為正": "positive", "正向為負": "negative"}
        legacy_directions = {
            "正向": "forward", "反向": "reverse", "雙向": "bidirectional"
        }
        legacy_compliance_actions = {"確認後繼續": "confirm", "立即中止": "abort"}
        geometry_data = dict(data.get("geometry") or {})
        geometry_data["forward_polarity"] = legacy_polarities.get(
            str(geometry_data.get("forward_polarity", "positive")),
            str(geometry_data.get("forward_polarity", "positive")),
        )
        dark_iv_data = dict(data.get("dark_iv") or {})
        dark_iv_data["direction"] = legacy_directions.get(
            str(dark_iv_data.get("direction", "forward")),
            str(dark_iv_data.get("direction", "forward")),
        )
        dark_iv_data["compliance_action"] = legacy_compliance_actions.get(
            str(dark_iv_data.get("compliance_action", "confirm")),
            str(dark_iv_data.get("compliance_action", "confirm")),
        )
        review_items = list(data.get("import_review_items", []))
        if "active_area_cm2" not in geometry_data:
            notice = tr("recipe.migration_default_area", value="0.100")
            if notice not in review_items:
                review_items.append(notice)
        if (dark_iv_data.get("return_to_zero", True) is not True
                or dark_iv_data.get("output_off_after", True) is not True
                or dark_iv_data.get("compliance_action") != "abort"):
            review_items.append(tr("recipe.migration_safe_stop"))
        dark_iv_data.update(return_to_zero=True, output_off_after=True, compliance_action="abort")
        raw_state = str(data.get("state", "draft"))
        canonical_state = legacy_states.get(raw_state, raw_state)
        return cls(
            recipe_id=str(data.get("recipe_id") or uuid4()),
            name=str(data.get("name", "未命名 Recipe")),
            description=str(data.get("description", "")),
            measurement_type=measurement_type,
            version=max(1, int(data.get("version", 1))),
            state=(
                "draft"
                if original_measurement_type == "el_single_current" or migration_ambiguous
                else canonical_state
            ),
            created_at=str(data.get("created_at", _now())),
            modified_at=str(data.get("modified_at", _now())),
            geometry=_dataclass_from_dict(GeometryRecipe, geometry_data),
            channels=channels,
            el_matrix=_dataclass_from_dict(ELMatrixRecipe, matrix_data),
            pl=PLRecipe.from_dict(data.get("pl")),
            polarity=_dataclass_from_dict(PolarityRecipe, data.get("polarity")),
            dark_iv=_dataclass_from_dict(DarkIVRecipe, dark_iv_data),
            output=_dataclass_from_dict(OutputRecipe, output_data),
            import_review_items=review_items,
        )


class RecipeStore:
    """JSON-backed Recipe repository stored in the user's application-data folder."""

    schema_version = 16

    def __init__(self, path: Path, *, recover: bool = False) -> None:
        self.path = path
        self.recipes: list[Recipe] = []
        self.load_error = ""
        try:
            self.load()
        except Exception as exc:
            if not recover:
                raise
            self.recipes = []
            self.load_error = str(exc)
            LOG.exception("Recipe recovery; original file retained: %s", self.path)

    def load(self) -> None:
        self.recipes = []
        if not self.path.exists():
            return
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("Recipe repository root must be a JSON object")
            schema = payload.get("schema_version", 1)
            if not isinstance(schema, int) or isinstance(schema, bool) or schema < 1:
                raise ValueError("schema_version must be an integer")
            if schema > self.schema_version:
                raise ValueError(
                    f"Recipe schema {schema} is newer than supported schema {self.schema_version}"
                )
            raw_recipes = payload.get("recipes")
            if not isinstance(raw_recipes, list):
                raise ValueError("recipes must be a JSON array")
            for item in raw_recipes:
                if not isinstance(item, dict):
                    raise ValueError("Every Recipe entry must be a JSON object")
            self.recipes = [Recipe.from_dict(item) for item in raw_recipes]
            ids = [recipe.recipe_id for recipe in self.recipes]
            if len(ids) != len(set(ids)):
                raise ValueError("Duplicate recipe_id values")
        except Exception as exc:
            raise RuntimeError(f"無法讀取 Recipe 檔案：{exc}") from exc

    def import_payload(self, payload: Any) -> Recipe:
        """Validate, migrate, and import one untrusted Recipe JSON payload."""

        if not isinstance(payload, dict):
            raise ValueError("匯入檔案頂層必須是 JSON object")
        schema = payload.get("schema_version")
        if not isinstance(schema, int) or isinstance(schema, bool) or schema < 1:
            raise ValueError("匯入檔案必須包含有效的整數 schema_version")
        if schema > self.schema_version:
            raise ValueError(
                f"Recipe schema_version={schema} 高於目前支援版本 {self.schema_version}，拒絕匯入"
            )
        data = payload.get("recipe")
        if not isinstance(data, dict):
            raise ValueError("匯入檔案必須包含 recipe JSON object")
        allowed = {item.name for item in fields(Recipe)} | {
            "camera", "el_sweep", "dark_frames", "smu", "safety", "hdr"
        }
        unknown = sorted(set(data) - allowed)
        if unknown:
            raise ValueError("Recipe 含有不支援欄位：" + ", ".join(unknown))
        if schema >= 15:
            deprecated_sections = sorted(
                {"camera", "el_sweep", "dark_frames", "smu", "safety"} & set(data)
            )
            if deprecated_sections:
                raise ValueError(
                    f"Recipe schema v{self.schema_version} 不可包含已移除欄位："
                    + ", ".join(deprecated_sections)
                )
            sections: tuple[tuple[str, type[Any]], ...] = (
                ("geometry", GeometryRecipe), ("el_matrix", ELMatrixRecipe), ("pl", PLRecipe),
                ("polarity", PolarityRecipe), ("dark_iv", DarkIVRecipe),
                ("output", OutputRecipe),
            )
            for section, model in sections:
                raw = data.get(section)
                if raw is None:
                    continue
                if not isinstance(raw, dict):
                    raise ValueError(f"Recipe.{section} 必須是 JSON object")
                extra = sorted(set(raw) - {item.name for item in fields(model)})
                if extra:
                    raise ValueError(
                        f"Recipe.{section} 含有不支援欄位：" + ", ".join(extra)
                    )
            raw_pl = data.get("pl") or {}
            for mode in ("oc", "sc"):
                raw = raw_pl.get(mode, {})
                if not isinstance(raw, dict):
                    raise ValueError(f"Recipe.pl.{mode} 必須是 JSON object")
                extra = sorted(set(raw) - {item.name for item in fields(PLAutoExposureRecipe)})
                if extra:
                    raise ValueError(f"Recipe.pl.{mode} 含有不支援欄位：" + ", ".join(extra))
            raw_channels = data.get("channels")
            if raw_channels is not None:
                if not isinstance(raw_channels, list):
                    raise ValueError("Recipe.channels 必須是 JSON array")
                channel_fields = {item.name for item in fields(ChannelRecipe)}
                for index, raw in enumerate(raw_channels):
                    if not isinstance(raw, dict):
                        raise ValueError(f"Recipe.channels[{index}] 必須是 JSON object")
                    extra = sorted(set(raw) - channel_fields)
                    if extra:
                        raise ValueError(
                            f"Recipe.channels[{index}] 含有不支援欄位：" + ", ".join(extra)
                        )
        important = {
            "name", "geometry", "channels", "el_matrix", "polarity", "dark_iv", "output",
        }
        review = [tr("recipe.migration_missing_section", field=key) for key in sorted(important - set(data))]
        recipe = Recipe.from_dict(data)
        recipe.recipe_id = str(uuid4())
        recipe.version = 1
        recipe.state = "draft"
        recipe.created_at = _now()
        recipe.modified_at = recipe.created_at
        recipe.import_review_items.extend(review)
        if errors := recipe.validate():
            raise ValueError("; ".join(errors))
        self.upsert(recipe)
        return recipe

    def save(self) -> None:
        self._write_recipes(self.recipes)

    def _write_recipes(self, recipes: list[Recipe]) -> None:
        payload = {
            "schema_version": self.schema_version,
            "saved_at": _now(),
            "recipes": [recipe.to_dict() for recipe in recipes],
        }
        encoded = json.dumps(payload, ensure_ascii=False, indent=2)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(self.path.suffix + ".tmp")
        try:
            temporary.write_text(encoded, encoding="utf-8")
            from .settings_recovery import preserve_damaged_settings
            preserve_damaged_settings(self.path, self.load_error)
            temporary.replace(self.path)
        finally:
            temporary.unlink(missing_ok=True)
        self.load_error = ""

    def available(self) -> list[Recipe]:
        return sorted(
            (recipe for recipe in self.recipes if recipe.is_available()),
            key=lambda recipe: recipe.name.casefold(),
        )

    def get(self, recipe_id: str) -> Recipe | None:
        return next((recipe for recipe in self.recipes if recipe.recipe_id == recipe_id), None)

    def upsert(self, recipe: Recipe) -> None:
        candidate = deepcopy(recipe)
        candidate.modified_at = _now()
        existing = self.get(recipe.recipe_id)
        updated = list(self.recipes)
        if existing is None:
            updated.append(candidate)
        else:
            index = self.recipes.index(existing)
            comparable_existing = existing.to_dict()
            comparable_new = candidate.to_dict()
            for payload in (comparable_existing, comparable_new):
                payload.pop("modified_at", None)
                payload.pop("version", None)
            if comparable_existing != comparable_new:
                candidate.version = existing.version + 1
            else:
                candidate.version = existing.version
            updated[index] = candidate
        self._write_recipes(updated)
        self.recipes = updated
        recipe.version = candidate.version
        recipe.modified_at = candidate.modified_at

    def delete(self, recipe_id: str) -> None:
        updated = [
            recipe for recipe in self.recipes if recipe.recipe_id != recipe_id
        ]
        self._write_recipes(updated)
        self.recipes = updated
