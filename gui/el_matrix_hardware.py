from __future__ import annotations

"""Adapters from the hardware-neutral EL Matrix runner to verified services."""

from typing import Any, Callable, Mapping
from dataclasses import asdict
from datetime import datetime
import math

from .camera_capture_bridge import CameraCaptureBridge
from .el_matrix_runner import CapturedFrame, interruptible_wait
from .recipe_store import ChannelRecipe
from .polarity_measurement import PolarityWiringSession
from .smu_control import SMUControlManager, SMUOwnership, SMUComplianceError


def relay_channel_id(logical_channel: str) -> str:
    normalized = logical_channel.strip().upper()
    if normalized not in {f"CH{index}" for index in range(1, 5)}:
        raise ValueError(f"Unsupported logical channel: {logical_channel}")
    return "Ch" + normalized[2:]


class ELMatrixHardwareAdapter:
    def __init__(
        self,
        control: SMUControlManager,
        relay_service: Any,
        camera_bridge: CameraCaptureBridge,
        polarity_settings: Any,
        status: Callable[[str], None] = lambda _message: None,
        light_service: Any = None,
    ) -> None:
        self.control = control
        self.relay = relay_service
        self.camera = camera_bridge
        self.polarity_settings = polarity_settings
        self.status = status
        self.light_service = light_service
        self.wiring_session = PolarityWiringSession()

    def _verify_gsp4h_dark(self) -> None:
        if self.light_service is not None and not self.light_service.verify_dark():
            raise RuntimeError("GSP4H Light OFF could not be verified")

    def prepare_shared_dark(self) -> None:
        self.output_off()
        self._verify_gsp4h_dark()
        if not self.relay.safe_white_light_off("el_matrix_shared_dark"):
            raise RuntimeError("White Light OFF could not be verified for Shared Dark")
        self.clear_routing()

    def route_channel(
        self, logical_channel: str, check_cancel: Callable[[], None]
    ) -> None:
        self.relay.select_smu_output_channel(
            relay_channel_id(logical_channel),
            self.control.confirm_output_off_for_routing,
            check_cancel,
            source="el_matrix_channel_switch",
        )

    def run_polarity(
        self, channel: ChannelRecipe, check_cancel: Callable[[], None]
    ) -> dict[str, Any]:
        route_id = relay_channel_id(channel.channel)

        def verified_light_on() -> None:
            self.relay.verify_smu_output_channel_state(route_id, "el_matrix_polarity_pre_light")
            self.relay.group_on("white_light", "el_matrix_polarity")

        def verified_light_off() -> None:
            if not self.relay.safe_white_light_off("el_matrix_polarity"):
                raise RuntimeError("White Light OFF verification failed after polarity")

        payload = self.control.recipe_polarity_measurement(
            self.polarity_settings,
            channel.area_cm2,
            light_on=verified_light_on,
            light_off=verified_light_off,
            check_cancel=check_cancel,
            wait_ms=lambda milliseconds: interruptible_wait(
                milliseconds / 1000.0, check_cancel
            ),
            status=self.status,
            channel=channel.channel,
            wiring_session=self.wiring_session,
        )
        check_cancel()
        self.relay.verify_smu_output_channel_state(route_id, "el_matrix_polarity_complete")
        payload["logical_channel"] = channel.channel
        return payload

    def apply_polarity_factor(self, factor: int) -> None:
        self.control.set_recipe_polarity_factor(factor)

    def prepare_channel_dark(self) -> None:
        self.output_off()
        self._verify_gsp4h_dark()
        if not self.relay.safe_white_light_off("el_matrix_channel_dark"):
            raise RuntimeError("White Light OFF could not be verified for channel Dark I-V")

    def run_dark_iv(
        self,
        settings: Any,
        check_cancel: Callable[[], None],
        report_point: Callable[[Mapping[str, Any]], None] = lambda _row: None,
    ) -> list[dict[str, Any]]:
        if settings.step_v <= 0:
            raise ValueError("Dark I-V step must be greater than zero")
        ascending: list[float] = []
        value = float(settings.start_v)
        direction = 1.0 if settings.stop_v >= settings.start_v else -1.0
        while (value - settings.stop_v) * direction <= 1e-12:
            ascending.append(value)
            value += direction * float(settings.step_v)
        point_plan = [(voltage, "forward") for voltage in ascending]
        if settings.direction == "reverse":
            point_plan = [(voltage, "reverse") for voltage in reversed(ascending)]
        elif settings.direction == "bidirectional":
            point_plan += [
                (voltage, "reverse") for voltage in reversed(ascending[:-1])
            ]
        rows: list[dict[str, Any]] = []
        polarity_factor = self.control.polarity.factor
        if polarity_factor not in (-1, 1):
            raise RuntimeError("Dark I-V requires a confirmed polarity factor")
        compliance_a = float(settings.current_compliance_ma) / 1000.0
        output_started = False
        with self.control.recipe_measurement_nplc("CURR", float(settings.nplc)):
            try:
                for repeat in range(1, max(1, int(settings.repeat_count)) + 1):
                    for point_index, (voltage, sweep_direction) in enumerate(
                        point_plan, start=1
                    ):
                        check_cancel()
                        if output_started:
                            physical_voltage_v = self.control.recipe_update_output_level(
                                "CV", float(voltage), compliance_a
                            )
                        else:
                            physical_voltage_v = self.control.recipe_output(
                                "CV", float(voltage), compliance_a
                            )
                            output_started = True
                        interruptible_wait(float(settings.dwell_s), check_cancel)
                        compliance_error = None
                        try:
                            reading = self.control.recipe_readback()
                        except SMUComplianceError as exc:
                            reading = exc.readback
                            compliance_error = exc
                        row = {
                            "Repeat": repeat,
                            "PointIndex": point_index,
                            "SweepDirection": sweep_direction,
                            "SetVoltageV": float(voltage),
                            "PolarityFactor": polarity_factor,
                            "CommandedVoltageV": physical_voltage_v,
                            "CommandedPhysicalVoltageV": physical_voltage_v,
                            "MeasuredVoltageV": reading.voltage_v,
                            "MeasuredCurrentA": reading.current_a,
                            "MeasuredPowerW": reading.power_w,
                            "ComplianceTripped": reading.compliance_tripped,
                            "Timestamp": datetime.now().astimezone().isoformat(timespec="milliseconds"),
                        }
                        rows.append(row)
                        report_point(dict(row))
                        if compliance_error is not None:
                            raise compliance_error
                    if repeat < max(1, int(settings.repeat_count)):
                        interruptible_wait(float(settings.inter_scan_delay_s), check_cancel)
            finally:
                if self.control.ownership is SMUOwnership.RECIPE and output_started:
                    self.control.recipe_output_off("Dark I-V completion")
        return rows

    def set_current(self, current_a: float, voltage_compliance_v: float) -> float:
        return self.control.recipe_output("CC", current_a, voltage_compliance_v)

    def set_voltage(self, voltage_v: float, current_compliance_ma: float) -> float:
        return self.control.recipe_output(
            "CV", voltage_v, current_compliance_ma / 1000.0
        )

    def readback(self) -> Any:
        return self.control.recipe_readback()

    def start_pl_light(self, settings: Any, check_cancel: Callable[[], None]) -> None:
        self.output_off()
        self.clear_routing()
        if not self.relay.safe_white_light_off("recipe_pl"):
            raise RuntimeError("White light OFF could not be verified for PL")
        if self.light_service is None:
            raise RuntimeError("PL light source is unavailable")
        self.light_service.recipe_illumination(settings.light_channel, settings.light_intensity, check_cancel)

    def prepare_pl_mode(self, channel: str, mode: str, settings: Any, check_cancel: Callable[[], None]) -> None:
        self.output_off()
        self.clear_routing()
        if mode == "PL_SC":
            self.route_channel(channel, check_cancel)
            self.set_voltage(0.0, settings.current_compliance_ma)
        elif mode != "PL_OC":
            raise ValueError("Unknown PL circuit mode")
        self.verify_pl_state(channel, mode, settings, check_cancel)

    def verify_pl_state(self, channel: str, mode: str, settings: Any, check_cancel: Callable[[], None]) -> None:
        check_cancel()
        expected = relay_channel_id(channel) if mode == "PL_SC" else None
        self.relay.verify_smu_output_channel_state(expected, "recipe_pl")
        if mode == "PL_OC":
            if not self.control.confirm_output_off_for_routing():
                raise RuntimeError("PL-OC requires verified SMU OUTPUT OFF and open routing")
        else:
            reading = self.readback()
            if not math.isfinite(reading.voltage_v) or not math.isfinite(reading.current_a):
                raise RuntimeError("PL-SC returned non-finite electrical readback")
            if abs(reading.voltage_v) > settings.voltage_protection_v:
                raise RuntimeError("PL-SC voltage protection exceeded")
            if abs(reading.current_a) * 1000 > settings.current_compliance_ma:
                raise RuntimeError("PL-SC current protection exceeded")
        self.light_service.recipe_illumination(settings.light_channel, settings.light_intensity,
                                               check_cancel, verify_only=True)

    def stop_pl_light(self) -> None:
        self._verify_gsp4h_dark()

    def capture(
        self,
        exposure_ms: float,
        gain_percent: int,
        timeout_s: float,
        check_cancel: Callable[[], None],
    ) -> CapturedFrame:
        return self.camera.capture(
            exposure_ms,
            gain_percent,
            timeout_s,
            check_cancel,
            require_frame_exposure_match=True,
            software_triggered=True,
        )

    def set_channel_roi(self, roi, check_cancel: Callable[[], None]) -> None:
        self.camera.set_metering_roi(roi, check_cancel)

    def auto_exposure(self, settings: Any, check_cancel: Callable[[], None]) -> dict[str, Any]:
        return self.camera.auto_exposure(asdict(settings), check_cancel)

    def output_off(self) -> None:
        if (
            self.control.ownership is SMUOwnership.RECIPE
            and (
                self.control.output_enabled
                or not self.control.output_confirmed_off
            )
        ):
            self.control.recipe_output_off("EL Matrix transition")

    def clear_routing(self) -> None:
        self.relay.clear_smu_output_channels("el_matrix_channel_switch")
        self.relay.verify_smu_output_channel_state(None, "el_matrix_channel_switch")

    def safe_shutdown(self) -> dict[str, bool]:
        failures: list[str] = []
        smu_output_off = False
        if self.control.ownership is SMUOwnership.EMERGENCY or getattr(self.control, "emergency_latched", False) is True:
            # The Emergency shutdown owns the serialized SMU I/O. Wait for its
            # verified result instead of racing it with an external fault.
            smu_output_off = bool(self.control.wait_for_emergency_shutdown(timeout_s=30.0))
            if not smu_output_off:
                failures.append("Emergency SMU shutdown did not reach verified OFF")
        elif self.control.ownership is SMUOwnership.RECIPE:
            smu_output_off = bool(self.control.safe_shutdown(
                SMUOwnership.RECIPE, reason="EL Matrix safe shutdown"
            ))
            if not smu_output_off:
                failures.append("SMU OUTPUT OFF could not be authoritatively confirmed")
        else:
            smu_output_off = bool(
                self.control.ownership is SMUOwnership.IDLE
                and self.control.last_shutdown_ok is True
                and self.control.output_confirmed_off
            )
            if not smu_output_off:
                failures.append("SMU OUTPUT OFF/ownership release was not verified")
        routing_off = False
        try:
            routing_off = bool(
                self.relay.safe_smu_output_channels_off("el_matrix_safe_shutdown")
            )
            if not routing_off:
                failures.append("Routing safe OFF could not be verified")
        except Exception as exc:
            failures.append(f"Routing safe OFF failed: {exc}")
        white_light_off = False
        try:
            white_light_off = bool(
                self.relay.safe_white_light_off("el_matrix_safe_shutdown")
            )
            if not white_light_off:
                failures.append("White Light OFF could not be verified")
        except Exception as exc:
            failures.append(f"White Light OFF failed: {exc}")
        ownership_released = self.control.ownership is SMUOwnership.IDLE
        gsp4h_light_off = self.light_service is None
        if self.light_service is not None:
            try:
                gsp4h_light_off = bool(self.light_service.verify_dark())
                if not gsp4h_light_off:
                    failures.append("GSP4H Light OFF could not be verified")
            except Exception as exc:
                failures.append(f"GSP4H Light OFF failed: {exc}")
        if not ownership_released:
            failures.append("SMU ownership was not safely released")
        if failures:
            reason = "; ".join(failures)
            self.control.request_external_interlock(
                "EL Matrix safe shutdown verification failed: " + reason
            )
            raise RuntimeError(reason)
        return {
            "smu_output_off": smu_output_off,
            "routing_off": routing_off,
            "white_light_off": white_light_off,
            "ownership_released": ownership_released,
            "gsp4h_light_off": gsp4h_light_off,
            "ok": True,
        }
