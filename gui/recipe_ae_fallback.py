"""Select measured, frame-associated settings when native AE cannot converge."""
from __future__ import annotations

import logging
from time import monotonic
from typing import Any

from .camera_recipe_ae import verify_recipe_ae_configuration, verify_recipe_ae_roi
from .scientific_dn import effective_dn_max, mean_effective_dn_roi

LOG = logging.getLogger(__name__)
CONVERGENCE_TOLERANCE_PERCENTAGE_POINTS = 5.0


def observe_ae_frame(controller: Any, pending: Any, scientific: Any, sequence: int) -> None:
    state = pending.state
    metadata = state.get("result_metadata")
    if (not pending.active or pending.event.is_set() or not metadata
            or sequence < state.get("minimum_sequence", sequence + 1)
            or controller._stream_generation != metadata["RecipeAEROIStreamGeneration"]
            or not controller._scientific_frame_validated):
        return
    frame = controller.frame_capture_metadata(sequence)
    # Native AE may update its getters before an older frame is delivered.
    # A getter must never be presented as that frame's exposure or Gain.
    if not frame.get("FrameExposureGainMetadataValid"):
        return
    exposure, gain = frame.get("FrameExposureUs"), frame.get("FrameGainPercent")
    if (exposure is None or gain is None
            or not metadata["RecipeAEMinExposureMs"] * 1000 <= exposure <= metadata["RecipeAEMaxExposureMs"] * 1000
            or not metadata["RecipeAEMinGain"] <= gain <= metadata["RecipeAEMaxGain"]):
        return
    try:
        maximum = effective_dn_max(controller._sensor_bit_depth)
        mean = mean_effective_dn_roi(scientific, controller._sensor_bit_depth, 16,
                                     controller._raw_value_alignment, *metadata["RecipeAEROI"])
    except (TypeError, ValueError, OverflowError):
        return
    target = maximum * pending.settings["auto_target_percent"] / 100
    state["valid_samples"] = state.get("valid_samples", 0) + 1
    state.setdefault("first_mean_dn", mean)
    state["last_mean_dn"] = mean
    candidate = {"exposure_us": int(exposure), "gain_percent": int(gain),
                 "mean_dn": mean, "target_dn": target, "dn_max": maximum,
                 "sequence": sequence, "timestamp_us": frame.get("FrameTimestampUs"),
                 "error_dn": abs(mean - target), "elapsed_s": monotonic() - state["started_at"]}
    state["latest_frame"] = candidate
    best = state.get("best_frame")
    if best is None or candidate["error_dn"] <= best["error_dn"]:
        state["best_frame"] = candidate


def converged_ae_frame_result(controller: Any, pending: Any) -> dict[str, Any] | None:
    """Verify effective ROI DN on a fresh frame at the locked SDK settings."""
    state = pending.state
    candidate = state.get("latest_frame")
    settings = state.get("convergence_settings")
    if (not pending.active or pending.event.is_set() or state.get("hardware_error")
            or settings is None or not candidate
            or candidate["sequence"] < state["convergence_minimum_sequence"]
            or (candidate["exposure_us"], candidate["gain_percent"]) != settings):
        return None
    metadata = dict(state["result_metadata"])
    verify_recipe_ae_roi(controller, metadata["RecipeAEROI"], metadata["RecipeAEROIStreamGeneration"])
    verify_recipe_ae_configuration(controller, metadata)
    tolerance = candidate["dn_max"] * CONVERGENCE_TOLERANCE_PERCENTAGE_POINTS / 100
    if candidate["error_dn"] > tolerance:
        return closest_ae_result(controller, pending, "SDK_CONVERGED_DN_MISMATCH")
    metadata.update({
        "RecipeAEConverged": True, "RecipeAEStatus": "Converged",
        "RecipeAEConvergedMeanEffectiveDN": candidate["mean_dn"],
        "RecipeAETargetDN": candidate["target_dn"],
        "RecipeAEDNUnit": "EffectiveDN",
        "RecipeAEConvergenceDNError": candidate["error_dn"],
        "RecipeAEConvergenceToleranceDN": tolerance,
        "RecipeAEConvergedFrameSequence": candidate["sequence"],
        "RecipeAEConvergedFrameTimestampUs": candidate["timestamp_us"],
    })
    return {"exposure_us": settings[0], "gain_percent": settings[1], "metadata": metadata}


def closest_ae_result(controller: Any, pending: Any, reason: str) -> dict[str, Any] | None:
    """Owner-thread only. A hard error or invalid settings must propagate."""
    state = pending.state
    candidate = state.get("best_frame")
    if not candidate or not pending.active or pending.event.is_set() or state.get("hardware_error"):
        return None
    metadata = dict(state["result_metadata"])
    controller._disable_sdk_auto_exposure(require_readback=True)
    verify_recipe_ae_roi(controller, metadata["RecipeAEROI"], metadata["RecipeAEROIStreamGeneration"])
    verify_recipe_ae_configuration(controller, metadata)
    camera = controller._camera
    camera.put_ExpoTime(candidate["exposure_us"])
    camera.put_ExpoAGain(candidate["gain_percent"])
    actual = (int(camera.get_ExpoTime()), int(camera.get_ExpoAGain()))
    expected = (candidate["exposure_us"], candidate["gain_percent"])
    if actual != expected:
        raise RuntimeError(f"Recipe AE fallback Exposure/Gain readback mismatch: expected={expected}, actual={actual}")
    metadata.update({
        "RecipeAEConverged": False, "RecipeAEStatus": "FallbackClosestDN",
        "RecipeAEFallbackReason": reason, "RecipeAETargetDN": candidate["target_dn"],
        "RecipeAEBestMeanDN": candidate["mean_dn"], "RecipeAEBestDNError": candidate["error_dn"],
        "RecipeAEBestFrameSequence": candidate["sequence"],
        "RecipeAEBestFrameTimestampUs": candidate["timestamp_us"],
        "RecipeAEBestExposureUs": candidate["exposure_us"],
        "RecipeAEBestGainPercent": candidate["gain_percent"],
        "RecipeAEBestElapsedSeconds": candidate["elapsed_s"],
        "RecipeAEValidSampleCount": state["valid_samples"],
        "RecipeAEFirstMeanDN": state["first_mean_dn"], "RecipeAELastMeanDN": state["last_mean_dn"],
        "RecipeAERawDNDeclined": state["last_mean_dn"] < state["first_mean_dn"],
        "RecipeAEDNComparisonMeaning": "Unnormalized frame DN; exposure/gain may differ; not illumination decay",
    })
    LOG.warning("RECIPE_AE_FALLBACK_CLOSEST_DN %s", metadata)
    return {"exposure_us": actual[0], "gain_percent": actual[1], "metadata": metadata}
