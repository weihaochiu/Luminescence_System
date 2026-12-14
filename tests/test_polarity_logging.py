"""Verify automatic/manual decisions reach the real rotating log and export."""
from __future__ import annotations

import json
import logging
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zipfile

from gui.app import _configure_logging
from gui.log_export import create_log_zip
from gui.measurement_worker import MeasurementCancelled
from gui.polarity_measurement import PolarityWiringSession, WiringSelection
from gui.smu_control import SMUOwnership
from tests import test_smu_manual_sequence as sequence


class PolarityFileLoggingTests(unittest.TestCase):
    def setUp(self):
        self.h = sequence.ManualSMUSequenceTests()
        self.h.setUp()
        self.addCleanup(self.h.tearDown)
        self.control, self.driver = self.h.control, self.h.driver
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root_path = Path(self.directory.name)
        root = logging.getLogger()
        previous_handlers, previous_level = root.handlers[:], root.level
        control_logger = logging.getLogger("gui.smu_control")
        previous_control_level = control_logger.level
        for handler in previous_handlers:
            root.removeHandler(handler)

        def restore_logging():
            for handler in root.handlers[:]:
                root.removeHandler(handler)
                handler.close()
            for handler in previous_handlers:
                root.addHandler(handler)
            root.setLevel(previous_level)
            control_logger.setLevel(previous_control_level)

        self.addCleanup(restore_logging)
        control_logger.setLevel(logging.NOTSET)
        with patch("gui.app.QStandardPaths.writableLocation", return_value=str(self.root_path)):
            _configure_logging()
        self.log_path = self.root_path / "logs" / "luminescence_system.log"

    def records(self):
        for handler in logging.getLogger().handlers:
            handler.flush()
        return [json.loads(line.split("POLARITY_DECISION ", 1)[1])
                for line in self.log_path.read_text(encoding="utf-8").splitlines()
                if "POLARITY_DECISION " in line]

    def run_flow(self, workflow):
        if workflow == "MANUAL":
            self.assertTrue(self.h.request())
            self.h.wait_until(lambda: not self.control.is_busy)
        else:
            self.control.acquire_recipe()
            self.control.recipe_polarity_measurement(
                self.h.sampling_settings(), 2.0, channel="Ch1",
                light_on=lambda: None, light_off=lambda: None,
                check_cancel=lambda: None, wait_ms=lambda _: None, status=lambda _: None,
            )

    def test_automatic_both_directions_in_manual_and_recipe_are_written(self):
        for workflow in ("MANUAL", "RECIPE"):
            for factor, state, direction in ((1, "NORMAL", "POSITIVE"), (-1, "REVERSED", "NEGATIVE")):
                with self.subTest(workflow=workflow, factor=factor):
                    self.driver.jsc_current_a = -.002 * factor
                    self.driver.voc_v = .8 * factor
                    before = len(self.records())
                    self.run_flow(workflow)
                    records = self.records()[before:]
                    self.assertEqual(1, len(records))
                    record = records[0]
                    self.assertEqual("AUTOMATIC", record["polarity_source"])
                    self.assertEqual(workflow, record["workflow"])
                    self.assertEqual("Ch1", record["channel"])
                    self.assertEqual("CONFIRMED", record["decision_status"])
                    self.assertEqual(state, record["polarity_result"])
                    self.assertEqual(factor, record["polarity_factor"])
                    self.assertEqual(direction, record["forward_voltage_direction"])
                    self.assertEqual(direction, record["forward_current_direction"])
                    self.assertEqual(.8 * factor, record["Voc"]["representative"])
                    self.assertEqual(-1 * factor, record["Jsc"]["representative"])
                    self.assertTrue(record["timestamp"])
                    self.assertIn("settings", record["settings_snapshot"])
                    self.assertIsNone(record["wiring"])
                    self.assertTrue(self.control.safe_shutdown())

    def test_manual_wiring_retains_failed_auto_attempt_in_both_workflows(self):
        choices = (("nip_red_n", "N-I-P", "N", "P", -1),
                   ("nip_red_p", "N-I-P", "P", "N", 1),
                   ("pin_red_n", "P-I-N", "N", "P", -1),
                   ("pin_red_p", "P-I-N", "P", "N", 1))
        for workflow in ("MANUAL", "RECIPE"):
            for key, structure, red, black, factor in choices:
                with self.subTest(workflow=workflow, choice=key):
                    self.driver.voc_v = .0001
                    self.driver.jsc_current_a = -.002 * factor
                    self.control.wiring_selector = lambda *args: key
                    before = len(self.records())
                    self.run_flow(workflow)
                    records = self.records()[before:]
                    self.assertEqual(2, len(records))
                    automatic, manual = records
                    self.assertEqual("AUTOMATIC", automatic["polarity_source"])
                    self.assertEqual("UNDETERMINED", automatic["decision_status"])
                    self.assertIsNone(automatic["polarity_factor"])
                    self.assertIsNone(automatic["forward_voltage_direction"])
                    self.assertEqual("MANUAL_WIRING", manual["polarity_source"])
                    self.assertEqual("CONFIRMED", manual["decision_status"])
                    self.assertEqual(workflow, manual["workflow"])
                    self.assertEqual("Ch1", manual["channel"])
                    self.assertEqual(factor, manual["polarity_factor"])
                    direction = "POSITIVE" if factor == 1 else "NEGATIVE"
                    self.assertEqual(direction, manual["forward_voltage_direction"])
                    self.assertEqual(direction, manual["forward_current_direction"])
                    self.assertEqual(key, manual["manual_wiring"])
                    self.assertEqual({"structure": structure, "red_contact": red, "black_contact": black},
                                     {field: manual["wiring"][field] for field in ("structure", "red_contact", "black_contact")})
                    self.assertEqual(manual["wiring"], manual["manual_wiring_details"])
                    self.assertEqual(automatic["Voc"], manual["Voc"])
                    self.assertEqual(automatic["Jsc"], manual["Jsc"])
                    self.assertEqual(automatic["failure_reason"], manual["failure_reason"])
                    self.assertEqual("INVALID", manual["automatic_validity_result"])
                    self.assertTrue(manual["manual_confirmed_at"])
                    self.assertTrue(self.control.safe_shutdown())

    def test_cancel_does_not_log_a_confirmed_manual_decision(self):
        for workflow in ("MANUAL", "RECIPE"):
            self.driver.voc_v = .0001
            self.control.wiring_selector = lambda *args: None
            before = len(self.records())
            if workflow == "RECIPE":
                with self.assertRaises(MeasurementCancelled):
                    self.run_flow(workflow)
            else:
                self.run_flow(workflow)
            records = self.records()[before:]
            self.assertEqual(2, len(records))
            self.assertEqual("UNDETERMINED", records[0]["decision_status"])
            self.assertEqual("CANCELLED", records[1]["decision_status"])
            self.assertFalse(self.driver.output)
            self.control.safe_shutdown()

    def test_group_selection_logs_both_diagrams_without_claiming_a_structure(self):
        for workflow in ("MANUAL", "RECIPE"):
            for key, diagrams, red, black, direction in (
                ("red_n", [1, 3], "N", "P", "NEGATIVE"),
                ("red_p", [2, 4], "P", "N", "POSITIVE"),
            ):
                with self.subTest(workflow=workflow, group=key):
                    self.driver.voc_v = .0001
                    self.driver.jsc_current_a = .002 if red == "N" else -.002
                    self.control.wiring_selector = lambda *args: WiringSelection(key)
                    self.run_flow(workflow)
                    record = self.records()[-1]
                    self.assertEqual(key, record["manual_wiring"])
                    self.assertEqual("CHANNEL", record["manual_wiring_scope"])
                    self.assertEqual({"group": key, "structure": None, "structures": ["N-I-P", "P-I-N"],
                                      "diagrams": diagrams, "red_contact": red, "black_contact": black,
                                      "factor": -1 if red == "N" else 1},
                                     record["wiring"])
                    self.assertEqual(direction, record["forward_voltage_direction"])
                    self.assertEqual(direction, record["forward_current_direction"])
                    self.assertTrue(self.control.safe_shutdown())

    def test_measurement_scope_reuse_is_written_to_file_per_channel(self):
        self.control.acquire_recipe()
        self.driver.voc_v = .0001
        self.driver.jsc_current_a = .002
        session = PolarityWiringSession()
        self.control.wiring_selector = lambda *args: WiringSelection("red_n", "MEASUREMENT")
        for channel in ("CH1", "CH2"):
            self.control.recipe_polarity_measurement(
                self.h.sampling_settings(), 2, channel=channel, wiring_session=session,
                light_on=lambda: None, light_off=lambda: None, check_cancel=lambda: None,
                wait_ms=lambda _: None, status=lambda _: None)
        records = self.records()
        self.assertEqual(4, len(records))
        first, reused = records[1], records[3]
        self.assertEqual("CH2", reused["channel"])
        self.assertEqual("CH1", reused["manual_wiring_origin_channel"])
        self.assertEqual("MEASUREMENT", reused["manual_wiring_scope"])
        self.assertFalse(first["manual_wiring_reused"])
        self.assertTrue(reused["manual_wiring_reused"])
        self.assertEqual(first["manual_confirmed_at"], reused["manual_confirmed_at"])
        self.assertEqual("NEGATIVE", reused["forward_current_direction"])
        self.assertEqual("NEGATIVE", reused["forward_voltage_direction"])

    def test_log_export_contains_both_decision_sources(self):
        self.run_flow("MANUAL")
        self.control.safe_shutdown()
        self.driver.voc_v = .0001
        self.control.wiring_selector = lambda *args: "nip_red_p"
        self.run_flow("RECIPE")
        expected = self.records()
        destination = self.root_path / "export.zip"
        create_log_zip(self.root_path / "logs", destination)
        with zipfile.ZipFile(destination) as archive:
            content = archive.read("logs/luminescence_system.log").decode("utf-8")
        exported = [json.loads(line.split("POLARITY_DECISION ", 1)[1])
                    for line in content.splitlines() if "POLARITY_DECISION " in line]
        self.assertEqual(expected, exported)
        self.assertEqual({"AUTOMATIC", "MANUAL_WIRING"}, {r["polarity_source"] for r in exported})
