from __future__ import annotations

"""Bounded exposure-priority feedback for exact display-ROI metering."""

from dataclasses import dataclass
import math


@dataclass
class DisplayROIExposure:
    mode: str
    exposure_us: int
    gain_percent: int
    minimum_exposure_us: int
    maximum_exposure_us: int
    minimum_gain: int
    maximum_gain: int
    target_dn: float
    after_sequence: int
    stream_generation: int
    started_at: float
    stable_frames: int = 0
    last_sequence: int = -1

    def observe(
        self, mean_dn: float | None, sequence: int,
        frame_exposure_us: int | None, frame_gain_percent: int | None,
        now: float,
    ) -> tuple[int, int] | str | None:
        """Only frames carrying the last verified settings may drive feedback."""
        timeout = 15.0 if self.mode == "Once" else 30.0
        if now - self.started_at >= timeout:
            raise RuntimeError("Display ROI AE timed out waiting for verified fresh frames or convergence")
        if (sequence <= max(self.after_sequence, self.last_sequence)
                or frame_exposure_us != self.exposure_us
                or frame_gain_percent != self.gain_percent
                or mean_dn is None):
            return None
        if not math.isfinite(mean_dn) or mean_dn < 0:
            raise ValueError("Display ROI AE metering must be finite and non-negative")
        self.last_sequence = sequence
        if abs(mean_dn - self.target_dn) <= max(2.0, self.target_dn * 0.02):
            self.stable_frames += 1
            if self.stable_frames >= 2:
                self.started_at = now
                return "converged"
            return None
        self.stable_frames = 0
        ratio = min(4.0, max(0.25, self.target_dn / max(mean_dn, 1.0)))
        exposure = min(self.maximum_exposure_us, max(
            self.minimum_exposure_us, round(self.exposure_us * math.sqrt(ratio)),
        ))
        gain = self.gain_percent
        if exposure == self.exposure_us:
            gain = min(self.maximum_gain, max(self.minimum_gain, round(gain * ratio)))
        if (exposure, gain) == (self.exposure_us, self.gain_percent):
            raise RuntimeError("Display ROI AE target is unreachable within Exposure/Gain limits")
        return exposure, gain

    def applied(self, exposure_us: int, gain_percent: int, sequence: int) -> None:
        self.exposure_us = exposure_us
        self.gain_percent = gain_percent
        self.after_sequence = sequence
        self.stable_frames = 0
