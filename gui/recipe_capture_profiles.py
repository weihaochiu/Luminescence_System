"""Shared EL/PL validation of an AE result before any formal capture."""
import math
from .recipe_ae_stops import baseline_range_us, bracket_exposures_us
from .camera_exposure import SDK_AUTO_EXPOSURE_MAX_GAIN_PERCENT


def resolve_capture_profiles(settings, result):
    try:
        gain, baseline = result["gain_percent"], result["exposure_us"]
        if any(isinstance(value, bool) or not isinstance(value, (int, float))
               or not math.isfinite(value) or int(value) != value for value in (gain, baseline)):
            raise ValueError("Exposure/Gain must be finite integers")
        gain, baseline = int(gain), int(baseline)
        if not 100 <= gain <= SDK_AUTO_EXPOSURE_MAX_GAIN_PERCENT or baseline <= 0:
            raise ValueError("Exposure/Gain outside acquisition limits")
        if settings.auto_gain_mode == "fixed" and gain != settings.auto_gain_percent:
            raise ValueError("Fixed gain mismatch")
        metadata = result["metadata"]
        if not isinstance(metadata, dict):
            raise ValueError("AE metadata must be an object")
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        raise RuntimeError(f"Recipe AE returned invalid Exposure/Gain: {exc}") from exc
    minimum, maximum = baseline_range_us(settings.auto_exposure_stops, settings.auto_max_exposure_ms)
    if not minimum <= baseline <= maximum:
        raise RuntimeError("Recipe AE baseline cannot accommodate the requested Stop list")
    bracket = bracket_exposures_us(baseline, settings.auto_exposure_stops)
    profiles = tuple((gain, value / 1000) for value in bracket)
    condition_metadata = {
        profile: {**metadata, "RecipeAEBaselineExposureUs": baseline, "RecipeAEStop": stop}
        for profile, stop in zip(profiles, settings.auto_exposure_stops)
    }
    return bracket, profiles, condition_metadata
