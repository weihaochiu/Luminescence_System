from __future__ import annotations

from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from core.error_reporter import ErrorReporter
from gui.configuration_recovery import ensure_configuration_ready, require_relay_configuration_idle
from gui.main_window_measurement import begin_el_matrix_measurement, _wait_for_camera_preflight
from gui.relay_controller import RelayError


class ReviewIntegrationTests(unittest.TestCase):
    def test_corrupt_store_blocks_until_successfully_saved(self):
        store = SimpleNamespace(load_error="Invalid recipe", path="recipes.json")
        window = SimpleNamespace(recipe_store=store, error_reporter=ErrorReporter())
        self.assertFalse(ensure_configuration_ready(window))
        self.assertIn("recipes.json", window.error_reporter.history()[-1].context.actual)
        store.load_error = ""
        self.assertTrue(ensure_configuration_ready(window))

    def test_manual_owner_cannot_rescan_relay(self):
        control = SimpleNamespace(is_busy=False, ownership=SimpleNamespace(value="MANUAL"))
        window = SimpleNamespace(smu_manager=SimpleNamespace(control=control))
        with self.assertRaises(RelayError):
            require_relay_configuration_idle(window)
        control.ownership.value = "IDLE"
        require_relay_configuration_idle(window)

    def test_nested_preflight_cannot_start_a_second_measurement(self):
        window = SimpleNamespace()
        with patch("gui.main_window_measurement._begin_el_matrix_measurement",
                   side_effect=lambda target: begin_el_matrix_measurement(target)) as start:
            begin_el_matrix_measurement(window)
        start.assert_called_once_with(window)
        self.assertFalse(window._preflight_in_progress)

    def test_emergency_during_camera_validation_cancels_start(self):
        emergency = SimpleNamespace(generation=1)
        window = SimpleNamespace(controller=Mock(), emergency_manager=emergency, error_reporter=ErrorReporter())
        def wait(_controller, *, check_active):
            emergency.generation += 1
            check_active()
            return True
        with patch("gui.camera_preflight_wait.wait_for_camera_validation", side_effect=wait):
            self.assertFalse(_wait_for_camera_preflight(window))
        self.assertEqual("camera_validation_wait", window.error_reporter.history()[-1].context.operation)
