from __future__ import annotations

"""RAW TIFF and bottom-footer JPEG output for EL Matrix captures."""

import csv
import hashlib
import json
import math
import re
import os
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

import numpy as np
import tifffile
from PIL import Image, ImageDraw, ImageFont
from PySide6.QtGui import QImage

from core.i18n import tr

from .scientific_dn import effective_dn_to_uint8
from .image_colorbar import GrayscaleColorbar
from .numeric import format_voltage_number
from .output_atomic import atomic_output_path, atomic_csv, atomic_json


INVALID_FILENAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')


def sanitize_filename(value: str, fallback: str = "sample") -> str:
    safe = INVALID_FILENAME.sub("_", value.strip()).rstrip(". ")
    if safe.split(".", 1)[0].upper() in {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}:
        safe = "_" + safe
    return safe or fallback


def _number(value: float | int | None, decimals: int = 3) -> str:
    if value is None or not math.isfinite(float(value)):
        return "N/A"
    rendered = f"{float(value):,.{decimals}f}".rstrip("0").rstrip(".")
    return "0" if rendered in {"-0", ""} else rendered


def format_el_footer(metadata: dict[str, Any]) -> tuple[str, str, str]:
    if metadata.get("MeasurementType") in {"PL_OC", "PL_SC"}:
        electrical = (metadata["MeasurementType"].replace("_", "-")
                      + f" | Light CH{metadata['PLLightChannel']}={metadata['PLLightIntensity']}")
    elif metadata.get("OutputMode", "current_density") == "voltage":
        electrical = f"V={format_voltage_number(metadata['SetVoltageV'])} V"
    else:
        density = metadata.get(
            "SetCurrentDensityMaCm2", metadata.get("CommandedCurrentDensity")
        )
        electrical = f"J={_number(density)} mA/cm²"
    requested_exposure = _number(metadata["Exposure"], 3)
    actual_exposure = _number(metadata.get("ActualExposureMs"), 3)
    exposure_text = tr(
        "measurement.footer_exposure_requested", requested=requested_exposure
    )
    if metadata.get("ExposureVerificationSource") == "RealExposureReadback+SoftwareTrigger":
        exposure_text = tr(
            "measurement.footer_exposure_readback", requested=requested_exposure, actual=actual_exposure
        )
    elif actual_exposure != "N/A" and actual_exposure != requested_exposure:
        exposure_text = tr(
            "measurement.footer_exposure_actual",
            requested=requested_exposure,
            actual=actual_exposure,
        )
    return (
        f"Sample ID: {metadata['SampleID']}",
        f"{metadata['Channel']}" + (f" / {metadata['ROIId']}" if metadata.get("ROIId") else "") + f" | {electrical} | "
        f"Gain={int(metadata['Gain'])}% | {exposure_text} | "
        f"Repeat={metadata['RepeatIndex']}/{metadata['RepeatTotal']}",
        f"Measured (physical SMU, after exposure): I={_number(metadata.get('MeasuredCurrentMa'))} mA | "
        f"V={_number(metadata.get('MeasuredVoltage'), 3)} V | "
        f"Camera={_number(metadata.get('CameraTemperature'), 1)} °C | {metadata['Timestamp']}",
    )


def format_dark_footer(metadata: dict[str, Any]) -> tuple[str, str, str]:
    channels = ", ".join(metadata["ApplicableChannels"])
    requested_exposure = _number(metadata["Exposure"], 3)
    actual_exposure = _number(metadata.get("ActualExposureMs"), 3)
    exposure_text = tr(
        "measurement.footer_exposure_requested", requested=requested_exposure
    )
    if metadata.get("ExposureVerificationSource") == "RealExposureReadback+SoftwareTrigger":
        exposure_text = tr(
            "measurement.footer_exposure_readback", requested=requested_exposure, actual=actual_exposure
        )
    elif actual_exposure != "N/A" and actual_exposure != requested_exposure:
        exposure_text = tr(
            "measurement.footer_exposure_actual",
            requested=requested_exposure,
            actual=actual_exposure,
        )
    return (
        f"Shared Dark | Applicable Channels: {channels}" +
        (f" | {metadata['ROIId']}" if metadata.get("ROIId") else ""),
        f"Gain={int(metadata['Gain'])}% | {exposure_text} | "
        f"Repeat={metadata['RepeatIndex']}/{metadata['RepeatTotal']}",
        f"Camera={_number(metadata.get('CameraTemperature'), 1)} °C | {metadata['Timestamp']}",
    )


