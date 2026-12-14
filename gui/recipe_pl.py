"""Independent PL-OC/SC acquisition settings and their validation."""
from __future__ import annotations

from dataclasses import dataclass, field, fields
import math
from typing import Any

from core.i18n import tr
from .camera_exposure import OFFICIAL_EXPOSURE_MIN_US, OFFICIAL_EXPOSURE_MAX_US
from .recipe_ae_stops import baseline_range_us, bracket_exposures_us
from .settings_validation import model_errors


@dataclass
class PLAutoExposureRecipe:
    enabled: bool = True
    auto_gain_mode: str = "auto"
    auto_gain_percent: int = 100
    auto_target_percent: int = 50
    auto_max_exposure_ms: float = 15000.0
    auto_timeout_s: float = 120.0
    auto_exposure_stops: list[float] = field(default_factory=lambda: [0.0])
    repeat: int = 1
    capture_timeout_s: float = 20.0


@dataclass
class PLRecipe:
    enabled: bool = False
    light_channel: int = 1
    light_intensity: int = 128
    light_stabilization_s: float = 1.0
    circuit_stabilization_s: float = 1.0
    voltage_protection_v: float = 3.0
    current_compliance_ma: float = 20.0
    oc: PLAutoExposureRecipe = field(default_factory=PLAutoExposureRecipe)
    sc: PLAutoExposureRecipe = field(default_factory=PLAutoExposureRecipe)

    def modes(self) -> tuple[tuple[str, PLAutoExposureRecipe], ...]:
        if not self.enabled:
            return ()
        return tuple((name, settings) for name, settings in (("PL_OC", self.oc), ("PL_SC", self.sc))
                     if settings.enabled)

    @classmethod
    def from_dict(cls, data: Any) -> "PLRecipe":
        if data is None:
            return cls()
        if not isinstance(data, dict):
            raise ValueError("PL settings must be a JSON object")
        values = {key: value for key, value in data.items()
                  if key in {item.name for item in fields(cls)} - {"oc", "sc"}}
        mode_keys = {item.name for item in fields(PLAutoExposureRecipe)}
        for name in ("oc", "sc"):
            raw = data.get(name, {})
            if not isinstance(raw, dict):
                raise ValueError(f"PL {name.upper()} settings must be a JSON object")
            values[name] = PLAutoExposureRecipe(**{key: value for key, value in raw.items() if key in mode_keys})
        return cls(**values)

    def validate(self, safety: Any = None) -> list[str]:
        errors = model_errors(self, path="pl")
        if errors:
            return errors
        if type(self.enabled) is not bool:
            errors.append(tr("recipe.pl.validation.enabled"))
        if not self.enabled:
            return errors
        if type(self.light_channel) is not int or not 1 <= self.light_channel <= 4:
            errors.append(tr("recipe.pl.validation.channel"))
        if type(self.light_intensity) is not int or not 0 <= self.light_intensity <= 255:
            errors.append(tr("recipe.pl.validation.intensity"))
        for value in (self.light_stabilization_s, self.circuit_stabilization_s):
            if not finite_number(value) or not 0 <= value <= 3600:
                errors.append(tr("recipe.pl.validation.wait"))
                break
        voltage_max = float(getattr(safety, "maximum_voltage_v", 5.0))
        current_max = float(getattr(safety, "maximum_current_compliance_a", 0.050)) * 1000
        if not finite_number(self.voltage_protection_v) or not 0 < self.voltage_protection_v <= voltage_max:
            errors.append(tr("recipe.pl.validation.voltage"))
        if not finite_number(self.current_compliance_ma) or not 0 < self.current_compliance_ma <= current_max:
            errors.append(tr("recipe.pl.validation.current"))
        if not self.modes():
            errors.append(tr("recipe.pl.validation.mode"))
        for name, settings in (("PL_OC", self.oc), ("PL_SC", self.sc)):
            if type(settings.enabled) is not bool:
                errors.append(tr("recipe.pl.validation.enabled"))
            if settings.enabled:
                errors.extend(tr("recipe.pl.validation.detail", mode=name, detail=error)
                              for error in validate_auto_settings(settings))
        return errors


def finite_number(value: Any) -> bool:
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def validate_pl_camera(recipe: Any, camera: dict[str, Any]) -> list[str]:
    if not recipe.pl.modes():
        return []
    errors: list[str] = []
    exposure_range, gain_range = camera.get("exposure_range_us"), camera.get("gain_range")
    from .recipe_ae_stops import native_baseline_range_us
    from .camera_exposure import SDK_AUTO_EXPOSURE_MAX_GAIN_PERCENT
    for name, settings in recipe.pl.modes():
        try:
            if not exposure_range:
                raise ValueError("No exposure capabilities")
            native_baseline_range_us(settings.auto_exposure_stops, settings.auto_max_exposure_ms, exposure_range)
        except (TypeError, ValueError):
            errors.append(tr("recipe.pl.validation.detail", mode=name, detail=tr("recipe.validation.auto_stops")))
        if not gain_range:
            errors.append(tr("recipe.pl.validation.detail", mode=name, detail=tr("preflight.camera_gain_capability_missing")))
        elif settings.auto_gain_mode == "fixed" and not gain_range[0] <= settings.auto_gain_percent <= min(gain_range[1], SDK_AUTO_EXPOSURE_MAX_GAIN_PERCENT):
            errors.append(tr("recipe.pl.validation.detail", mode=name, detail=tr("recipe.validation.auto_gain")))
    return errors


def validate_auto_settings(settings: Any) -> list[str]:
    """Validate only an enabled mode; inactive values remain saved untouched."""
    errors: list[str] = []
    try:
        _minimum, maximum = baseline_range_us(settings.auto_exposure_stops, settings.auto_max_exposure_ms)
        bracket_exposures_us(maximum, settings.auto_exposure_stops)
    except (TypeError, ValueError, OverflowError):
        errors.append(tr("recipe.validation.auto_stops"))
    if settings.auto_gain_mode not in {"auto", "fixed"}:
        errors.append(tr("recipe.validation.auto_gain_mode"))
    if settings.auto_gain_mode == "fixed" and (
            type(settings.auto_gain_percent) is not int or not 100 <= settings.auto_gain_percent <= 65535):
        errors.append(tr("recipe.validation.auto_gain"))
    if type(settings.auto_target_percent) is not int or settings.auto_target_percent not in (20, 30, 40, 50, 60, 70, 80):
        errors.append(tr("recipe.validation.auto_target"))
    valid_ceiling = (finite_number(settings.auto_max_exposure_ms)
                     and OFFICIAL_EXPOSURE_MIN_US <= settings.auto_max_exposure_ms * 1000 <= OFFICIAL_EXPOSURE_MAX_US)
    if not valid_ceiling:
        errors.append(tr("recipe.validation.auto_max_exposure"))
    if (not finite_number(settings.auto_timeout_s) or settings.auto_timeout_s <= 0
            or (valid_ceiling and settings.auto_timeout_s <= settings.auto_max_exposure_ms / 1000)):
        errors.append(tr("recipe.validation.auto_timeout"))
    if type(settings.repeat) is not int or settings.repeat < 1:
        errors.append(tr("recipe.validation.repeat"))
    if not finite_number(settings.capture_timeout_s) or settings.capture_timeout_s <= 0:
        errors.append(tr("recipe.validation.capture_timeout_positive"))
    elif valid_ceiling and settings.capture_timeout_s < settings.auto_max_exposure_ms / 1000:
        errors.append(tr("recipe.validation.capture_timeout_exposure"))
    return errors
