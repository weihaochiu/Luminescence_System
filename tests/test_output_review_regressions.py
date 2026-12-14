from __future__ import annotations
import csv
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
from gui.dark_iv_chart import device_voltage_v
from gui.el_matrix_runner import ELMatrixRunner
from gui.el_matrix_hardware import ELMatrixHardwareAdapter
from gui.el_matrix_preflight import collect_preflight_warnings, validate_output_names
from gui.measurement_output import append_manifest, capture_timestamp, save_matrix_capture, sha256_file, sanitize_filename
from gui.measurement_snapshot import build_el_matrix_snapshot, verify_snapshot_hash
from gui.measurement_execution_plan import build_measurement_execution_plan
from gui.measurement_worker import MeasurementCancelled
from gui.pixel_csv_postprocessor import PixelCSVPostprocessor, PixelCSVPostprocessError
from gui.recipe_capture_profiles import resolve_capture_profiles
from gui.recipe_roi import channel_roi_warnings
from gui.smu_control import SMUComplianceError, SMUOwnership
from tests import test_el_matrix as matrix
from tests import test_pixel_csv_postprocessor as pixels
from tests import test_recipe_auto_exposure as auto
from tests import test_recipe_pl_execution as pl
from tests.qt_test_utils import ensure_qapplication


class OutputReviewRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ensure_qapplication()

    def runner(self, recipe, hardware, root, **kwargs):
        return ELMatrixRunner(recipe, hardware, root, report_progress=lambda _: None,
                              is_cancel_requested=lambda: False, **kwargs)

    def records(self, runner):
        with (runner.run_directory / "measurement_manifest.csv").open(encoding="utf-8-sig", newline="") as stream:
            return list(csv.DictReader(stream))

    def test_manual_dark_is_durable_before_first_output(self):
        recipe = matrix._small_recipe(1)
        recipe.dark_iv.enabled = recipe.polarity.enabled = False
        hardware = matrix._FakeHardware()
        with tempfile.TemporaryDirectory() as directory:
            runner = self.runner(recipe, hardware, directory)
            runner.run()
            rows = self.records(runner)
            self.assertEqual("DARK", rows[0]["MeasurementType"])
            first_output = next(index for index, event in enumerate(hardware.events)
                                if isinstance(event, tuple) and event[0] == "set_current")
            self.assertTrue(any(isinstance(event, tuple) and event[0] == "capture"
                                for event in hardware.events[:first_output]))
            self.assertFalse(hasattr(runner, "_shared_dark_frames"))

    def test_second_ae_failure_keeps_first_light_and_matching_dark(self):
        class Hardware(auto.AutoHardware):
            def auto_exposure(self, settings, check_cancel):
                if any(isinstance(event, tuple) and event[0] == "ae" for event in self.events):
                    raise RuntimeError("second condition failed")
                return super().auto_exposure(settings, check_cancel)
        with tempfile.TemporaryDirectory() as directory:
            runner = self.runner(auto.auto_recipe(), Hardware(), directory)
            with self.assertRaisesRegex(RuntimeError, "second condition"):
                runner.run()
            rows = self.records(runner)
            self.assertEqual(["DARK", "DARK", "EL", "EL"], [row["MeasurementType"] for row in rows])
            self.assertTrue(all(Path(row["RawTiffPath"]).is_file() for row in rows))
            self.assertTrue((runner.run_directory / "final_files_manifest.csv").is_file())

    def test_cancel_during_dark_never_restores_excitation(self):
        class Hardware(auto.AutoHardware):
            def prepare_shared_dark(self):
                super().prepare_shared_dark()
                raise MeasurementCancelled()
        hardware = Hardware()
        with tempfile.TemporaryDirectory() as directory:
            runner = self.runner(auto.auto_recipe(), hardware, directory)
            with self.assertRaises(MeasurementCancelled):
                runner.run()
            self.assertEqual(1, len([event for event in hardware.events if isinstance(event, tuple) and event[0] == "set_current"]))
            self.assertFalse(list(runner.run_directory.rglob("*.tiff")))
            self.assertTrue(hardware.safe)

    def test_compliance_frame_is_saved_before_error_is_propagated(self):
        reading = SimpleNamespace(voltage_v=1.1, current_a=.002, power_w=.0022,
                                  output_enabled=False, compliance_tripped=True)
        hardware = matrix._FakeHardware()
        hardware.readback = Mock(side_effect=SMUComplianceError("compliance", reading))
        recipe = matrix._small_recipe(1)
        recipe.dark_iv.enabled = recipe.polarity.enabled = False
        with tempfile.TemporaryDirectory() as directory:
            runner = self.runner(recipe, hardware, directory)
            with self.assertRaises(SMUComplianceError):
                runner.run()
            row = next(row for row in self.records(runner) if row["MeasurementType"] == "EL")
            self.assertEqual("True", row["ComplianceTripped"])
            self.assertEqual("compliance_tripped", row["CaptureStatus"])
            self.assertTrue(Path(row["RawTiffPath"]).is_file())
            self.assertTrue(hardware.safe)

    def test_interrupted_iv_keeps_each_reported_point(self):
        class Hardware(matrix._FakeHardware):
            def run_dark_iv(self, settings, check_cancel, report_point):
                super().run_dark_iv(settings, check_cancel, report_point)
                raise MeasurementCancelled()
        recipe = matrix._small_recipe(1)
        recipe.el_matrix.dark_frame_enabled = False
        with tempfile.TemporaryDirectory() as directory:
            runner = self.runner(recipe, Hardware(), directory)
            with self.assertRaises(MeasurementCancelled):
                runner.run()
            (path,) = sorted(runner.run_directory.rglob("dark_iv.csv"))
            with path.open(encoding="utf-8-sig", newline="") as stream:
                self.assertEqual(1, len(list(csv.DictReader(stream))))

    def test_sc_only_light_precedes_zero_volts_including_dark_restore(self):
        recipe = pl.pl_recipe()
        recipe.el_matrix.enabled = recipe.pl.oc.enabled = False
        hardware = pl.PLHardware(((500000, 200),))
        with tempfile.TemporaryDirectory() as directory:
            self.runner(recipe, hardware, directory).run()
        on_indices = [index for index, event in enumerate(hardware.events)
                      if isinstance(event, tuple) and event[0] == "pl_on"]
        zero_indices = [index for index, event in enumerate(hardware.events)
                        if isinstance(event, tuple) and event[0] == "set_voltage"]
        self.assertEqual(2, len(on_indices))
        self.assertEqual(2, len(zero_indices))
        self.assertTrue(all(on < zero for on, zero in zip(on_indices, zero_indices)))

    def test_pl_dark_metadata_has_explicit_profile_provenance(self):
        recipe = pl.pl_recipe()
        recipe.el_matrix.enabled = False
        hardware = pl.PLHardware(((500000, 200), (500000, 200)))
        with tempfile.TemporaryDirectory() as directory:
            runner = self.runner(recipe, hardware, directory)
            runner.run()
            rows = self.records(runner)
            dark = json.loads(Path(next(row for row in rows if row["MeasurementType"] == "DARK")["MetadataJsonPath"]).read_text(encoding="utf-8"))
            self.assertEqual("manual", dark["RecipeExposureMode"])
            self.assertNotIn("RecipeAEStatus", dark)
            with Path(dark["DarkProfileProvenancePath"]).open(encoding="utf-8-sig", newline="") as stream:
                self.assertEqual(["PL_OC", "PL_SC"], [row["SourceMeasurementType"] for row in csv.DictReader(stream)])
            oc = next(row for row in rows if row["MeasurementType"] == "PL_OC")
            self.assertEqual("polarity_check_statistics", oc["VocSource"])
            self.assertEqual("not_measured_open_routing", oc["PLCaptureVocStatus"])

    def test_invalid_or_missing_capture_metadata_never_completes(self):
        for failure in ("corrupt", "missing_tiff", "no_tiff_path", "missing_metadata"):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                pixels._snapshot(root, raw=True, corrected=False, normalized=False)
                path = pixels._capture(root, "el", "EL", 10)
                append_manifest(root / "measurement_manifest.csv", json.loads(path.read_text(encoding="utf-8")))
                if failure == "corrupt":
                    path.write_text("{")
                elif failure == "missing_tiff":
                    (root / "el.tiff").unlink()
                elif failure == "no_tiff_path":
                    payload = json.loads(path.read_text(encoding="utf-8")); payload.pop("RawTiffPath")
                    path.write_text(json.dumps(payload))
                else:
                    path.unlink()
                with self.assertRaises(PixelCSVPostprocessError):
                    PixelCSVPostprocessor(root, pixels.SAFE).run()
                self.assertEqual("failed", json.loads((root / "postprocess_status.json").read_text(encoding="utf-8"))["status"])

    def test_duplicate_dark_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pixels._snapshot(root, raw=False, corrected=True, normalized=False)
            for name in ("dark_a", "dark_b"):
                pixels._capture(root, name, "DARK", 1)
            with self.assertRaisesRegex(PixelCSVPostprocessError, "duplicate Shared Dark"):
                PixelCSVPostprocessor(root, pixels.SAFE).run()

    def test_rerun_drops_jobs_no_longer_requested(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pixels._snapshot(root, raw=True, corrected=True, normalized=False)
            pixels._capture(root, "dark", "DARK", 1)
            pixels._capture(root, "el", "EL", 10)
            processor = PixelCSVPostprocessor(root, pixels.SAFE)
            self.assertEqual(3, len(processor.run()["records"]))
            pixels._snapshot(root, raw=False, corrected=True, normalized=False)
            status = processor.run()
            self.assertEqual(1, len(status["records"]))
            payload = json.loads((root / "el.json").read_text(encoding="utf-8"))
            self.assertEqual(["DarkCorrected"], list(payload["PixelCsvPaths"]))

    def test_actual_dark_exposure_and_gain_must_match_without_scaling(self):
        for field, value in (("ActualExposureMs", 12), ("ActualGainPercent", 200)):
            with self.subTest(field=field), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                pixels._snapshot(root, raw=False, corrected=True, normalized=False)
                pixels._capture(root, "dark", "DARK", 1)
                path = pixels._capture(root, "el", "EL", 10)
                payload = json.loads(path.read_text(encoding="utf-8")); payload[field] = value
                path.write_text(json.dumps(payload))
                with self.assertRaisesRegex(PixelCSVPostprocessError, "Actual exposure/Gain"):
                    PixelCSVPostprocessor(root, pixels.SAFE).run()

    def test_multiformat_failure_does_not_publish_capture(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            recipe = matrix._small_recipe(1)
            recipe.output.format_png = True
            with patch("PIL.Image.Image.save", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    save_matrix_capture(np.zeros((2, 2), dtype=np.uint16), None, root / "capture",
                                        {"MeasurementType": "EL", "SensorBitDepth": 12, "RawValueAlignment": "right"}, recipe.output)
            self.assertEqual([], list(root.iterdir()))

    def test_manifest_replace_failure_preserves_previous_complete_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "manifest.csv"
            append_manifest(path, {"A": 1})
            before = path.read_bytes()
            with patch.object(Path, "replace", side_effect=OSError("replace failed")):
                with self.assertRaises(OSError):
                    append_manifest(path, {"A": 2, "B": 3})
            self.assertEqual(before, path.read_bytes())
            self.assertEqual([path], list(path.parent.iterdir()))

    def test_failed_postprocessing_refreshes_final_inventory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pixels._snapshot(root, raw=True, corrected=False, normalized=False)
            pixels._capture(root, "el", "EL", 10)
            (root / "el.tiff").write_bytes(b"broken")
            with self.assertRaises(PixelCSVPostprocessError):
                PixelCSVPostprocessor(root, pixels.SAFE).run()
            with (root / "final_files_manifest.csv").open(encoding="utf-8-sig", newline="") as stream:
                for row in csv.DictReader(stream):
                    self.assertEqual(sha256_file(row["AbsolutePath"]), row["Sha256"])

    def test_snapshot_binds_actual_run_path_and_rejects_sample_mismatch(self):
        recipe = matrix._small_recipe(1)
        snapshot = build_el_matrix_snapshot(recipe, execution_order=build_measurement_execution_plan(recipe).to_dict()["steps"],
            camera={}, smu={}, relay_mapping={}, polarity_settings={}, sample_ids={"CH1": "A"})
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "Sample IDs"):
                self.runner(recipe, matrix._FakeHardware(), directory, measurement_snapshot=snapshot, sample_ids={"CH1": "B"})
            runner = self.runner(recipe, matrix._FakeHardware(), directory, measurement_snapshot=snapshot)
            self.assertEqual("A", runner.sample_ids["CH1"])
            self.assertEqual(str(runner.run_directory.resolve()), runner.snapshot["output_directory"])
            self.assertTrue(verify_snapshot_hash(runner.snapshot))
            self.assertEqual("", snapshot["output_directory"])

    def test_missing_measured_voltage_is_not_replaced_with_command(self):
        self.assertIsNone(device_voltage_v({"SetVoltageV": 1, "PolarityFactor": 1}))
        self.assertEqual(-.9, device_voltage_v({"MeasuredVoltageV": .9, "PolarityFactor": -1}))

    def test_timestamp_has_timezone_and_milliseconds(self):
        value = capture_timestamp(datetime(2026, 12, 14, 2, 3, 4, 123456, tzinfo=timezone.utc))
        self.assertIn(".123", value)
        self.assertIsNotNone(datetime.fromisoformat(value).utcoffset())

    def test_roi_watchdog_and_path_warnings(self):
        self.assertEqual(3, len(channel_roi_warnings({"CH1": (0, 0, 2, 2), "CH2": (0, 0, 2, 2)})))
        self.assertTrue(collect_preflight_warnings(matrix._small_recipe(1), max_recipe_time_s=.001, max_output_time_s=.001))
        self.assertTrue(validate_output_names({"CH1": "A" * 100}, "."))
        self.assertEqual("_CON", sanitize_filename("CON"))

    def test_emergency_shutdown_waits_for_authoritative_smu_result(self):
        control = SimpleNamespace(ownership=SMUOwnership.EMERGENCY, emergency_latched=True,
                                  request_external_interlock=Mock())
        def finished(timeout_s):
            control.ownership = SMUOwnership.IDLE
            return True
        control.wait_for_emergency_shutdown = Mock(side_effect=finished)
        relay = SimpleNamespace(safe_smu_output_channels_off=Mock(return_value=True), safe_white_light_off=Mock(return_value=True))
        result = ELMatrixHardwareAdapter(control, relay, None, None).safe_shutdown()
        self.assertTrue(result["ok"])
        control.wait_for_emergency_shutdown.assert_called_once_with(timeout_s=30.0)
        control.request_external_interlock.assert_not_called()

    def test_shared_ae_validation_rejects_truncation_and_nonfinite_results(self):
        for value in (True, float("nan"), 100.5, "200"):
            with self.subTest(value=value), self.assertRaisesRegex(RuntimeError, "invalid Exposure/Gain"):
                resolve_capture_profiles(auto.auto_recipe().el_matrix, {"gain_percent": value, "exposure_us": 500000, "metadata": {}})