def footer_layout(width: int, height: int, lines: Iterable[str]):
    """Fit the visual footer to ROI geometry without resizing scientific pixels.

    Very small ROIs cannot carry all metadata legibly. Bound footer height to
    30% (32 px minimum), abbreviating only this visual copy when necessary.
    """
    lines = tuple(str(line) for line in lines)
    probe = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    padding = max(1, min(16, round(width * .015), round(height * .03)))
    available = max(0, width - 2 * padding)
    budget = max(32, round(height * .30))
    target = max(8, min(48, round(width / 85), round(height / 12)))

    def load_font(size):
        for name in ("arial.ttf", "DejaVuSans.ttf"):
            try:
                return ImageFont.truetype(name, size)
            except OSError:
                pass
        return ImageFont.load_default()

    def fits(text, font):
        box = probe.textbbox((0, 0), text, font=font)
        return box[2] - box[0] <= available

    def wrap(line, font):
        result = []
        while line:
            if fits(line, font):
                result.append(line)
                break
            low, high = 0, len(line)
            while low < high:
                mid = (low + high + 1) // 2
                if fits(line[:mid], font):
                    low = mid
                else:
                    high = mid - 1
            if low == 0:
                break
            boundary = line.rfind(" ", 0, low + 1)
            split = boundary if boundary > low // 2 else low
            result.append(line[:split].rstrip())
            line = line[split:].lstrip()
        return result or [""]

    for size in range(target, 7, -1):
        font = load_font(size)
        line_gap = max(1, size // 5)
        box = probe.textbbox((0, 0), "Ag國µ²", font=font)
        line_height = max(1, box[3] - box[1])
        max_rows = max(1, (budget - 2 * padding + line_gap) // (line_height + line_gap))
        wrapped = [row for line in lines for row in wrap(line, font)]
        if len(wrapped) <= max_rows:
            break
    if len(wrapped) > max_rows:
        # Keep each original metadata line represented when there is room;
        # full precision and complete strings always remain in JSON.
        wrapped = list(lines) if max_rows >= len(lines) else wrapped[:max_rows]
        wrapped = wrapped[:max_rows]
    visible = []
    for line in wrapped:
        if not fits(line, font):
            while line and not fits(line.rstrip() + "…", font):
                line = line[:-1]
            line = line.rstrip() + "…" if fits("…", font) else ""
        visible.append(line)
    footer_height = 2 * padding + len(visible) * line_height + max(0, len(visible) - 1) * line_gap
    return font, visible, padding, line_height, line_gap, footer_height


def annotated_jpeg_image(
    raw: Image.Image, lines: Iterable[str], *, colorbar: GrayscaleColorbar | None = None,
) -> Image.Image:
    source = raw.copy()
    display = colorbar.append_to(source) if colorbar is not None else source
    font, visible, padding, line_height, line_gap, footer_height = footer_layout(
        display.width, source.height, lines,
    )
    annotated = Image.new("RGB", (display.width, display.height + footer_height), (88, 88, 88))
    annotated.paste(display, (0, 0))
    draw = ImageDraw.Draw(annotated)
    y = display.height + padding
    for line in visible:
        box = draw.textbbox((0, 0), line, font=font)
        draw.text((padding - box[0], y - box[1]), line, fill=(255, 255, 255), font=font)
        y += line_height + line_gap
    return annotated


@dataclass(frozen=True)
class SavedCapture:
    tiff_path: Path | None
    png_path: Path | None
    jpeg_path: Path | None
    footer_jpeg_path: Path | None
    metadata_path: Path
    file_hashes: dict[str, str]


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_mono_array_csv_atomic(
    path: Path, array: np.ndarray, *, value_header: str = "DN"
) -> None:
    """Atomically write an H×W scientific array without image conversion."""

    values = np.asarray(array)
    if values.ndim != 2:
        raise ValueError("Scientific Pixel CSV requires an H×W mono array")
    if not value_header or value_header in {"x", "y"}:
        raise ValueError("Pixel CSV value header must identify the scientific value")
    path.parent.mkdir(parents=True, exist_ok=True)
    with atomic_output_path(path) as temporary:
        with temporary.open("w", newline="", encoding="utf-8-sig") as stream:
            writer = csv.writer(stream)
            writer.writerow(("y", "x", value_header))
            for y in range(values.shape[0]):
                for x in range(values.shape[1]):
                    writer.writerow((y, x, values[y, x].item()))


def save_pixel_csv_products(
    raw_array: np.ndarray,
    output_stem: Path,
    output_options: Any,
    *,
    dark_array: np.ndarray | None = None,
    exposure_ms: float,
) -> dict[str, str]:
    """Array-only helper retained for focused tests and offline tooling."""

    if not output_options.export_pixel_csv:
        return {}
    raw = np.asarray(raw_array)
    if raw.dtype != np.uint16 or raw.ndim != 2:
        raise TypeError("Raw Pixel CSV requires a uint16 H×W scientific array")
    dark = None if dark_array is None else np.asarray(dark_array)
    if dark is not None and (dark.dtype != np.uint16 or dark.shape != raw.shape):
        raise TypeError("Shared Dark must be a shape-matched uint16 H×W array")
    corrected = None if dark is None else raw.astype(np.int32) - dark.astype(np.int32)
    paths: dict[str, str] = {}
    if output_options.pixel_csv_raw:
        target = output_stem.with_name(output_stem.name + "_pixels_raw.csv")
        write_mono_array_csv_atomic(target, raw, value_header="DN")
        paths["RAW"] = str(target)
    if output_options.pixel_csv_dark_corrected:
        if corrected is None:
            raise RuntimeError("Dark-corrected Pixel CSV requires a matching Shared Dark frame")
        target = output_stem.with_name(output_stem.name + "_pixels_dark_corrected.csv")
        write_mono_array_csv_atomic(target, corrected, value_header="DarkCorrectedDN")
        paths["DarkCorrected"] = str(target)
    if output_options.pixel_csv_exposure_normalized:
        if corrected is None:
            raise RuntimeError("Exposure-normalized Pixel CSV requires a matching Shared Dark frame")
        if float(exposure_ms) <= 0:
            raise ValueError("Exposure normalization requires exposure_ms > 0")
        target = output_stem.with_name(output_stem.name + "_pixels_exposure_normalized.csv")
        write_mono_array_csv_atomic(
            target,
            corrected.astype(np.float64) / float(exposure_ms),
            value_header="DN_per_ms",
        )
        paths["ExposureNormalized"] = str(target)
    return paths


def scientific_to_visualization(
    scientific_image: np.ndarray,
    sensor_bit_depth: int,
    raw_value_alignment: str,
) -> Image.Image:
    """Create an 8-bit display copy without mutating the scientific source."""

    source = np.asarray(scientific_image)
    if source.dtype != np.uint16:
        raise TypeError("Scientific camera source must use a uint16 container")
    bit_depth = int(sensor_bit_depth)
    if not 1 <= bit_depth <= 16:
        raise ValueError("SensorBitDepth must be between 1 and 16")
    alignment = str(raw_value_alignment).strip().lower()
    if alignment in {"right", "left"} and source.ndim == 2:
        mapped = effective_dn_to_uint8(source, bit_depth, 16, alignment)
    elif alignment == "unknown":
        # Do not infer alignment or bit depth from the brightness of one frame.
        working = source.astype(np.float64, copy=True)
        scale_max = 65535.0
        mapped = np.clip(
            np.rint(working * (255.0 / scale_max)), 0, 255
        ).astype(np.uint8)
    elif alignment in {"right", "left"}:
        # Legacy RGB scientific products are outside the current MONO16 camera
        # path but retain equivalent, non-mutating behavior.
        working = (
            source.astype(np.float64, copy=True)
            if alignment == "right"
            else np.right_shift(source, 16 - bit_depth).astype(np.float64)
        )
        scale_max = float((1 << bit_depth) - 1)
        mapped = np.clip(
            np.rint(working * (255.0 / scale_max)), 0, 255
        ).astype(np.uint8)
    else:
        raise ValueError("RawValueAlignment must be 'right', 'left', or 'unknown'")
    if mapped.ndim == 2:
        return Image.fromarray(mapped, mode="L")
    if mapped.ndim == 3 and mapped.shape[2] == 3:
        return Image.fromarray(mapped, mode="RGB")
    raise ValueError("Scientific image must be H×W or H×W×3")


def save_scientific_tiff(path: Path, scientific_image: np.ndarray) -> None:
    source = np.asarray(scientific_image)
    if source.dtype != np.uint16:
        raise TypeError("TIFF scientific master requires uint16 source data")
    path.parent.mkdir(parents=True, exist_ok=True)
    if source.ndim not in (2, 3) or (source.ndim == 3 and source.shape[2] != 3):
        raise ValueError("Scientific image must be H×W or H×W×3")
    with atomic_output_path(path) as temporary:
        tifffile.imwrite(temporary, source, photometric="rgb" if source.ndim == 3 else "minisblack")


def save_matrix_capture(
    scientific_image: np.ndarray | None,
    preview_image: QImage | Image.Image,
    output_stem: Path,
    metadata: dict[str, Any],
    output_options: Any,
) -> SavedCapture:
    """Stage every product, then publish metadata last as the completion marker.

    Filesystem replacement is atomic per file, not a multi-file transaction.
    A crash before the final JSON leaves uncommitted products, never a complete
    capture record pointing at products that have not been written yet.
    """
    output_stem.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".capture-", dir=output_stem.parent) as directory:
        staged_metadata = dict(metadata)
        saved = _save_matrix_capture_staged(scientific_image, preview_image,
            Path(directory) / output_stem.name, staged_metadata, output_options)
        staged_paths = [path for path in (saved.tiff_path, saved.png_path, saved.jpeg_path,
                                         saved.footer_jpeg_path, saved.metadata_path) if path is not None]
        targets = {path: output_stem.parent / path.name for path in staged_paths}
        for target in targets.values():
            if target.exists():
                raise FileExistsError(f"Capture product already exists: {target}")
        payload = json.loads(saved.metadata_path.read_text(encoding="utf-8"))
        for key, value in list(payload.items()):
            if isinstance(value, str) and Path(value) in targets:
                payload[key] = str(targets[Path(value)])
        atomic_json(saved.metadata_path, payload)
        for path in staged_paths:
            with path.open("rb+") as stream:
                os.fsync(stream.fileno())
        from .output_atomic import sync_directory
        from uuid import uuid4
        journal = output_stem.parent / (".capture-" + uuid4().hex + ".pending.json")
        atomic_json(journal, {"capture": output_stem.name,
                             "products": [path.name for path in targets.values()],
                             "metadata": targets[saved.metadata_path].name,
                             "recovery_note": "Interrupted capture publication may leave partial products. Verify metadata and file hashes before using or removing these files; preserve evidence on failure."})
        # Persist product entries before publishing the completion marker.
        for path in staged_paths[:-1]:
            path.replace(targets[path])
        sync_directory(output_stem.parent)
        saved.metadata_path.replace(targets[saved.metadata_path])
        sync_directory(output_stem.parent)
        journal.unlink()
        sync_directory(output_stem.parent)
        metadata.update(payload)
        hashes = dict(saved.file_hashes)
        hashes["MetadataJsonSha256"] = sha256_file(targets[saved.metadata_path])
        return SavedCapture(*(None if path is None else targets[path] for path in
            (saved.tiff_path, saved.png_path, saved.jpeg_path, saved.footer_jpeg_path, saved.metadata_path)), hashes)


def _save_matrix_capture_staged(scientific_image, preview_image, output_stem, metadata, output_options):
    output_stem.parent.mkdir(parents=True, exist_ok=True)
    if scientific_image is None:
        raise RuntimeError(
            "Scientific frame is unavailable; refusing to create TIFF from Live View"
        )
    scientific = np.asarray(scientific_image)
    if scientific.dtype != np.uint16:
        raise TypeError("Camera acquisition must provide a uint16 scientific frame")
    scientific_before = scientific.copy()
    # Derived formats branch from the same acquisition array; the QImage is
    # accepted only for live-view reporting and is never used as save input.
    del preview_image
    sensor_bit_depth = metadata.get("SensorBitDepth")
    if sensor_bit_depth is None:
        sensor_bit_depth = metadata.get("ContainerBitDepth", 16)
    preview = scientific_to_visualization(
        scientific,
        int(sensor_bit_depth),
        str(metadata.get("RawValueAlignment", "unknown")),
    )

    tiff_path = (
        output_stem.with_name(output_stem.name + ".tiff")
        if output_options.format_tiff else None
    )
    png_path = (
        output_stem.with_name(output_stem.name + ".png")
        if output_options.format_png else None
    )
    jpeg_path = (
        output_stem.with_name(output_stem.name + ".jpg")
        if output_options.format_jpg else None
    )
    footer_path = (
        output_stem.with_name(output_stem.name + "_footer.jpg")
        if output_options.format_jpg_with_footer else None
    )
    metadata_path = output_stem.with_name(output_stem.name + ".json")
    if tiff_path is not None:
        save_scientific_tiff(tiff_path, scientific)
    if png_path is not None:
        preview.save(png_path, format="PNG")
    if jpeg_path is not None:
        preview.convert("RGB").save(jpeg_path, quality=95, subsampling=0)
    annotated: Image.Image | None = None
    colorbar = None
    if footer_path is not None:
        if scientific.ndim == 2:
            alignment = str(metadata.get("RawValueAlignment", "unknown")).strip().lower()
            # Unknown alignment uses the same container-domain fallback as the image.
            colorbar = GrayscaleColorbar(
                (1 << int(sensor_bit_depth)) - 1 if alignment != "unknown" else 65535,
                "Effective DN" if alignment != "unknown" else "Container DN",
            )
        lines = (
            format_dark_footer(metadata)
            if metadata["MeasurementType"] == "DARK"
            else format_el_footer(metadata)
        )
        annotated = annotated_jpeg_image(preview.convert("RGB"), lines, colorbar=colorbar)
        annotated.save(footer_path, quality=95, subsampling=0)
    if not np.array_equal(scientific, scientific_before):
        raise RuntimeError("Derived output generation modified the scientific source buffer")
    metadata.update({
        "ScientificTiffPath": str(tiff_path) if tiff_path else None,
        "RawTiffPath": str(tiff_path) if tiff_path else None,
        "PngPath": str(png_path) if png_path else None,
        "JpegPath": str(jpeg_path) if jpeg_path else None,
        "FooterJpegPath": str(footer_path) if footer_path else None,
        "AnnotatedJpegPath": str(footer_path) if footer_path else None,
        "FooterColorbar": colorbar.describe(preview.size) if colorbar is not None else None,
        "MetadataJsonPath": str(metadata_path),
        "ScientificDtype": str(scientific.dtype),
        "ScientificShape": list(scientific.shape),
    })
    payload = dict(metadata)
    payload.update({
        "RawImageWidth": int(scientific.shape[1]),
        "RawImageHeight": int(scientific.shape[0]),
        "AnnotatedJpegWidth": annotated.width if annotated else None,
        "AnnotatedJpegHeight": annotated.height if annotated else None,
    })
    metadata_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    hashes = {"MetadataJsonSha256": sha256_file(metadata_path)}
    for key, path in (
        ("ScientificTiffSha256", tiff_path),
        ("PngSha256", png_path),
        ("JpegSha256", jpeg_path),
        ("FooterJpegSha256", footer_path),
    ):
        if path is not None:
            hashes[key] = sha256_file(path)
    for name, path in dict(metadata.get("PixelCsvPaths", {})).items():
        hashes[f"PixelCsv{name}Sha256"] = sha256_file(path)
    return SavedCapture(
        tiff_path, png_path, jpeg_path, footer_path, metadata_path, hashes
    )


def append_manifest(path: Path, metadata: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    row = {
        key: json.dumps(value, ensure_ascii=False) if isinstance(value, (list, dict)) else value
        for key, value in metadata.items()
    }
    fieldnames = list(row)
    previous = []
    if path.exists():
        with path.open("r", newline="", encoding="utf-8-sig") as stream:
            reader = csv.DictReader(stream)
            fieldnames = list(reader.fieldnames or [])
            additions = [key for key in row if key not in fieldnames]
            previous = list(reader)
            if any(None in item for item in previous):
                raise ValueError(f"Malformed measurement manifest: {path}")
        fieldnames.extend(additions)
    atomic_csv(path, fieldnames, [*previous, row])


def capture_timestamp(now: datetime | None = None) -> str:
    value = now or datetime.now().astimezone()
    return value.astimezone().isoformat(timespec="milliseconds")
