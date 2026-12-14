from __future__ import annotations

import csv
import json
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import tifffile
from gui.recipe_store import Recipe
from gui.el_matrix_plan import ELMatrixPlan
from gui.el_matrix_runner import ELMatrixRunner
from gui.measurement_execution_plan import build_measurement_execution_plan
from gui.measurement_snapshot import build_el_matrix_snapshot
from gui.pixel_csv_postprocessor import PixelCSVPostprocessor
from gui.measurement_worker import MeasurementCancelled
from tests.test_recipe_auto_exposure import AutoHardware
from tests.qt_test_utils import ensure_qapplication


def pl_recipe():
    recipe = Recipe()
    recipe.polarity.enabled = False
    recipe.dark_iv.enabled = False
    recipe.el_matrix.shared_dark_stabilization_s = 0
    recipe.el_matrix.current_density_ma_cm2 = [2]
    recipe.el_matrix.exposures_ms = [500]
    recipe.el_matrix.gains_percent = [200]
    recipe.pl.enabled = True
    recipe.pl.light_stabilization_s = recipe.pl.circuit_stabilization_s = 0
    recipe.output.format_jpg_with_footer = False
    return recipe


class PLHardware(AutoHardware):
    def start_pl_light(self, settings, check_cancel):
        check_cancel()
        self.events.append(("pl_on", settings.light_channel, settings.light_intensity))

    def prepare_pl_mode(self, channel, mode, settings, check_cancel):
        check_cancel()
        self.output_off()
        self.clear_routing()
        self.events.append(("pl_mode", channel, mode))
        if mode == "PL_SC":
            self.route_channel(channel, check_cancel)
            self.set_voltage(0.0, settings.current_compliance_ma)

    def verify_pl_state(self, channel, mode, settings, check_cancel):
        check_cancel()
        self.events.append(("pl_verified", channel, mode))

    def stop_pl_light(self):
        self.events.append("pl_off")

    def set_channel_roi(self, roi, check_cancel):
        check_cancel()
        self.events.append(("roi", tuple(roi)))

    def readback(self):
        self.events.append("readback")
        return SimpleNamespace(current_a=-0.0001, voltage_v=0.0)


class RecipePLExecutionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ensure_qapplication()

    def runner(self, recipe, hardware, directory, **kwargs):
        return ELMatrixRunner(recipe, hardware, directory, report_progress=lambda _event: None,
                              is_cancel_requested=lambda: False, **kwargs)

    def records(self, runner):
        with (runner.run_directory / "measurement_manifest.csv").open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        self.assertTrue(all(None not in row for row in rows))
        return rows

    def test_el_oc_sc_then_unique_dark_with_maximum_required_repeats(self):
        recipe = pl_recipe()
        recipe.pl.oc.repeat = 2
        recipe.pl.sc.repeat = 3
        hardware = PLHardware(((500000, 200), (1000000, 200)))
        with tempfile.TemporaryDirectory() as directory:
            runner = self.runner(recipe, hardware, directory)
            result = runner.run()
            self.assertEqual(11, result["captures"])
            rows = self.records(runner)
            self.assertEqual(["DARK", "EL", "DARK"] + ["PL_OC"] * 2 + ["DARK"] * 3 + ["PL_SC"] * 3,
                             [row["MeasurementType"] for row in rows])
            self.assertEqual([500, 500, 1000, 1000, 1000], [float(row["Exposure"]) for row in rows if row["MeasurementType"] == "DARK"])
            self.assertEqual(2, len([item for item in hardware.events if isinstance(item, tuple) and item[0] == "ae"]))
            self.assertIn(("set_voltage", 0.0, 20.0), hardware.events)
            self.assertLess(hardware.events.index("prepare_dark"), hardware.events.index(("pl_on", 1, 128)))
            self.assertTrue(hardware.safe)

    def test_pl_only_multiple_channels_share_roi_and_matched_pixel_csv_dark(self):
        recipe = pl_recipe()
        recipe.el_matrix.enabled = False
        recipe.channels[2].enabled = True
        recipe.output.export_pixel_csv = True
        recipe.output.pixel_csv_exposure_normalized = True
        hardware = PLHardware(((100000, 200), (200000, 200)) * 2)
        rois = {"CH1": [0, 0, 2, 2], "CH3": [2, 1, 2, 2]}
        snapshot = build_el_matrix_snapshot(recipe,
            execution_order=build_measurement_execution_plan(recipe).to_dict()["steps"],
            camera={"ImageWidth": 4, "ImageHeight": 3, "ChannelROIs": rois},
            smu={}, relay_mapping={}, polarity_settings={}, sample_ids={"CH1": "A", "CH3": "B"})
        with tempfile.TemporaryDirectory() as directory:
            runner = self.runner(recipe, hardware, directory, measurement_snapshot=snapshot,
                                 sample_ids={"CH1": "A", "CH3": "B"})
            result = runner.run()
            self.assertEqual(6, result["captures"])
            rows = self.records(runner)
            self.assertEqual(["PL_OC", "PL_SC", "PL_OC", "PL_SC"], [row["MeasurementType"] for row in rows if row["MeasurementType"] != "DARK"])
            self.assertFalse(any(row["MeasurementType"] == "EL" for row in rows))
            for row in rows:
                self.assertEqual(rois[row["Channel"]], json.loads(row["ChannelROI"]))
                self.assertEqual((2, 2), tifffile.imread(row["RawTiffPath"]).shape)
            postprocess = PixelCSVPostprocessor(runner.run_directory, result["safe_shutdown"]).run()
            self.assertEqual("completed", postprocess["status"])
            corrected = list(runner.run_directory.rglob("*_pixels_dark_corrected.csv"))
            self.assertEqual(4, len(corrected))
            for path in corrected:
                with path.open(encoding="utf-8-sig", newline="") as stream:
                    matrix = list(csv.reader(stream))
                self.assertTrue(np.all(np.asarray([row[2] for row in matrix[1:]], dtype=float) == 0))

    def test_cancellation_during_sc_preserves_oc_and_turns_light_off(self):
        class CancelHardware(PLHardware):
            def prepare_pl_mode(self, channel, mode, settings, check_cancel):
                if mode == "PL_SC":
                    raise MeasurementCancelled()
                return super().prepare_pl_mode(channel, mode, settings, check_cancel)
        recipe = pl_recipe()
        recipe.el_matrix.enabled = False
        hardware = CancelHardware(((100000, 200),))
        with tempfile.TemporaryDirectory() as directory:
            runner = self.runner(recipe, hardware, directory)
            with self.assertRaises(MeasurementCancelled):
                runner.run()
            self.assertEqual(["DARK", "PL_OC"], [row["MeasurementType"] for row in self.records(runner)])
            self.assertIn("pl_off", hardware.events)
            self.assertTrue(hardware.safe)

    def test_dark_iv_only_has_no_el_pl_or_dark_images(self):
        recipe = pl_recipe()
        recipe.el_matrix.enabled = recipe.pl.enabled = False
        recipe.dark_iv.enabled = True
        recipe.dark_iv.dark_stabilization_s = 0
        hardware = PLHardware(())
        self.assertEqual(0, ELMatrixPlan(recipe).estimate().overall_captures)
        with tempfile.TemporaryDirectory() as directory:
            runner = self.runner(recipe, hardware, directory)
            result = runner.run()
            self.assertEqual(0, result["captures"])
            self.assertIn("dark_iv", hardware.events)
            self.assertNotIn("pl_off", hardware.events)


