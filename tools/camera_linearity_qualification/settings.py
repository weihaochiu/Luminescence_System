from __future__ import annotations

from dataclasses import asdict, dataclass
import json
import math
from pathlib import Path
from typing import Any


CRITERIA_VERSION = "1.0.0"


@dataclass(frozen=True)
class QualificationCriteria:
    version: str = CRITERIA_VERSION
    pilot_low_dn: float = 200.0
    pilot_high_dn: float = 2000.0
    pilot_middle_low_dn: float = 200.0
    pilot_middle_high_dn: float = 2000.0
    pilot_required_middle_points: int = 3
    early_stop_consecutive: int = 2
    early_stop_median_dn: float = 2200.0
    early_stop_p99_dn: float = 4000.0
    early_stop_saturated_fraction: float = 0.001
    capture_timeout_multiplier: float = 1.5
    capture_timeout_overhead_s: float = 3.0
    compression_ratio: float = 0.95
    low_snr_dn: float = 20.0
    excellent_r2: float = 0.9995
    excellent_max_residual_percent: float = 1.0
    good_r2: float = 0.999
    good_max_residual_percent: float = 2.0
    acceptable_r2: float = 0.995
    acceptable_max_residual_percent: float = 5.0
    pass_min_linear_points: int = 5
    pass_r2: float = 0.999
    pass_max_residual_percent: float = 2.0
    repeat_cv_max_percent: float = 2.0
    temperature_span_max_c: float = 5.0
    saturation_warning_fraction: float = 0.95
    saturation_reject_fraction: float = 0.98
    hot_pixel_fraction_of_full_scale: float = 0.98
    transition_first_frame_deviation_percent: float = 10.0
    transition_nonmonotonic_tolerance_percent: float = 2.0
    dark_preview_light_ratio_max: float = 0.25
    dark_preview_absolute_max_dn: float = 200.0
    hdr_median_error_max_percent: float = 3.0
    hdr_p95_error_max_percent: float = 10.0
    hdr_min_overlap_fraction: float = 0.05

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "QualificationCriteria":
        if not isinstance(payload, dict):
            raise ValueError("Qualification criteria must be an object")
        known = cls.__dataclass_fields__
        if set(payload) - set(known):
            raise ValueError("Unknown qualification criteria fields")
        for key, value in payload.items():
            default = known[key].default
            if key == "version":
                if value != CRITERIA_VERSION:
                    raise ValueError("Unsupported qualification criteria version")
                continue
            if (isinstance(value, bool) or not isinstance(value, (int, float))
                    or not math.isfinite(value) or value <= 0
                    or (isinstance(default, int) and not isinstance(value, int))):
                raise ValueError(f"Invalid qualification criterion: {key}")
            if ("fraction" in key or key.endswith("_r2") or key in {"compression_ratio", "dark_preview_light_ratio_max"}) and value > 1:
                raise ValueError(f"Criterion must be in (0, 1]: {key}")
            if key.endswith("_percent") and value > 100:
                raise ValueError(f"Criterion must not exceed 100 percent: {key}")
        result = cls(**payload)
        if (result.pilot_low_dn >= result.pilot_high_dn
                or result.pilot_middle_low_dn >= result.pilot_middle_high_dn
                or result.saturation_warning_fraction >= result.saturation_reject_fraction
                or not result.acceptable_r2 <= result.good_r2 <= result.excellent_r2
                or not result.excellent_max_residual_percent <= result.good_max_residual_percent <= result.acceptable_max_residual_percent):
            raise ValueError("Inconsistent qualification criteria bounds")
        return result

    @classmethod
    def load(cls, path: str | Path) -> "QualificationCriteria":
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))

    def save(self, path: str | Path) -> None:
        from .capture_manifest import atomic_write_json
        atomic_write_json(Path(path), self.to_dict())
