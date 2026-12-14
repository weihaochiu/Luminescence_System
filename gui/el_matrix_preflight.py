from __future__ import annotations

"""Aggregated, side-effect-minimal EL Matrix preflight validation."""

import shutil
from pathlib import Path
from typing import Any, Mapping
from uuid import uuid4

from core.i18n import tr

from .el_matrix_plan import ELMatrixPlan
from .measurement_execution_plan import effective_matrix_capture_axes
from .recipe_store import Recipe


def estimate_required_bytes(
    recipe: Recipe,
    width: int,
    height: int,
    *,
    global_safety: Any | None = None,
    channel_rois: Mapping[str, Any] | None = None,
) -> int:
    pixels = max(1, int(width)) * max(1, int(height))
    plan = ELMatrixPlan(
        recipe,
        global_safety=global_safety,
    )
    counts = plan.capture_counts()
    captures = counts["overall"]
    # RAW TIFF + annotated JPEG + metadata and manifest allowance.
    per_capture = pixels * 6 + 16_384
    if recipe.output.export_pixel_csv:
        selected = sum((
            recipe.output.pixel_csv_raw,
            recipe.output.pixel_csv_dark_corrected,
            recipe.output.pixel_csv_exposure_normalized,
        ))
        per_capture += pixels * 36 * selected
    if channel_rois is None:
        return int(captures * per_capture * 1.10)
    from .recipe_roi import validate_channel_rois
    rois = validate_channel_rois(
        channel_rois, [channel.channel for channel in recipe.enabled_channels()], width, height,
    )
    # One physical Shared Dark produces a cropped file set for EVERY channel.
    # Include those additional files rather than estimating acquisition count
    # alone, even when ROIs overlap or each covers the entire source image.
    products_per_channel = counts["el_per_channel"] + plan.pl_per_channel + counts["shared_dark"]
    bytes_per_pixel = 6
    if recipe.output.export_pixel_csv:
        bytes_per_pixel += 36 * selected
    return int(sum(
        products_per_channel * (roi[2] * roi[3] * bytes_per_pixel + 16_384)
        for roi in rois.values()
    ) * 1.10)


def collect_preflight_errors(
    recipe: Recipe,
    *,
    smu_metadata: Mapping[str, Any],
    smu_output_confirmed_off: bool,
    relay_connected: bool,
    relay_settings: Any,
    camera_connected: bool,
    camera_snapshot: Mapping[str, Any],
    current_camera: Mapping[str, Any],
    output_root: str | Path,
    global_safety: Any | None = None,
    light_metadata: Mapping[str, Any] | None = None,
    sample_ids: Mapping[str, str] | None = None,
) -> list[str]:
    errors = list(recipe.validate(global_safety))
    if errors:
        return errors
    if recipe.pl.enabled:
        light = light_metadata or {}
        if (not light.get("connected") or light.get("mode_readback") not in {"H", "L"}
                or len(light.get("brightness_readback", [])) != 4
                or any(value is None for value in light.get("brightness_readback", []))):
            errors.append(tr("recipe.pl.validation.light_disconnected"))
        from .recipe_pl import validate_pl_camera
        errors.extend(validate_pl_camera(recipe, dict(current_camera)))
    if not smu_metadata.get("connected"):
        errors.append(tr("preflight.smu_disconnected"))
    if not smu_metadata.get("supported"):
        errors.append(tr("preflight.smu_unsupported"))
    manufacturer = str(smu_metadata.get("manufacturer", "")).casefold()
    model = str(smu_metadata.get("model", "")).casefold()
    if "keysight" not in manufacturer or not model.startswith("b29"):
        errors.append(tr("preflight.smu_identity_mismatch", manufacturer=smu_metadata.get("manufacturer", ""),
                         model=smu_metadata.get("model", "")))
    if not smu_output_confirmed_off:
        errors.append(tr("preflight.smu_off_unconfirmed"))

    if not relay_connected:
        errors.append(tr("preflight.relay_disconnected"))
    try:
        errors.extend(tr("preflight.relay_settings", detail=item) for item in relay_settings.validate())
        mapping = dict(relay_settings.smu_output_channels)
        expected = {f"Ch{index}" for index in range(1, 5)}
        if set(mapping) != expected or len(set(mapping.values())) != 4:
            errors.append(tr("preflight.relay_mapping_invalid", mapping=mapping))
        white = relay_settings.group("white_light")
        if white is None or not white.enabled:
            errors.append(tr("preflight.white_light_missing"))
        elif set(mapping.values()) & set(white.members):
            errors.append(tr("preflight.relay_mapping_overlap", channels=sorted(set(mapping.values()) & set(white.members))))
    except Exception as exc:
        errors.append(tr("preflight.relay_mapping_unverified", detail=exc))

    if recipe.el_matrix.enabled or recipe.pl.modes():
        if not camera_connected:
            errors.append(tr("preflight.camera_disconnected"))
        if current_camera.get("ScientificMeasurementReady") is not True:
            errors.append(tr("preflight.camera_scientific_unverified"))
        exposure_range = current_camera.get("exposure_range_us")
        gain_range = current_camera.get("gain_range")
        axes = effective_matrix_capture_axes(recipe)
        if (recipe.el_matrix.enabled and recipe.el_matrix.exposure_mode == "auto") or recipe.pl.modes():
            if (current_camera.get("AutoExposureROIVerified") is not True
                    or current_camera.get("SDKAutoExposurePolicy") is None
                    or current_camera.get("AutoExposureMinGain") is None
                    or current_camera.get("AutoExposureMaxGain") is None):
                errors.append(tr("recipe.validation.ae_capability"))
        if not exposure_range:
            errors.append(tr("preflight.camera_exposure_capability_missing"))
        else:
            low, high = float(exposure_range[0]), float(exposure_range[1])
            if recipe.el_matrix.enabled and recipe.el_matrix.exposure_mode == "auto":
                from .recipe_ae_stops import native_baseline_range_us
                try:
                    native_baseline_range_us(recipe.el_matrix.auto_exposure_stops,
                                      recipe.el_matrix.auto_max_exposure_ms, exposure_range)
                except ValueError:
                    errors.append(tr("recipe.validation.auto_stops"))
            if any(not low <= value * 1000.0 <= high for value in axes.exposures_ms):
                errors.append(tr("preflight.camera_exposure_out_of_range", low=f"{low:g}", high=f"{high:g}",
                                 actual=", ".join(f"{value * 1000:g}" for value in axes.exposures_ms
                                                  if not low <= value * 1000 <= high)))
        if not gain_range:
            errors.append(tr("preflight.camera_gain_capability_missing"))
        else:
            low, high = int(gain_range[0]), int(gain_range[1])
            if recipe.el_matrix.enabled and recipe.el_matrix.exposure_mode == "auto":
                from .camera_exposure import SDK_AUTO_EXPOSURE_MAX_GAIN_PERCENT
                high = min(high, SDK_AUTO_EXPOSURE_MAX_GAIN_PERCENT)
            if any(not low <= value <= high for value in axes.gains_percent):
                errors.append(tr("preflight.camera_gain_out_of_range", low=low, high=high,
                                 actual=", ".join(str(value) for value in axes.gains_percent
                                                  if not low <= value <= high)))
        for key in ("ResolutionId", "Resolution", "PixelFormat", "BitDepth", "ContainerDtype"):
            if current_camera.get(key) != camera_snapshot.get(key):
                errors.append(tr("preflight.camera_snapshot_mismatch", key=key, snapshot=repr(camera_snapshot.get(key)), current=repr(current_camera.get(key))))

    root = Path(output_root)
    errors.extend(validate_output_names(sample_ids or {}, root))
    try:
        root.mkdir(parents=True, exist_ok=True)
        probe = root / f".el_matrix_preflight_{uuid4().hex}.tmp"
        probe.write_bytes(b"preflight")
        probe.unlink()
        required = estimate_required_bytes(
            recipe,
            int(camera_snapshot.get("ImageWidth", 0)),
            int(camera_snapshot.get("ImageHeight", 0)),
            global_safety=global_safety,
            channel_rois=camera_snapshot.get("ChannelROIs"),
        )
        available = shutil.disk_usage(root).free
        if available < required:
            errors.append(tr("preflight.disk_space_insufficient",
                             path=str(root.resolve()), required=required, available=available,
                             required_gib=f"{required / 1024**3:.2f}",
                             available_gib=f"{available / 1024**3:.2f}",
                             shortfall_gib=f"{(required - available) / 1024**3:.2f}"))
    except Exception as exc:
        errors.append(tr("preflight.output_unwritable", path=str(root.resolve()), detail=exc))
    # Keep the dialog useful: report each unique blocker exactly once.
    return list(dict.fromkeys(errors))


