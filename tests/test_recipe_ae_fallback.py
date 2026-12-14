from __future__ import annotations

from dataclasses import asdict
import threading
import time
import unittest
from unittest.mock import patch

import numpy as np
from PySide6.QtGui import QImage
from gui.camera_capture_bridge import CameraCaptureBridge
from gui.camera_controller import CameraController, SDKAutoExposureMode
from gui.sdk import nncam
from tests.qt_test_utils import ensure_qapplication
from tests.test_recipe_auto_exposure import AutoCamera, auto_recipe


class RecipeAEFallbackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ensure_qapplication()

    def run_ae(self, action, *, timeout=0.15):
        controller = CameraController()
        controller._camera = camera = AutoCamera()
        controller._width, controller._height = 4, 3
        controller._camera_is_mono = True
        controller._scientific_pull_bits = 16
        controller._sensor_bit_depth = 12
        controller._raw_value_alignment = "right"
        controller._auto_exposure_roi_readback = (0, 0, 4, 3)
        controller._auto_exposure_roi_verified = True
        bridge = CameraCaptureBridge(controller)
        settings = asdict(auto_recipe().el_matrix)
        settings["auto_timeout_s"] = timeout
        results, failures = [], []
        def run():
            try:
                results.append(bridge.auto_exposure(settings, lambda: None))
            except Exception as exc:
                failures.append(exc)
        worker = threading.Thread(target=run)
        worker.start()
        dispatched = False
        deadline = time.monotonic() + 5
        while worker.is_alive() and time.monotonic() < deadline:
            self.app.processEvents()
            if not dispatched and controller.sdk_auto_exposure_mode is SDKAutoExposureMode.ONCE:
                dispatched = True
                self.frames(controller)
                action(controller, camera)
            time.sleep(0.002)
        worker.join(0.1)
        try:
            self.assertFalse(worker.is_alive())
            self.assertEqual(0, camera.auto_exposure_enable)
            self.assertEqual((350000, 30, 500, 100), camera.auto_range)
            return results, failures
        finally:
            controller.close_camera()

    def frames(self, controller):
        # Brightness fades while native AE changes its settings. The second
        # frame is closest, even though camera getters now describe another.
        for sequence, dn, exposure, gain in ((1, 2400, 100000, 100),
                                               (2, 2050, 200000, 200),
                                               (3, 1400, 300000, 300)):
            controller._frame_sequence = sequence
            controller._scientific_frame_validated = True
            controller._frame_capture_metadata[sequence] = {
                "FrameExposureGainMetadataValid": True, "FrameExposureUs": exposure,
                "FrameGainPercent": gain, "FrameTimestampUs": sequence * 1000000}
            controller.scientific_frame_ready.emit(np.full((3, 4), dn, np.uint16), QImage(), sequence)

    def test_native_failure_uses_closest_frame_parameters_and_marks_fallback(self):
        results, failures = self.run_ae(lambda controller, _camera:
                                      controller._handle_sdk_event(nncam.NNCAM_EVENT_AUTOEXPO_CONVFAIL))
        self.assertEqual([], failures)
        result = results[0]
        self.assertEqual((200000, 200), (result["exposure_us"], result["gain_percent"]))
        self.assertFalse(result["metadata"]["RecipeAEConverged"])
        self.assertEqual("SDK_CONVFAIL", result["metadata"]["RecipeAEFallbackReason"])
        self.assertEqual(2050, result["metadata"]["RecipeAEBestMeanDN"])
        self.assertTrue(result["metadata"]["RecipeAERawDNDeclined"])

    def test_timeout_uses_closest_candidate_without_marking_success(self):
        results, failures = self.run_ae(lambda _controller, _camera: None)
        self.assertEqual([], failures)
        self.assertEqual("TIMEOUT", results[0]["metadata"]["RecipeAEFallbackReason"])
        self.assertEqual("FallbackClosestDN", results[0]["metadata"]["RecipeAEStatus"])

    def test_hardware_error_does_not_use_best_candidate(self):
        results, failures = self.run_ae(lambda controller, _camera:
                                      controller.hardware_error_occurred.emit("USB connection failed"))
        self.assertEqual([], results)
        self.assertIn("USB connection failed", str(failures[0]))

    def test_roi_drift_blocks_fallback(self):
        def action(controller, camera):
            camera.ae_aux_rect = (0, 0, 2, 2)
            controller._handle_sdk_event(nncam.NNCAM_EVENT_AUTOEXPO_CONVFAIL)
        results, failures = self.run_ae(action)
        self.assertEqual([], results)
        self.assertIn("ROI changed", str(failures[0]))

    def test_missing_frame_metadata_is_not_replaced_by_current_getters(self):
        with patch.object(self, "frames", return_value=None):
            results, failures = self.run_ae(lambda controller, _camera:
                                          controller._handle_sdk_event(nncam.NNCAM_EVENT_AUTOEXPO_CONVFAIL))
        self.assertEqual([], results)
        self.assertEqual(1, len(failures))


if __name__ == "__main__":
    unittest.main()
