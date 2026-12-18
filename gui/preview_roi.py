from __future__ import annotations

"""Original pixel centers inside a rectangle on the rotated display plane."""

from dataclasses import dataclass
import math


@dataclass(frozen=True)
class DisplayROISelection:
    display_rect: tuple[float, float, float, float]
    rotation_degrees: float
    source_shape: tuple[int, int]
    source_polygon: tuple[tuple[float, float], ...]
    source_bounds: tuple[int, int, int, int]
    row_spans: tuple[tuple[int, int, int], ...]
    pixel_count: int
    mirror_horizontal: bool = False
    mirror_vertical: bool = False

    @property
    def is_source_rectangle(self) -> bool:
        x, y, width, height = self.source_bounds
        return len(self.row_spans) == height and all(
            span == (y + index, x, x + width)
            for index, span in enumerate(self.row_spans)
        )


def display_roi_selection(
    rect: tuple[float, float, float, float],
    image_width: int,
    image_height: int,
    rotation_degrees: float,
    *,
    mirror_horizontal: bool = False,
    mirror_vertical: bool = False,
) -> DisplayROISelection:
    """Inverse-map the display rectangle, excluding gray margins and interpolation.

    Pixel membership uses centers and half-open scanlines. Store only one span
    per original row, keeping memory proportional to height rather than area.
    """
    x, y, width, height = (float(value) for value in rect)
    angle = float(rotation_degrees)
    if (not all(math.isfinite(value) for value in (x, y, width, height, angle))
            or width <= 0 or height <= 0 or not -90 <= angle <= 90
            or image_width <= 0 or image_height <= 0
            or not isinstance(mirror_horizontal, bool) or not isinstance(mirror_vertical, bool)):
        raise ValueError("Display ROI geometry is invalid")
    center_x, center_y = image_width / 2.0, image_height / 2.0
    cosine, sine = math.cos(math.radians(angle)), math.sin(math.radians(angle))

    def original(px: float, py: float) -> tuple[float, float]:
        dx, dy = px - center_x, py - center_y
        # Display = rotation * source-axis reflection, both about image center.
        return (center_x + (-1 if mirror_horizontal else 1) * (cosine * dx + sine * dy),
                center_y + (-1 if mirror_vertical else 1) * (-sine * dx + cosine * dy))

    polygon = tuple(original(px, py) for px, py in (
        (x, y), (x + width, y), (x + width, y + height), (x, y + height),
    ))
    first_row = max(0, math.floor(min(point[1] for point in polygon)))
    last_row = min(image_height, math.ceil(max(point[1] for point in polygon)))
    spans: list[tuple[int, int, int]] = []
    for row in range(first_row, last_row):
        scan_y = row + 0.5
        crossings: list[float] = []
        for start, end in zip(polygon, polygon[1:] + polygon[:1]):
            x0, y0 = start
            x1, y1 = end
            if min(y0, y1) <= scan_y < max(y0, y1):
                crossings.append(x0 + (scan_y - y0) * (x1 - x0) / (y1 - y0))
        if len(crossings) < 2:
            continue
        left = max(0, math.ceil(min(crossings) - 0.5 - 1e-9))
        right = min(image_width, math.ceil(max(crossings) - 0.5 - 1e-9))
        if right > left:
            spans.append((row, left, right))
    if not spans:
        raise ValueError("Display ROI contains no original image pixel centers")
    left = min(span[1] for span in spans)
    right = max(span[2] for span in spans)
    top, bottom = spans[0][0], spans[-1][0] + 1
    return DisplayROISelection(
        (x, y, width, height), angle, (image_height, image_width), polygon,
        (left, top, right - left, bottom - top), tuple(spans),
        sum(right - left for _, left, right in spans),
        mirror_horizontal, mirror_vertical,
    )
