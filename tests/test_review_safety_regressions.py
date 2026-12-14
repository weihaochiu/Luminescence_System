"""Regression cases independently reproduced from the V1.14.1 review."""
from dataclasses import asdict, replace
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock, patch
import tempfile
import unittest

from PySide6.QtGui import QImage
from gui.camera_capture_bridge import CameraCaptureBridge, _PendingCapture
from gui.emergency_manager import EmergencyManager
from gui.el_matrix_runner import ELMatrixRunner
from gui.polarity_measurement import PolarityWiringSession, WiringSelection
from gui.smu_control import SMUInterlockError
from gui.sdk import nncam
from tests.qt_test_utils import ensure_qapplication
from tests.test_camera_scientific import _FakeMonoCamera, _open
from tests.test_emergency_manager import FakeSMUControl, FakeRelayService
from tests import test_recipe_auto_exposure as ae
from tests import test_polarity_wiring as wiring


class ReviewSafetyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ensure_qapplication()

    def test_emergency_blocks_new_operation_and_reentry_during_light_wait(self):
        smu, relay = FakeSMUControl(), FakeRelayService()
        manager = EmergencyManager(smu, relay)
        old = manager.begin_operator_operation()

        def wait_for_dark(**kwargs):
            generation = manager.generation
            with self.assertRaises(SMUInterlockError):
                manager.begin_operator_operation()
            nested = manager.trigger("reentrant")
            self.assertEqual(generation, nested.generation)
            self.assertEqual(1, smu.calls)
            self.assertFalse(manager.token_is_current(old))
            return True

        manager.light_service = SimpleNamespace(verify_dark=wait_for_dark)
        manager.trigger()
        self.assertTrue(manager.token_is_current(manager.begin_operator_operation()))

    def test_trigger_cleanup_can_retry_after_sdk_failure(self):
        camera = _FakeMonoCamera()
        camera.get_ExpTimeRange = lambda: (100, 1_000_000, 1000)
        controller, _ = _open(camera)
        self.addCleanup(controller.close_camera)
        controller.prepare_software_triggered_capture(500000, 200)
        with patch.object(camera, "Trigger", side_effect=RuntimeError("transient failure")):
            with self.assertRaisesRegex(RuntimeError, "transient failure"):
                controller.finish_software_triggered_capture()
        self.assertTrue(controller._software_trigger_capture_active)
        controller.finish_software_triggered_capture()
        self.assertFalse(controller._software_trigger_capture_active)
        self.assertEqual(0, camera.get_Option(nncam.NNCAM_OPTION_TRIGGER))

    def test_ae_deadline_preserves_simultaneous_hardware_error(self):
        harness = ae.RecipeAutoExposureTests()
        harness.app = self.app
        controller = harness.make_controller()
        self.addCleanup(setattr, controller, "_camera", None)
        settings = asdict(ae.auto_recipe().el_matrix)
        settings["auto_timeout_s"] = .01

        def fail_fallback(c, pending, reason):
            c._handle_sdk_event(nncam.NNCAM_EVENT_NOPACKETTIMEOUT)
            self.assertTrue(pending.state["hardware_error"])
            return None

        with patch("gui.recipe_ae_fallback.closest_ae_result", side_effect=fail_fallback):
            results, errors = harness.run_bridge(controller, settings)
        self.assertFalse(results)
        self.assertEqual(1, len(errors))
        self.assertNotIsInstance(errors[0], TimeoutError)
        self.assertIn(f"0x{nncam.NNCAM_EVENT_NOPACKETTIMEOUT:04X}", str(errors[0]))

    def test_trigger_failure_aborts_recipe_ae(self):
        harness = ae.RecipeAutoExposureTests()
        harness.app = self.app
        controller = harness.make_controller()
        self.addCleanup(setattr, controller, "_camera", None)
        results, errors = harness.run_bridge(
            controller, asdict(ae.auto_recipe().el_matrix),
            lambda c: c._handle_sdk_event(nncam.NNCAM_EVENT_TRIGGERFAIL))
        self.assertFalse(results)
        self.assertEqual(1, len(errors))
        self.assertIn(f"0x{nncam.NNCAM_EVENT_TRIGGERFAIL:04X}", str(errors[0]))

    def test_metadata_failure_completes_capture_immediately(self):
        controller, _ = _open(_FakeMonoCamera())
        self.addCleanup(controller.close_camera)
        for name in ("capture_metadata", "frame_capture_metadata"):
            bridge = CameraCaptureBridge(controller)
            pending = _PendingCapture(1, Event(), armed=True)
            bridge._pending = pending
            failure = ValueError("metadata invalid")
            with patch.object(controller, name, side_effect=failure):
                bridge._accept_frame(QImage(4, 3, QImage.Format.Format_RGB888), 1)
            self.assertTrue(pending.event.is_set())
            self.assertIs(failure, pending.exception)
            self.assertIsNone(pending.frame)

    def test_initial_snapshot_failure_still_shuts_hardware_down(self):
        hardware = ae.AutoHardware()
        with tempfile.TemporaryDirectory() as directory:
            runner = ELMatrixRunner(ae.auto_recipe(), hardware, directory,
                                    report_progress=lambda _: None,
                                    is_cancel_requested=lambda: False)
            with patch("gui.el_matrix_runner.save_el_matrix_snapshot",
                       side_effect=OSError("disk full")):
                with self.assertRaisesRegex(OSError, "disk full"):
                    runner.run()
            self.assertTrue(hardware.safe)
            self.assertTrue((runner.run_directory / "measurement_failure.json").is_file())

    def test_new_and_reused_wiring_cannot_override_strong_evidence(self):
        harness = wiring.WiringControlTests()
        harness.setUp()
        self.addCleanup(harness.tearDown)
        harness.control.acquire_recipe()
        for voc, jsc, key in ((.8, -.0000001, "red_n"),
                              (-.8, -.0000001, "red_p"),
                              (.0001, -.002, "red_n"),
                              (.0001, .002, "red_p")):
            for reused in (False, True):
                with self.subTest(voc=voc, jsc=jsc, reused=reused):
                    harness.driver.voc_v, harness.driver.jsc_current_a = voc, jsc
                    selection = WiringSelection(key, "MEASUREMENT")
                    session = PolarityWiringSession(selection, "CH1", "now") if reused else PolarityWiringSession()
                    harness.control.wiring_selector = Mock(return_value=selection)
                    with self.assertRaises(SMUInterlockError):
                        harness.recipe("CH2", session)
                    self.assertFalse(harness.driver.output)
                    self.assertIsNone(harness.control.polarity.factor)
                    if reused:
                        harness.control.wiring_selector.assert_not_called()
