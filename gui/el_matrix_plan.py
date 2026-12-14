from __future__ import annotations

"""Pure EL Matrix planning, ordering, capture counts, and ETA calculations."""

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Iterable, Iterator

from .recipe_store import ChannelRecipe, Recipe
from .measurement_execution_plan import effective_matrix_capture_axes


@dataclass(frozen=True)
class MatrixCapture:
    measurement_type: str
    channel: str
    sample_id: str
    area_cm2: float | None
    output_mode: str | None
    current_density_ma_cm2: float | None
    commanded_voltage_v: float | None
    commanded_physical_current_a: float | None
    commanded_physical_voltage_v: float | None
    gain_percent: int
    exposure_ms: float
    repeat_index: int
    repeat_total: int
    channel_index: int = 0
    channel_total: int = 0
    channel_capture_index: int = 0
    channel_capture_total: int = 0
    overall_index: int = 0
    overall_total: int = 0


@dataclass(frozen=True)
class MatrixEstimate:
    shared_dark_captures: int
    el_per_channel: int
    total_el_captures: int
    overall_captures: int
    exposure_time_s: float
    total_time_s: float
    output_on_per_setpoint_s: float
    dark_iv_per_channel_s: float
    estimated_finish: datetime
    exposure_mode: str = "manual"
    auto_exposure_time_s: float = 0.0
    total_pl_captures: int = 0
    pl_per_channel: int = 0

    @property
    def output_on_per_j_s(self) -> float:
        """Backward-compatible name for callers predating voltage mode."""

        return self.output_on_per_setpoint_s


