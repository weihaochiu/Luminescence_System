from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import tifffile
from PIL import Image
from PySide6.QtWidgets import QMessageBox

from core.i18n import tr

from gui.el_matrix_plan import ELMatrixPlan
from gui.measurement_control_bar import MeasurementControlBar
from gui.main_window_measurement import begin_el_matrix_measurement, _measurement_summary
from gui.measurement_execution_plan import build_measurement_execution_plan
from gui.measurement_output import save_matrix_capture
from gui.recipe_dialog import RecipeManagerDialog
from gui.recipe_store import Recipe, RecipeStore
from gui.smu_control import SMUSafetyLimits
from tests.qt_test_utils import ensure_qapplication


class RecipeWorkflowRefactorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = ensure_qapplication()

    def test_recipe_dialog_has_five_pages_with_pl_after_el(self) -> None:
        for removed_model_field in (
            "camera", "el_sweep", "dark_frames", "smu", "safety"
        ):
            self.assertFalse(hasattr(Recipe(), removed_model_field))
        self.assertFalse(hasattr(Recipe().channels[0], "sample_id"))
        with tempfile.TemporaryDirectory() as directory:
            dialog = RecipeManagerDialog(RecipeStore(Path(directory) / "recipes.json"))
            try:
                self.assertEqual(5, dialog.tabs.count())
                self.assertEqual(
                    [
                        "1 基本資料",
                        "2 極性確認 / Dark IV",
                        "3 EL Matrix",
                        "4 PL 拍攝",
                        "5 輸出",
                    ],
                    [dialog.tabs.tabText(i) for i in range(dialog.tabs.count())],
                )
                self.assertTrue(hasattr(dialog, "polarity_enabled_check"))
                self.assertTrue(hasattr(dialog, "dark_iv_enabled_check"))
                self.assertTrue(hasattr(dialog, "dark_frame_enabled_check"))
                for required_output in (
                    dialog.save_raw_check,
                    dialog.save_summary_csv_check,
                    dialog.save_json_check,
                    dialog.save_snapshot_check,
                ):
                    self.assertTrue(required_output.isChecked())
                    self.assertFalse(required_output.isEnabled())
                for removed in (
                    "image_format_combo", "output_root_edit", "device_match_combo",
                    "points_table", "dark_frames_per_profile_spin",
                ):
                    self.assertFalse(hasattr(dialog, removed), removed)
                dialog._new_recipe()
                dialog.polarity_enabled_check.setChecked(False)
                dialog.dark_iv_enabled_check.setChecked(False)
                dialog.dark_frame_enabled_check.setChecked(True)
                self.app.processEvents()
                self.assertEqual(
                    [
                        f"1. {tr('plan.initialize')}",
                        "2. Channels",
                        f"3. {tr('recipe.shared_dark_after')}",
                        f"4. {tr('plan.output', resolution='full')}",
                        f"5. {tr('plan.safe_shutdown')}",
                    ],
                    [
                        dialog.execution_tree.topLevelItem(i).text(0)
                        for i in range(dialog.execution_tree.topLevelItemCount())
                    ],
                )
                self.assertTrue(dialog.matrix_gain_edit.isEnabled())
                self.assertTrue(dialog.matrix_exposure_edit.isEnabled())
                self.assertTrue(dialog.matrix_repeat_spin.isEnabled())
            finally:
                dialog.close()

    def test_recipe_save_new_copy_and_import_failures_have_no_success_side_effects(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "recipes.json"
            store = RecipeStore(path)
            original = Recipe(name="Original")
            store.upsert(original)
            import_path = Path(directory) / "import.json"
            import_path.write_text(
                json.dumps(
                    {
                        "schema_version": store.schema_version,
                        "recipe": original.to_dict(),
                    }
                ),
                encoding="utf-8",
            )
            dialog = RecipeManagerDialog(store)
            emissions: list[bool] = []
            dialog.recipes_changed.connect(lambda: emissions.append(True))
            try:
                self.app.processEvents()
                self.assertIsNotNone(dialog.current_recipe)
                selected_id = dialog.current_recipe.recipe_id
                count_before = len(store.recipes)
                with (
                    patch.object(
                        store,
                        "upsert",
                        side_effect=OSError("recipe disk unavailable"),
                    ),
                    patch("gui.recipe_dialog_logic.report_error") as reported,
                    patch(
                        "gui.recipe_dialog_logic.QMessageBox.information"
                    ) as information,
                ):
                    dialog._save_current()
                    dialog._new_recipe()
                    dialog._copy_recipe()

                self.assertEqual(3, reported.call_count)
                information.assert_not_called()
                self.assertTrue(all(
                    call.args[1] == "REC-201"
                    and call.kwargs["exception"].args[0] == "recipe disk unavailable"
                    for call in reported.call_args_list
                ))
                self.assertEqual(count_before, len(store.recipes))
                self.assertEqual(selected_id, dialog.current_recipe.recipe_id)
                self.assertEqual([], emissions)

                with (
                    patch(
                        "gui.recipe_dialog_logic.QFileDialog.getOpenFileName",
                        return_value=(str(import_path), "JSON (*.json)"),
                    ),
                    patch.object(
                        store,
                        "import_payload",
                        side_effect=OSError("import replace failed"),
                    ),
                    patch("gui.recipe_dialog_logic.report_error") as reported,
                ):
                    dialog._import_recipe()
                reported.assert_called_once()
                self.assertEqual("REC-201", reported.call_args.args[1])
                self.assertEqual("import replace failed", str(reported.call_args.kwargs["exception"]))
                self.assertEqual(count_before, len(store.recipes))
                self.assertEqual(selected_id, dialog.current_recipe.recipe_id)
                self.assertEqual([], emissions)
            finally:
                dialog.close()

    def test_recipe_delete_failure_preserves_selection_and_emits_no_success(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = RecipeStore(Path(directory) / "recipes.json")
            original = Recipe(name="Original")
            store.upsert(original)
            dialog = RecipeManagerDialog(store)
            emissions: list[bool] = []
            dialog.recipes_changed.connect(lambda: emissions.append(True))
            try:
                self.app.processEvents()
                self.assertIsNotNone(dialog.current_recipe)
                selected_id = dialog.current_recipe.recipe_id
                with (
                    patch(
                        "gui.recipe_dialog_logic.QMessageBox.question",
                        return_value=QMessageBox.StandardButton.Yes,
                    ),
                    patch.object(
                        store,
                        "delete",
                        side_effect=OSError("delete replace failed"),
                    ),
                    patch("gui.recipe_dialog_logic.report_error") as reported,
                ):
                    dialog._delete_recipe()
                reported.assert_called_once()
                self.assertEqual("REC-201", reported.call_args.args[1])
                self.assertEqual("delete replace failed", str(reported.call_args.kwargs["exception"]))
                self.assertEqual([selected_id], [item.recipe_id for item in store.recipes])
                self.assertEqual(selected_id, dialog.current_recipe.recipe_id)
                self.assertEqual([], emissions)
            finally:
                dialog.close()

    def test_resolution_modes_are_only_sdk_enumerated_modes_with_stable_ids(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            dialog = RecipeManagerDialog(
                RecipeStore(Path(directory) / "recipes.json"),
                camera_resolutions=[(3840, 2160), (1920, 1080)],
            )
            try:
                self.assertEqual(2, dialog.resolution_combo.count())
                self.assertEqual(
                    ["sdk:0", "sdk:1"],
                    [dialog.resolution_combo.itemData(i) for i in range(2)],
                )
                self.assertEqual(
                    ["3840 × 2160", "1920 × 1080"],
                    [dialog.resolution_combo.itemText(i) for i in range(2)],
                )
            finally:
                dialog.close()

    def test_execution_plan_a_b_c_and_disabled_steps_are_absent(self) -> None:
        recipe = Recipe()

        plan_a = build_measurement_execution_plan(recipe)
        self.assertEqual(
            ("initialize", "polarity", "channels", "auto_dark_frame", "output", "safe_shutdown"),
            plan_a.keys,
        )

        recipe.polarity.enabled = False
        recipe.dark_iv.enabled = True
        recipe.el_matrix.dark_frame_enabled = False
        plan_b = build_measurement_execution_plan(recipe)
        self.assertEqual(
            ("initialize", "channels", "output", "safe_shutdown"), plan_b.keys
        )

        recipe.dark_iv.enabled = False
        recipe.el_matrix.dark_frame_enabled = True
        plan_c = build_measurement_execution_plan(recipe)
        self.assertEqual(
            ("initialize", "channels", "auto_dark_frame", "output", "safe_shutdown"), plan_c.keys
        )
        serialized = json.dumps(plan_c.to_dict(), ensure_ascii=False)
        self.assertNotIn("skipped", serialized.casefold())
        self.assertNotIn("極性確認", serialized)
        self.assertNotIn("Dark IV", serialized)

    def test_plan_tracks_noncontiguous_channels_matrix_axes_and_formats(self) -> None:
        recipe = Recipe()
        for channel in recipe.channels:
            channel.enabled = channel.channel in {"CH1", "CH3", "CH5"}
        # The current hardware model is CH1..CH4; explicitly use CH1/CH3.
        recipe.channels[0].enabled = True
        recipe.channels[1].enabled = False
        recipe.channels[2].enabled = True
        recipe.channels[3].enabled = False
        recipe.output.format_png = True
        recipe.output.export_pixel_csv = True
        recipe.output.pixel_csv_exposure_normalized = True
        recipe.el_matrix.gains_percent = [100, 200]
        recipe.el_matrix.exposures_ms = [1.0, 2.0, 5.0]
        recipe.el_matrix.repeat = 2
        plan = build_measurement_execution_plan(recipe)
        channels = next(step for step in plan.steps if step.key == "channels")
        self.assertEqual(["CH1", "CH3"], [child.title for child in channels.children])
        polarity = next(step for step in plan.steps if step.key == "polarity")
        self.assertEqual(["CH1", "CH3"], [child.title for child in polarity.children])
        self.assertEqual(
            [
                tr("plan.routing", channel="CH1"),
                tr("plan.white_light_on"),
                tr("plan.polarity_measurement"),
                tr("plan.determine_polarity"),
                tr("plan.white_light_off"),
            ],
            [child.title for child in polarity.children[0].children],
        )
        shared_dark = next(step for step in plan.steps if step.key == "auto_dark_frame")
        self.assertEqual(["Gain 100%", "Gain 200%"], [child.title for child in shared_dark.children])
        self.assertTrue(all(not child.title.startswith("CH") for child in shared_dark.children))
        payload = json.dumps(plan.to_dict(), ensure_ascii=False)
        self.assertIn("Gain 100%", payload)
        self.assertIn("Exposure 2 ms", payload)
        self.assertIn(tr("plan.repeat", index=2), payload)
        output = next(step for step in plan.steps if step.key == "output")
        self.assertEqual(
            [
                "TIFF", "PNG", tr("plan.jpg_with_footer"), tr("plan.capture_records_required"),
                tr("plan.summary_csv_required"),
                tr("plan.json_metadata_required"), tr("plan.recipe_snapshot_required"),
                tr("plan.pixel_csv_postprocess"),
            ],
            [child.title for child in output.children],
        )
        pixel_csv = output.children[-1]
        self.assertEqual(
            ["Raw DN", tr("plan.dark_corrected"), tr("plan.exposure_normalized")],
            [child.title for child in pixel_csv.children],
        )
        runtime = ELMatrixPlan(recipe)
        self.assertEqual((1.0, 2.0, 5.0), runtime.exposures_ms)
        self.assertEqual((100, 200), runtime.gains_percent)
        self.assertEqual(2, runtime.repeat)
        expected_per_channel = (
            len(recipe.el_matrix.current_density_ma_cm2)
            * len(recipe.el_matrix.gains_percent)
            * len(recipe.el_matrix.exposures_ms)
            * recipe.el_matrix.repeat
        )
        self.assertEqual(expected_per_channel, runtime.capture_counts()["el_per_channel"])

    def test_sample_id_inputs_follow_exact_active_channels_and_preserve_per_channel_values(self) -> None:
        bar = MeasurementControlBar()
        try:
            bar.set_active_channels(["CH1", "CH3", "CH5"])
            self.assertEqual(["CH1", "CH3", "CH5"], list(bar.sample_id_edits))
            bar.sample_id_edits["CH1"].setText("A")
            bar.sample_id_edits["CH3"].setText("B")
            bar.sample_id_edits["CH5"].setText("C")
            self.assertEqual({"CH1": "A", "CH3": "B", "CH5": "C"}, bar.sample_ids())
            bar.set_active_channels(["CH3", "CH5"])
            self.assertEqual({"CH3": "B", "CH5": "C"}, bar.sample_ids())
            bar.set_active_channels(["CH2"])
            self.assertEqual(["CH2"], list(bar.sample_id_edits))
            bar.set_active_channels(["CH2", "CH4"])
            self.assertEqual(["CH2", "CH4"], list(bar.sample_id_edits))
            bar.sample_id_edits["CH4"].clear()
            self.assertEqual(["CH2", "CH4"], bar.missing_sample_channels())
        finally:
            bar.close()

    def test_start_is_blocked_with_exact_missing_active_channel_message(self) -> None:
        bar = MeasurementControlBar()
        try:
            bar.set_active_channels(["CH1", "CH3"])
            bar.sample_id_edits["CH1"].setText("A")
            owner = SimpleNamespace(
                selected_recipe=Recipe(), measurement_control_bar=bar,
            )
            with patch("gui.main_window_measurement.report_error") as reported:
                begin_el_matrix_measurement(owner)
            reported.assert_called_once()
            self.assertEqual("MEAS-101", reported.call_args.args[1])
            self.assertEqual("CH3", reported.call_args.kwargs["context"]["channel"])
        finally:
            bar.close()

    def test_measurement_summary_keeps_channel_sample_mapping(self) -> None:
        recipe = Recipe()
        recipe.channels[1].enabled = True
        plan = ELMatrixPlan(
            recipe, sample_ids={"CH1": "A/1", "CH2": "B 2"}
        )
        owner = SimpleNamespace(
            smu_manager=SimpleNamespace(
                control=SimpleNamespace(
                    safety=SimpleNamespace(limits=SMUSafetyLimits())
                )
            ),
        )
        summary = _measurement_summary(owner, plan)
        self.assertIn("樣品：CH1=A/1 / CH2=B 2", summary)

        recipe.el_matrix.output_mode = "voltage"
        recipe.el_matrix.voltage_v = [0.8, 1.0]
        voltage_summary = _measurement_summary(
            owner,
            ELMatrixPlan(recipe, sample_ids={"CH1": "A/1", "CH2": "B 2"}),
        )
        self.assertIn("Voltage：0.8, 1.0 V", voltage_summary)
        self.assertNotIn("Current Density：", voltage_summary)
        self.assertIn("Electrical Setpoint OUTPUT ON", voltage_summary)

    def test_uint16_tiff_exact_match_and_derived_outputs_do_not_mutate_source(self) -> None:
        source = np.array([[0, 1, 255, 256, 1024, 2048, 4095]], dtype=np.uint16)
        before = source.copy()
        recipe = Recipe()
        recipe.output.format_tiff = True
        recipe.output.format_png = True
        recipe.output.format_jpg = True
        recipe.output.format_jpg_with_footer = True
        metadata = {
            "MeasurementType": "EL", "SampleID": "A/B", "Channel": "CH1",
            "CommandedCurrentDensity": 2.0, "Gain": 100, "Exposure": 10.0,
            "RepeatIndex": 1, "RepeatTotal": 1, "MeasuredCurrentMa": 1.198,
            "MeasuredVoltage": 1.24, "CameraTemperature": 39.8,
            "Timestamp": "2026-08-14 06:44:12", "ApplicableChannels": [],
            "SensorBitDepth": None, "ContainerBitDepth": 16,
        }
        with tempfile.TemporaryDirectory() as directory:
            saved = save_matrix_capture(
                source,
                Image.new("L", (source.shape[1], source.shape[0])),
                Path(directory) / "capture",
                metadata,
                recipe.output,
            )
            reloaded = tifffile.imread(saved.tiff_path)
            self.assertEqual(np.uint16, reloaded.dtype)
            np.testing.assert_array_equal(source, reloaded)
            np.testing.assert_array_equal(before, source)
            self.assertTrue(saved.png_path.is_file())
            self.assertTrue(saved.jpeg_path.is_file())
            self.assertTrue(saved.footer_jpeg_path.is_file())
            self.assertNotEqual(saved.jpeg_path, saved.footer_jpeg_path)
            with Image.open(saved.footer_jpeg_path) as footer:
                self.assertGreater(footer.height, source.shape[0])

    def test_output_format_combinations_have_deterministic_noncolliding_paths(self) -> None:
        source = np.array([[0, 255, 256, 4095]], dtype=np.uint16)
        metadata = {
            "MeasurementType": "EL", "SampleID": "A", "Channel": "CH1",
            "CommandedCurrentDensity": 2.0, "Gain": 100, "Exposure": 10.0,
            "RepeatIndex": 1, "RepeatTotal": 1, "MeasuredCurrentMa": 1.0,
            "MeasuredVoltage": 1.2, "CameraTemperature": 30.0,
            "Timestamp": "2026-08-14 06:44:12", "ApplicableChannels": [],
        }
        cases = (
            ("tiff", (True, False, False, False), {".tiff"}),
            ("jpg", (False, False, True, False), {".jpg"}),
            ("jpg_both", (False, False, True, True), {".jpg", "_footer.jpg"}),
            ("all", (True, True, True, True), {".tiff", ".png", ".jpg", "_footer.jpg"}),
        )
        with tempfile.TemporaryDirectory() as directory:
            for name, flags, expected_suffixes in cases:
                with self.subTest(name=name):
                    output = Recipe().output
                    (
                        output.format_tiff,
                        output.format_png,
                        output.format_jpg,
                        output.format_jpg_with_footer,
                    ) = flags
                    saved = save_matrix_capture(
                        source,
                        Image.new("L", (4, 1)),
                        Path(directory) / name / "capture",
                        dict(metadata),
                        output,
                    )
                    paths = [
                        path for path in (
                            saved.tiff_path, saved.png_path, saved.jpeg_path,
                            saved.footer_jpeg_path,
                        ) if path is not None
                    ]
                    suffixes = {
                        "_footer.jpg" if path.name.endswith("_footer.jpg") else path.suffix
                        for path in paths
                    }
                    self.assertEqual(expected_suffixes, suffixes)
                    self.assertEqual(len(paths), len(set(paths)))
                    self.assertTrue(all(path.is_file() for path in paths))

    def test_rgb_uint16_tiff_round_trip_preserves_channel_values(self) -> None:
        source = np.array(
            [[[0, 1, 2], [255, 256, 4095], [1024, 2048, 3072]]],
            dtype=np.uint16,
        )
        output = Recipe().output
        output.format_jpg_with_footer = False
        metadata = {
            "MeasurementType": "EL", "SampleID": "A", "Channel": "CH1",
            "CommandedCurrentDensity": 2.0, "Gain": 100, "Exposure": 10.0,
            "RepeatIndex": 1, "RepeatTotal": 1, "MeasuredCurrentMa": 1.0,
            "MeasuredVoltage": 1.2, "CameraTemperature": 30.0,
            "Timestamp": "2026-08-14 06:44:12", "ApplicableChannels": [],
        }
        with tempfile.TemporaryDirectory() as directory:
            saved = save_matrix_capture(
                source, Image.new("RGB", (3, 1)), Path(directory) / "rgb",
                metadata, output,
            )
            loaded_rgb = tifffile.imread(saved.tiff_path)
            self.assertEqual(np.uint16, loaded_rgb.dtype)
            np.testing.assert_array_equal(source, loaded_rgb)

if __name__ == "__main__":
    unittest.main()
