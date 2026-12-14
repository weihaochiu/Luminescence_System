from __future__ import annotations

import json
import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
from PySide6.QtCore import QTimer

from gui.camera_ae_calibration import AECalibrationProfileStore, build_calibration_profile
from gui.camera_capture_bridge import CameraCaptureBridge, _PendingAutoExposure, _PendingCapture
from gui.camera_controller import SDKAutoExposureMode
from gui.camera_preflight_wait import wait_for_camera_validation
from gui.camera_temperature_monitor import CameraTemperatureMonitor
from gui.recipe_ae_fallback import converged_ae_frame_result
from gui.sdk import nncam
from tests.qt_test_utils import ensure_qapplication
from tests.test_camera_ae_calibration import full_curve, identity
from tests.test_camera_exposure import FakeModeCamera, configured_controller, resolution_controller
from tests.test_camera_scientific import _FakeMonoCamera, _install_frame, _open


class CameraReviewRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ensure_qapplication()

    def controller(self, camera=None):
        controller = configured_controller(camera or FakeModeCamera())
        self.addCleanup(controller.close_camera)
        return controller

    def test_immediate_restart_preflight_waits_for_first_frame(self):
        controller, errors = _open(_FakeMonoCamera())
        self.addCleanup(controller.close_camera)
        controller._start_stream()
        self.assertFalse(controller.capture_metadata()["ScientificMeasurementReady"])
        def receive():
            _install_frame(controller)
            controller._pull_live_frame()
        QTimer.singleShot(10, receive)
        self.assertTrue(wait_for_camera_validation(controller, timeout_s=.3))
        self.assertFalse(errors)

    def test_preflight_wait_has_deadline_and_reentry_guard(self):
        controller = self.controller()
        self.assertFalse(wait_for_camera_validation(controller, timeout_s=.01))
        controller._preflight_validation_wait_active = True
        with self.assertRaisesRegex(RuntimeError, "already pending"):
            wait_for_camera_validation(controller, timeout_s=.01)

    def test_preflight_wait_preserves_operation_cancellation(self):
        controller = self.controller()
        with self.assertRaisesRegex(RuntimeError, "cancelled"):
            wait_for_camera_validation(controller, check_active=Mock(side_effect=RuntimeError("cancelled")))
        self.assertFalse(controller._preflight_validation_wait_active)

    def test_resolution_failure_invalidates_old_readiness(self):
        controller = resolution_controller(FakeModeCamera())
        self.addCleanup(controller.close_camera)
        controller._scientific_frame_validated = True
        controller._camera.put_eSize = Mock(side_effect=RuntimeError("configuration failed"))
        controller.set_resolution(0)
        self.assertFalse(controller._scientific_frame_validated)
        self.assertFalse(controller.auto_exposure_roi_verified)
        self.assertIsNone(controller._buffer)
        self.assertIn(("stop",), controller._camera.calls)

    def test_stop_failure_invalidates_frame_before_sdk_call(self):
        from gui.camera_sdk_diagnostics import stop_for_configuration
        controller = self.controller()
        controller._scientific_frame_validated = True
        controller._camera.Stop = Mock(side_effect=RuntimeError("Stop failed"))
        with self.assertRaisesRegex(RuntimeError, "Stop failed"):
            stop_for_configuration(controller, "test")
        self.assertFalse(controller._scientific_frame_validated)

    def test_frame_info_dimension_mismatch_is_rejected(self):
        camera = _FakeMonoCamera()
        controller, errors = _open(camera)
        self.addCleanup(controller.close_camera)
        original = camera.PullImageV4
        def mismatched(*args):
            original(*args)
            args[-1].v3.width += 1
        camera.PullImageV4 = mismatched
        _install_frame(controller)
        controller._pull_live_frame()
        self.assertFalse(controller._scientific_frame_validated)
        self.assertIn("dimensions", errors[-1])

    def test_enable_mismatch_uses_actual_manual_state(self):
        controller = self.controller()
        controller._camera.get_AutoExpoEnable = lambda: 0
        self.assertFalse(controller.enable_continuous_auto_exposure())
        self.assertEqual(SDKAutoExposureMode.MANUAL, controller.sdk_auto_exposure_mode)
        self.assertFalse(controller._continuous_auto_exposure_requested)

    def test_disable_mismatch_preserves_actual_continuous_state(self):
        controller = self.controller()
        controller._camera.get_AutoExpoEnable = lambda: 1
        self.assertFalse(controller.disable_auto_exposure_for_formal_measurement())
        self.assertEqual(SDKAutoExposureMode.CONTINUOUS, controller.sdk_auto_exposure_mode)
        self.assertTrue(controller._continuous_auto_exposure_requested)

    def test_missing_ae_readback_is_unknown(self):
        controller = self.controller()
        controller._camera.get_AutoExpoEnable = Mock(side_effect=RuntimeError("read unavailable"))
        self.assertFalse(controller.disable_auto_exposure_for_formal_measurement())
        self.assertEqual(SDKAutoExposureMode.UNKNOWN, controller.sdk_auto_exposure_mode)
        self.assertIsNone(controller._sdk_auto_exposure_enable_readback)

    def test_calibrated_target_rejects_wrong_policy(self):
        controller = self.controller()
        controller._ae_calibration_profile = build_calibration_profile(identity(), full_curve(), sdk_minimum=16, sdk_maximum=220)
        controller._camera.options[nncam.NNCAM_OPTION_AUTOEXP_POLICY] = 0
        with self.assertRaisesRegex(RuntimeError, "policy=1"):
            controller._write_sdk_auto_exposure_target(controller._camera)

    def test_calibrated_target_rejects_wrong_target_readback(self):
        controller = self.controller()
        controller._ae_calibration_profile = build_calibration_profile(identity(), full_curve(), sdk_minimum=16, sdk_maximum=220)
        controller._camera.get_AutoExpoTarget = lambda: 33
        with self.assertRaisesRegex(RuntimeError, "target mismatch"):
            controller._write_sdk_auto_exposure_target(controller._camera)

    def test_fixed_gain_recipe_does_not_apply_policy_one_calibration(self):
        from gui.camera_recipe_ae import begin_recipe_ae, restore_recipe_ae
        from tests.test_recipe_auto_exposure import AutoCamera, auto_recipe
        controller = self.controller(AutoCamera())
        controller._camera_is_mono, controller._scientific_pull_bits = True, 16
        controller._ae_calibration_profile = build_calibration_profile(identity(), full_curve(), sdk_minimum=16, sdk_maximum=220)
        settings = asdict(auto_recipe().el_matrix)
        settings.update(auto_gain_mode="fixed", auto_gain_percent=200)
        state = {}
        begin_recipe_ae(controller, settings, state)
        self.assertFalse(state["result_metadata"]["RecipeAECalibrationApplied"])
        self.assertEqual(128, state["result_metadata"]["RecipeAESDKTarget"])
        restore_recipe_ae(controller, state)

    def test_manual_gain_bounds_checked_before_hardware_writes(self):
        controller = self.controller()
        with self.assertRaisesRegex(ValueError, "Gain"):
            controller.set_manual_exposure_verified(1000, 801)
        self.assertFalse(controller._camera.calls)

    def test_restore_verifies_manual_gain_readback(self):
        controller = self.controller()
        controller._camera.put_ExpoAGain = lambda gain: None
        with self.assertRaisesRegex(RuntimeError, "readback mismatch"):
            controller.restore_exposure_state({"ExposureReadbackUs": 1000, "GainReadback": 300})

    def test_bridge_does_not_ignore_original_write_failure_with_old_equal_values(self):
        controller = self.controller()
        original = RuntimeError("original gain failure")
        controller._camera.put_ExpoAGain = Mock(side_effect=original)
        bridge = CameraCaptureBridge(controller)
        pending = _PendingCapture(1, Event())
        bridge._pending = pending
        bridge._configure(controller._camera.exposure_us, controller._camera.gain, 1)
        self.assertIs(original, pending.exception)
        self.assertTrue(pending.event.is_set())
        self.assertFalse(pending.armed)

    def test_roi_write_failure_rolls_back_previous_roi_and_ae(self):
        controller = self.controller()
        controller._enable_sdk_auto_exposure(SDKAutoExposureMode.CONTINUOUS)
        original = controller._camera.put_AEAuxRect
        def put(*roi):
            if roi == (1, 0, 2, 2):
                raise RuntimeError("ROI write failed")
            original(*roi)
        controller._camera.put_AEAuxRect = put
        self.assertFalse(controller.set_auto_exposure_roi(1, 0, 2, 2))
        self.assertTrue(controller.auto_exposure_roi_verified)
        self.assertEqual((0, 0, 4, 3), controller.auto_exposure_roi_readback)
        self.assertEqual(SDKAutoExposureMode.CONTINUOUS, controller.sdk_auto_exposure_mode)

    def test_roi_verified_evidence_survives_ae_restore_failure(self):
        controller = self.controller()
        controller._enable_sdk_auto_exposure(SDKAutoExposureMode.CONTINUOUS)
        original = controller._camera.put_AutoExpoEnable
        controller._camera.put_AutoExpoEnable = lambda value: (_ for _ in ()).throw(RuntimeError("AE restore failed")) if value else original(value)
        self.assertFalse(controller.set_auto_exposure_roi(1, 0, 2, 2))
        self.assertTrue(controller.auto_exposure_roi_verified)
        self.assertEqual("VerifiedAERestoreFailed", controller._auto_exposure_roi_verification_status)

    def test_close_stops_before_close_and_invalidates_callbacks(self):
        controller = self.controller()
        events = []
        controller._camera.Stop = lambda: events.append("Stop")
        controller._camera.Close = lambda: events.append("Close")
        generation = controller._stream_generation
        controller.close_camera()
        self.assertEqual(["Stop", "Close"], events)
        self.assertGreater(controller._stream_generation, generation)

    def test_ui_error_does_not_abort_ae_but_hardware_error_does(self):
        controller = self.controller()
        bridge = CameraCaptureBridge(controller)
        pending = _PendingAutoExposure({}, Event(), {})
        bridge._pending_ae = pending
        controller.error_occurred.emit("invalid toolbar value")
        self.assertFalse(pending.event.is_set())
        controller.hardware_error_occurred.emit("USB failed")
        self.assertTrue(pending.state["hardware_error"])
        self.assertTrue(pending.event.is_set())

    def test_restore_rejects_pending_capture_and_releases_reservation(self):
        bridge = CameraCaptureBridge(self.controller())
        bridge._pending = _PendingCapture(1, Event())
        with self.assertRaisesRegex(RuntimeError, "already pending"):
            bridge.restore_state({})
        bridge._pending = None
        completed = Event()
        bridge._maintenance_pending = completed
        with self.assertRaisesRegex(RuntimeError, "already pending"):
            bridge.capture(1, 100, .1, lambda: None)
        bridge._restore_state({}, completed, {})
        self.assertTrue(completed.is_set())
        self.assertIsNone(bridge._maintenance_pending)

    def test_cleanup_timeout_keeps_camera_reserved_until_owner_callback(self):
        bridge = CameraCaptureBridge(self.controller())
        bridge.cleanup_requested.disconnect(bridge._cleanup_trigger_mode)
        with self.assertRaises(TimeoutError):
            bridge._request_trigger_cleanup(timeout_s=.1)
        completed = bridge._maintenance_pending
        self.assertIsNotNone(completed)
        with self.assertRaisesRegex(RuntimeError, "already pending"):
            bridge.capture(1, 100, .1, lambda: None)
        bridge._cleanup_trigger_mode(completed, {})
        self.assertIsNone(bridge._maintenance_pending)

    def test_corrupt_profile_shapes_are_nonfatal_and_valid_profiles_survive(self):
        profile = build_calibration_profile(identity(), full_curve(), sdk_minimum=16, sdk_maximum=220).to_dict()
        bad_roi = {**profile, "ae_roi": [0, 0, 99999, 1]}
        bad_nan = json.loads(json.dumps(profile))
        bad_nan["points"][0]["mean_effective_dn"] = float("nan")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "profiles.json"
            for root in ([], None, {"schema_version": 3, "profiles": None}):
                path.write_text(json.dumps(root), encoding="utf-8")
                self.assertEqual((), AECalibrationProfileStore(path).profiles)
            path.write_text(json.dumps({"schema_version": 3, "profiles": [None, bad_roi, bad_nan, profile]}), encoding="utf-8")
            self.assertEqual(1, len(AECalibrationProfileStore(path).profiles))

    def test_temperature_csv_open_failure_keeps_telemetry_and_can_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            monitor = CameraTemperatureMonitor(lambda: 22., lambda: True, directory)
            self.addCleanup(monitor.stop)
            with patch.object(monitor, "_open_csv", side_effect=OSError("disk failure")):
                monitor.start()
            self.assertTrue(monitor.is_running)
            self.assertIsNone(monitor._csv_stream)
            self.assertEqual(22., monitor.latest_snapshot().value_c)
            monitor.stop()
            monitor.start()
            self.assertIsNotNone(monitor._csv_stream)
            monitor.stop()

    def test_temperature_csv_failure_closes_stream_even_when_flush_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            monitor = CameraTemperatureMonitor(lambda: 22., lambda: True, directory)
            self.addCleanup(monitor.stop)
            monitor.start()
            monitor._close_csv()
            stream = Mock()
            stream.flush.side_effect = OSError("disk full")
            monitor._csv_stream, monitor._csv_writer = stream, Mock()
            monitor.poll_now()
            stream.close.assert_called_once()
            self.assertIsNone(monitor._csv_stream)
            self.assertTrue(monitor.is_running)

    def test_temperature_configured_plausibility_range_is_used(self):
        with tempfile.TemporaryDirectory() as directory:
            monitor = CameraTemperatureMonitor(lambda: 200., lambda: True, directory)
            self.addCleanup(monitor.stop)
            monitor.start()
            self.assertIsNone(monitor.latest_snapshot())
            monitor.stop()
            monitor = CameraTemperatureMonitor(lambda: 200., lambda: True, directory, valid_range_c=(-50, 250))
            self.addCleanup(monitor.stop)
            monitor.start()
            self.assertEqual(200., monitor.latest_snapshot().value_c)
            self.assertIn("Application", monitor.metadata_fields()["CameraTemperatureValiditySource"])
            monitor.stop()

    def test_format_error_keeps_original_hresult_message(self):
        exc = RuntimeError("device cable disconnected")
        exc.hr = 0x80004005
        self.assertIn("device cable disconnected", self.controller()._format_error("capture", exc))

    def test_frame_rate_failure_is_logged_once_until_recovery(self):
        controller = self.controller()
        controller._camera.get_FrameRate = Mock(side_effect=RuntimeError("frame rate failed"))
        with self.assertLogs("gui.camera_controller", level="ERROR") as output:
            controller._poll_frame_rate()
            controller._poll_frame_rate()
        self.assertEqual(1, len(output.records))

    def test_convergence_requires_matching_fresh_frame_and_effective_dn(self):
        controller = self.controller()
        candidate = {"sequence": 3, "exposure_us": 1000, "gain_percent": 100,
                     "dn_max": 4095, "error_dn": .5, "mean_dn": 2048,
                     "target_dn": 2047.5, "timestamp_us": 100}
        pending = _PendingAutoExposure({}, Event(), {
            "convergence_settings": (1000, 100), "convergence_minimum_sequence": 3,
            "latest_frame": candidate, "result_metadata": {"RecipeAEROI": (0, 0, 4, 3),
                                                          "RecipeAEROIStreamGeneration": 0}})
        with patch("gui.recipe_ae_fallback.verify_recipe_ae_roi"), patch("gui.recipe_ae_fallback.verify_recipe_ae_configuration"):
            candidate["sequence"] = 2
            self.assertIsNone(converged_ae_frame_result(controller, pending))
            candidate["sequence"] = 3
            candidate["gain_percent"] = 200
            self.assertIsNone(converged_ae_frame_result(controller, pending))
            candidate["gain_percent"] = 100
            result = converged_ae_frame_result(controller, pending)
            self.assertEqual(2048, result["metadata"]["RecipeAEConvergedMeanEffectiveDN"])
            self.assertEqual("EffectiveDN", result["metadata"]["RecipeAEDNUnit"])
            candidate["error_dn"] = 1000
            with patch("gui.recipe_ae_fallback.closest_ae_result", return_value={"fallback": True}) as fallback:
                self.assertEqual({"fallback": True}, converged_ae_frame_result(controller, pending))
                self.assertEqual("SDK_CONVERGED_DN_MISMATCH", fallback.call_args.args[-1])