def validate_output_names(sample_ids: Mapping[str, str], output_root: str | Path) -> list[str]:
    from .measurement_output import sanitize_filename
    messages = []
    root = str(Path(output_root).resolve())
    for channel, sample_id in sample_ids.items():
        if not isinstance(sample_id, str) or not sample_id.strip():
            messages.append(tr("preflight.sample_name_invalid", channel=channel))
            continue
        safe = sanitize_filename(sample_id)
        # Include run ID, channel folder, repeated sample in filename, numeric
        # axes, ROI suffix and longest derived Pixel CSV suffix.
        if len(safe) > 80 or len(root) + 2 * len(safe) + 145 >= 260:
            messages.append(tr("preflight.sample_path_long", channel=channel, sample=sample_id))
    return messages


def collect_preflight_warnings(recipe: Recipe, *, max_recipe_time_s=1800.0,
                               max_output_time_s=600.0, global_safety=None) -> list[str]:
    estimate = ELMatrixPlan(recipe, global_safety=global_safety).estimate()
    messages = []
    if estimate.total_time_s > max_recipe_time_s:
        messages.append(tr("preflight.recipe_watchdog_warning", estimate=f"{estimate.total_time_s:.1f}", limit=f"{max_recipe_time_s:g}"))
    longest = max(estimate.output_on_per_setpoint_s, estimate.dark_iv_per_channel_s if recipe.dark_iv.enabled else 0,
                  recipe.pl.light_stabilization_s if recipe.pl.modes() else 0)
    if recipe.el_matrix.dark_frame_enabled:
        from .recipe_ae_stops import upper_exposures_ms
        for _mode, settings in recipe.pl.modes():
            captures = len(settings.auto_exposure_stops) * settings.repeat
            capture_s = sum(upper_exposures_ms(settings.auto_exposure_stops,
                            settings.auto_max_exposure_ms)) / 1000 * settings.repeat
            # After Dark the watchdog starts at light ON, before routing and
            # circuit settling; this is a distinct interval from initial AE.
            restored_on = (recipe.pl.light_stabilization_s + recipe.pl.circuit_stabilization_s
                           + recipe.el_matrix.estimated_routing_transition_s + capture_s
                           + captures * recipe.el_matrix.estimated_capture_overhead_s)
            longest = max(longest, restored_on)
    if longest > max_output_time_s:
        messages.append(tr("preflight.output_watchdog_warning", estimate=f"{longest:.1f}", limit=f"{max_output_time_s:g}"))
    return messages