class ELMatrixPlan:
    """Logical plan with reusable Dark profiles acquired before formal captures."""

    def __init__(
        self,
        recipe: Recipe,
        *,
        sample_ids: dict[str, str] | None = None,
        global_safety: object | None = None,
    ) -> None:
        errors = recipe.validate(global_safety)
        if errors:
            raise ValueError("Invalid EL Matrix Recipe: " + "; ".join(errors))
        self.recipe = recipe
        self.channels = tuple(recipe.enabled_channels())
        self.matrix = recipe.el_matrix
        self.sample_ids = dict(sample_ids or {})
        axes = effective_matrix_capture_axes(recipe)
        self.gains_percent = axes.gains_percent
        self.exposures_ms = axes.exposures_ms
        self.repeat = axes.repeat
        self.electrical_setpoints = self.matrix.active_electrical_setpoints() if self.matrix.enabled else ()
        self.auto_dark_profiles: tuple[tuple[int, float], ...] | None = None
        self.auto_unresolved_conditions = len(self.channels) * len(self.electrical_setpoints)
        self.mixed = bool(recipe.pl.modes()) or not self.matrix.enabled
        self.resolved_dark_profiles: dict[tuple[int, float], int] = {}
        self.unresolved_auto = []
        for _channel in self.channels:
            if self.matrix.enabled and self.matrix.exposure_mode == "auto":
                self.unresolved_auto.extend([self.matrix] * len(self.electrical_setpoints))
            self.unresolved_auto.extend(settings for _mode, settings in recipe.pl.modes())
        if self.matrix.enabled and self.matrix.exposure_mode == "manual":
            self.register_dark_profiles(((gain, exposure) for gain in self.gains_percent
                                         for exposure in self.exposures_ms), self.repeat)

    def register_dark_profiles(self, profiles, repeat: int) -> None:
        for gain, exposure in profiles:
            key = (int(gain), float(exposure))
            self.resolved_dark_profiles[key] = max(repeat, self.resolved_dark_profiles.get(key, 0))

    def resolve_condition(self, settings, profiles) -> None:
        self.register_dark_profiles(profiles, settings.repeat)
        for index, item in enumerate(self.unresolved_auto):
            if item is settings:
                self.unresolved_auto.pop(index)
                return

    @property
    def pl_per_channel(self) -> int:
        return sum(len(settings.auto_exposure_stops) * settings.repeat for _mode, settings in self.recipe.pl.modes())

    def _combined_counts(self) -> dict[str, int]:
        if self.matrix.exposure_mode == "auto":
            per_channel = len(self.electrical_setpoints) * len(self.exposures_ms) * self.repeat
        else:
            per_channel = len(self.electrical_setpoints) * len(self.gains_percent) * len(self.exposures_ms) * self.repeat
        total_el = len(self.channels) * per_channel
        dark = sum(self.resolved_dark_profiles.values()) + sum(
            len(settings.auto_exposure_stops) * settings.repeat for settings in self.unresolved_auto)
        if not self.matrix.dark_frame_enabled:
            dark = 0
        return {"shared_dark": dark, "el_per_channel": per_channel, "total_el": total_el,
                "overall": total_el + len(self.channels) * self.pl_per_channel + dark}

    def _combined_estimate(self, now: datetime) -> MatrixEstimate:
        from .recipe_ae_stops import upper_exposures_ms
        counts = self.capture_counts()
        overhead = self.matrix.estimated_capture_overhead_s
        exposure_s = ae_s = 0.0
        longest_on = 0.0
        if self.matrix.enabled:
            condition_exposure = sum(self.exposures_ms) / 1000 * self.repeat
            if self.matrix.exposure_mode == "manual":
                condition_exposure *= len(self.gains_percent)
            conditions = len(self.electrical_setpoints) * len(self.channels)
            exposure_s += conditions * condition_exposure
            el_ae = self.matrix.auto_timeout_s if self.matrix.exposure_mode == "auto" else 0
            ae_s += conditions * el_ae
            longest_on = (self.matrix.stabilization_ms / 1000 + el_ae + condition_exposure
                          + counts["el_per_channel"] / max(1, len(self.electrical_setpoints)) * overhead)
        for _mode, settings in self.recipe.pl.modes():
            seconds = sum(upper_exposures_ms(settings.auto_exposure_stops, settings.auto_max_exposure_ms)) / 1000 * settings.repeat
            exposure_s += len(self.channels) * seconds
            ae_s += len(self.channels) * settings.auto_timeout_s
            longest_on = max(longest_on, self.recipe.pl.circuit_stabilization_s + settings.auto_timeout_s
                             + seconds + len(settings.auto_exposure_stops) * settings.repeat * overhead)
        dark_s = 0.0
        if self.matrix.dark_frame_enabled:
            dark_s = sum(exposure / 1000 * repeat for (_gain, exposure), repeat in self.resolved_dark_profiles.items())
            dark_s += sum(sum(upper_exposures_ms(settings.auto_exposure_stops, settings.auto_max_exposure_ms))
                          / 1000 * settings.repeat for settings in self.unresolved_auto)
        exposure_s += dark_s
        fixed = len(self.channels) * (
            self.matrix.estimated_routing_transition_s * (1 + int(self.recipe.polarity.enabled))
            + (self.matrix.estimated_polarity_duration_s if self.recipe.polarity.enabled else 0)
            + (self.recipe.dark_iv_estimated_time_s() if self.recipe.dark_iv.enabled else 0)
            + (len(self.electrical_setpoints) * self.matrix.stabilization_ms / 1000 if self.matrix.enabled else 0)
            + ((self.recipe.pl.light_stabilization_s + len(self.recipe.pl.modes())
                * (self.recipe.pl.circuit_stabilization_s + self.matrix.estimated_routing_transition_s))
               if self.recipe.pl.modes() else 0))
        if counts["shared_dark"]:
            fixed += self.matrix.estimated_shared_dark_overhead_s
        total = exposure_s + ae_s + fixed + counts["overall"] * overhead
        return MatrixEstimate(counts["shared_dark"], counts["el_per_channel"], counts["total_el"],
                              counts["overall"], exposure_s, total, longest_on,
                              self.recipe.dark_iv_estimated_time_s(), now + timedelta(seconds=total),
                              exposure_mode="auto" if ae_s else "manual", auto_exposure_time_s=ae_s,
                              total_pl_captures=len(self.channels) * self.pl_per_channel,
                              pl_per_channel=self.pl_per_channel)

    def capture_counts(self) -> dict[str, int]:
        if self.mixed:
            return self._combined_counts()
        if self.matrix.exposure_mode == "auto":
            per_channel = len(self.electrical_setpoints) * self.repeat * len(self.exposures_ms)
            total_el = len(self.channels) * per_channel
            # A unique AE result per condition is the conservative Dark bound.
            dark = (total_el if self.auto_dark_profiles is None
                    else (len(self.auto_dark_profiles)
                          + self.auto_unresolved_conditions * len(self.exposures_ms)) * self.repeat)
            if not self.matrix.dark_frame_enabled:
                dark = 0
            return {"shared_dark": dark, "el_per_channel": per_channel,
                    "total_el": total_el, "overall": dark + total_el}
        combination = len(self.gains_percent) * len(self.exposures_ms) * self.repeat
        dark = sum(self.resolved_dark_profiles.values()) if self.matrix.dark_frame_enabled else 0
        per_channel = len(self.electrical_setpoints) * combination
        total_el = len(self.channels) * per_channel
        return {
            "shared_dark": dark,
            "el_per_channel": per_channel,
            "total_el": total_el,
            "overall": dark + total_el,
        }

    def estimate(self, now: datetime | None = None) -> MatrixEstimate:
        result = self._estimate(now)
        if not self.matrix.dark_frame_enabled or not result.shared_dark_captures:
            return result
        el_auto = len(self.channels) * len(self.electrical_setpoints) if self.matrix.enabled and self.matrix.exposure_mode == "auto" else 0
        pl_auto = len(self.channels) * len(self.recipe.pl.modes())
        manual = int(self.matrix.enabled and self.matrix.exposure_mode == "manual")
        batches = manual + el_auto + pl_auto
        extra = (batches * self.matrix.shared_dark_stabilization_s
                 + max(0, batches - 1) * self.matrix.estimated_shared_dark_overhead_s
                 + el_auto * (self.matrix.estimated_routing_transition_s + self.matrix.stabilization_ms / 1000)
                 + pl_auto * (self.matrix.estimated_routing_transition_s + self.recipe.pl.light_stabilization_s
                              + self.recipe.pl.circuit_stabilization_s))
        return replace(result, total_time_s=result.total_time_s + extra,
                       estimated_finish=result.estimated_finish + timedelta(seconds=extra))

    def _estimate(self, now: datetime | None = None) -> MatrixEstimate:
        now = now or datetime.now().astimezone()
        if self.mixed:
            return self._combined_estimate(now)
        counts = self.capture_counts()
        if self.matrix.exposure_mode == "auto":
            exposure_sum_s = sum(self.exposures_ms) / 1000.0
            average_s = exposure_sum_s / len(self.exposures_ms)
            per_condition = (self.matrix.stabilization_ms / 1000.0
                             + self.matrix.auto_timeout_s
                             + self.repeat * (exposure_sum_s + len(self.exposures_ms)
                                              * self.matrix.estimated_capture_overhead_s))
            conditions = len(self.electrical_setpoints) * len(self.channels)
            fixed_s = (
                len(self.channels) * self.matrix.estimated_routing_transition_s
                * (1 + int(self.recipe.polarity.enabled))
                + (len(self.channels) * self.matrix.estimated_polarity_duration_s
                   if self.recipe.polarity.enabled else 0)
                + (len(self.channels) * self.recipe.dark_iv_estimated_time_s()
                   if self.recipe.dark_iv.enabled else 0)
                + (self.matrix.estimated_shared_dark_overhead_s if counts["shared_dark"] else 0)
            )
            total_s = (conditions * per_condition + fixed_s
                       + counts["shared_dark"] * (average_s + self.matrix.estimated_capture_overhead_s))
            return MatrixEstimate(
                counts["shared_dark"], counts["el_per_channel"], counts["total_el"],
                counts["overall"], counts["overall"] * average_s, total_s,
                per_condition, self.recipe.dark_iv_estimated_time_s(),
                now + timedelta(seconds=total_s),
                exposure_mode="auto",
                auto_exposure_time_s=conditions * self.matrix.auto_timeout_s,
            )
        exposure_sum_s = sum(self.exposures_ms) / 1000.0
        dark_exposure_s = (
            sum(exposure / 1000 * repeats for (_gain, exposure), repeats in self.resolved_dark_profiles.items())
            if self.matrix.dark_frame_enabled else 0.0
        )
        el_exposure_s = (
            exposure_sum_s
            * len(self.gains_percent)
            * self.repeat
            * len(self.electrical_setpoints)
            * len(self.channels)
        )
        exposure_time_s = dark_exposure_s + el_exposure_s
        captures_per_setpoint = (
            len(self.gains_percent) * len(self.exposures_ms) * self.repeat
        )
        output_on_per_setpoint_s = (
            self.matrix.stabilization_ms / 1000.0
            + exposure_sum_s * len(self.gains_percent) * self.repeat
            + captures_per_setpoint * self.matrix.estimated_capture_overhead_s
        )
        stabilization_s = (
            len(self.channels)
            * len(self.electrical_setpoints)
            * self.matrix.stabilization_ms
            / 1000.0
        )
        polarity_s = (
            len(self.channels) * self.matrix.estimated_polarity_duration_s
            if self.recipe.polarity.enabled else 0.0
        )
        routing_s = (
            len(self.channels)
            * (1 + int(self.recipe.polarity.enabled))
            * self.matrix.estimated_routing_transition_s
        )
        dark_iv_s = (
            len(self.channels) * self.recipe.dark_iv_estimated_time_s()
            if self.recipe.dark_iv.enabled else 0.0
        )
        shared_setup_s = (
            self.matrix.estimated_shared_dark_overhead_s
            if self.matrix.dark_frame_enabled else 0.0
        )
        total_time_s = (
            exposure_time_s
            + counts["overall"] * self.matrix.estimated_capture_overhead_s
            + stabilization_s
            + polarity_s
            + routing_s
            + dark_iv_s
            + shared_setup_s
        )
        return MatrixEstimate(
            shared_dark_captures=counts["shared_dark"],
            el_per_channel=counts["el_per_channel"],
            total_el_captures=counts["total_el"],
            overall_captures=counts["overall"],
            exposure_time_s=exposure_time_s,
            total_time_s=total_time_s,
            output_on_per_setpoint_s=output_on_per_setpoint_s,
            dark_iv_per_channel_s=self.recipe.dark_iv_estimated_time_s(),
            estimated_finish=now + timedelta(seconds=total_time_s),
        )

    def captures(self) -> Iterator[MatrixCapture]:
        if self.mixed or self.matrix.exposure_mode == "auto":
            raise ValueError("Automatic exposure capture settings are resolved at runtime")
        estimate = self.estimate()
        overall = 0
        applicable = ", ".join(channel.channel for channel in self.channels)
        if self.matrix.dark_frame_enabled:
            dark_index = 0
            for (gain, exposure), repeats in self.resolved_dark_profiles.items():
                for repeat_index in range(1, repeats + 1):
                    overall += 1
                    dark_index += 1
                    yield MatrixCapture(
                        measurement_type="DARK",
                        channel="SHARED",
                        sample_id=applicable,
                        area_cm2=None,
                        output_mode=None,
                        current_density_ma_cm2=None,
                        commanded_voltage_v=None,
                        commanded_physical_current_a=None,
                        commanded_physical_voltage_v=None,
                        gain_percent=int(gain),
                        exposure_ms=float(exposure),
                        repeat_index=repeat_index,
                        repeat_total=repeats,
                        channel_capture_index=dark_index,
                        channel_capture_total=estimate.shared_dark_captures,
                        overall_index=overall,
                        overall_total=estimate.overall_captures,
                    )
        for channel_index, channel in enumerate(self.channels, start=1):
            channel_capture_index = 0
            for setpoint in self.electrical_setpoints:
                for gain in self.gains_percent:
                    for exposure in self.exposures_ms:
                        for repeat_index in range(1, self.repeat + 1):
                            overall += 1
                            channel_capture_index += 1
                            yield MatrixCapture(
                                measurement_type="EL",
                                channel=channel.channel,
                                sample_id=self.sample_ids.get(channel.channel, ""),
                                area_cm2=channel.area_cm2,
                                output_mode=self.matrix.output_mode,
                                current_density_ma_cm2=(
                                    float(setpoint)
                                    if self.matrix.output_mode == "current_density"
                                    else None
                                ),
                                commanded_voltage_v=(
                                    float(setpoint)
                                    if self.matrix.output_mode == "voltage"
                                    else None
                                ),
                                commanded_physical_current_a=None,
                                commanded_physical_voltage_v=None,
                                gain_percent=int(gain),
                                exposure_ms=float(exposure),
                                repeat_index=repeat_index,
                                repeat_total=self.repeat,
                                channel_index=channel_index,
                                channel_total=len(self.channels),
                                channel_capture_index=channel_capture_index,
                                channel_capture_total=estimate.el_per_channel,
                                overall_index=overall,
                                overall_total=estimate.overall_captures,
                            )

    def exposure_sequence_after(self, completed: int) -> Iterable[float]:
        if self.mixed:
            estimate = self.estimate()
            average = estimate.exposure_time_s / max(1, estimate.overall_captures)
            yield from (average for _index in range(completed, estimate.overall_captures))
            return
        if self.matrix.exposure_mode == "auto":
            count = self.capture_counts()["overall"]
            for index in range(completed, count):
                yield self.exposures_ms[(index // self.repeat) % len(self.exposures_ms)] / 1000.0
            return
        for capture in self.captures():
            if capture.overall_index > completed:
                yield capture.exposure_ms / 1000.0


def format_duration(seconds: float) -> str:
    total = max(0, int(round(seconds)))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}" if hours else f"{minutes:02d}:{secs:02d}"


def format_finish_time(value: datetime, now: datetime | None = None) -> str:
    now = now or datetime.now().astimezone()
    return value.strftime("%H:%M:%S" if value.date() == now.date() else "%Y-%m-%d %H:%M:%S")