class RecipePLHardwareTests(unittest.TestCase):
    def adapter(self):
        from gui.el_matrix_hardware import ELMatrixHardwareAdapter
        from gui.smu_control import SMUOwnership
        control = SimpleNamespace(ownership=SMUOwnership.RECIPE, output_enabled=False, output_confirmed_off=True,
            recipe_output_off=Mock(), confirm_output_off_for_routing=Mock(return_value=True),
            recipe_output=Mock(return_value=0.0),
            recipe_readback=Mock(return_value=SimpleNamespace(voltage_v=0.0, current_a=-0.001)))
        return ELMatrixHardwareAdapter(control, Mock(), Mock(), None, light_service=Mock())

    def test_oc_requires_all_routing_open_and_smu_off_without_source_command(self):
        adapter = self.adapter()
        adapter.prepare_pl_mode("CH2", "PL_OC", pl_recipe().pl, lambda: None)
        adapter.relay.verify_smu_output_channel_state.assert_called_with(None, "recipe_pl")
        adapter.control.recipe_output.assert_not_called()
        adapter.control.confirm_output_off_for_routing.assert_called_once()

    def test_sc_routes_current_channel_and_applies_zero_volts_and_current_compliance(self):
        adapter = self.adapter()
        adapter.prepare_pl_mode("CH3", "PL_SC", pl_recipe().pl, lambda: None)
        self.assertEqual("Ch3", adapter.relay.select_smu_output_channel.call_args.args[0])
        adapter.control.recipe_output.assert_called_once_with("CV", 0.0, 0.020)
        adapter.relay.verify_smu_output_channel_state.assert_called_with("Ch3", "recipe_pl")

    def test_sc_rejects_nonfinite_or_excessive_voltage_and_current_readback(self):
        for voltage, current in ((float("nan"), 0), (4, 0), (0, 0.021)):
            with self.subTest(voltage=voltage, current=current):
                adapter = self.adapter()
                adapter.control.recipe_readback.return_value = SimpleNamespace(voltage_v=voltage, current_a=current)
                with self.assertRaises(RuntimeError):
                    adapter.verify_pl_state("CH1", "PL_SC", pl_recipe().pl, lambda: None)


if __name__ == "__main__":
    unittest.main()
