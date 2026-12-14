"""Per-channel PL-OC then PL-SC, sharing the EL camera and output pipeline."""
from __future__ import annotations

from time import monotonic
from .el_matrix_plan import MatrixCapture
from .recipe_capture_profiles import resolve_capture_profiles


class PLRunnerMixin:
    def _run_pl_channel(self, channel, channel_index) -> None:
        from .el_matrix_runner import interruptible_wait
        pl = self.recipe.pl
        modes = pl.modes()
        if not modes:
            return
        failure = None
        try:
            self.check_cancel()
            self._phase("PL Light", channel.channel, channel, channel_index)
            self._output_started = monotonic()
            self._record_excitation("PL_light_on", channel.channel)
            self.hardware.start_pl_light(pl, self.check_cancel)
            self._eta.begin_fixed(pl.light_stabilization_s)
            interruptible_wait(pl.light_stabilization_s, self.check_cancel)
            self._eta.finish_fixed()
            per_channel_total = self.plan.estimate().el_per_channel + self.plan.pl_per_channel
            channel_capture_index = self.plan.estimate().el_per_channel
            for mode, settings in modes:
                self._active_capture_settings = settings
                self._active_ae_metadata = {}
                self._phase(mode, channel.channel, channel, channel_index)
                self._eta.begin_fixed(self.plan.matrix.estimated_routing_transition_s)
                self.hardware.prepare_pl_mode(channel.channel, mode, pl, self.check_cancel)
                self._eta.finish_fixed()
                self._output_started = monotonic()
                self._eta.begin_fixed(pl.circuit_stabilization_s)
                interruptible_wait(pl.circuit_stabilization_s, self.check_cancel)
                self._eta.finish_fixed()
                self.hardware.verify_pl_state(channel.channel, mode, pl, self.check_cancel)
                self._eta.begin_fixed(settings.auto_timeout_s)
                self._record_excitation("PL_auto_exposure", channel.channel, mode=mode)
                result = self.hardware.auto_exposure(settings, self.check_cancel)
                self.check_cancel()
                bracket, profiles, condition_metadata = resolve_capture_profiles(settings, result)
                self._auto_dark_profiles.update(condition_metadata)
                self._eta.finish_fixed()
                self._eta.resolve_auto_exposure(sum(bracket) / 1_000_000, condition_metadata, settings)
                if self._ensure_dark_profiles(profiles, settings.repeat, source_mode=mode, channel=channel):
                    # Preserve the documented light-first sequence, including
                    # SC-only, after acquiring a newly resolved Dark profile.
                    self.check_cancel()
                    self._record_excitation("PL_excitation_reapplied_after_dark", channel.channel, mode=mode)
                    self.hardware.start_pl_light(pl, self.check_cancel)
                    self._output_started = monotonic()
                    self._eta.begin_fixed(pl.light_stabilization_s)
                    interruptible_wait(pl.light_stabilization_s, self.check_cancel)
                    self._eta.finish_fixed()
                    self.hardware.prepare_pl_mode(channel.channel, mode, pl, self.check_cancel)
                    self._eta.begin_fixed(pl.circuit_stabilization_s + self.plan.matrix.estimated_routing_transition_s)
                    interruptible_wait(pl.circuit_stabilization_s, self.check_cancel)
                    self._eta.finish_fixed()
                    self.hardware.verify_pl_state(channel.channel, mode, pl, self.check_cancel)
                for profile in profiles:
                    self._active_ae_metadata = condition_metadata[profile]
                    for repeat in range(1, settings.repeat + 1):
                        self.check_cancel()
                        self.hardware.verify_pl_state(channel.channel, mode, pl, self.check_cancel)
                        channel_capture_index += 1
                        capture = MatrixCapture(
                            measurement_type=mode, channel=channel.channel,
                            sample_id=self.sample_ids[channel.channel], area_cm2=channel.area_cm2,
                            output_mode="short_circuit" if mode == "PL_SC" else "open_circuit",
                            current_density_ma_cm2=None,
                            commanded_voltage_v=0.0 if mode == "PL_SC" else None,
                            commanded_physical_current_a=None,
                            commanded_physical_voltage_v=0.0 if mode == "PL_SC" else None,
                            gain_percent=profile[0], exposure_ms=profile[1],
                            repeat_index=repeat, repeat_total=settings.repeat,
                            channel_index=channel_index, channel_total=len(self.plan.channels),
                            channel_capture_index=channel_capture_index, channel_capture_total=per_channel_total,
                            overall_index=self._completed + 1, overall_total=self.plan.estimate().overall_captures)
                        self._capture_and_save(capture, channel, None)
        except Exception as exc:
            failure = exc
            raise
        finally:
            self._output_started = None
            self._active_capture_settings = self.plan.matrix
            # Each action is attempted even when another cleanup fails.
            failures = []
            for action in (self.hardware.output_off, self.hardware.clear_routing, self.hardware.stop_pl_light):
                try:
                    action()
                except Exception as exc:
                    failures.append(str(exc))
            if failures:
                message = "PL cleanup failed: " + "; ".join(failures)
                if failure is not None:
                    raise RuntimeError(f"{failure}; {message}") from failure
                raise RuntimeError(message)
