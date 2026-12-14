from __future__ import annotations

from dataclasses import asdict
import tempfile
from pathlib import Path
import unittest

from gui.recipe_store import Recipe, RecipeStore
from gui.recipe_pl import PLRecipe
from tests.qt_test_utils import ensure_qapplication


class RecipePLModelTests(unittest.TestCase):
    def test_old_recipe_enables_el_and_disables_pl(self):
        recipe = Recipe.from_dict({"name": "Old recipe", "el_matrix": {"exposures_ms": [100]}})
        self.assertTrue(recipe.el_matrix.enabled)
        self.assertFalse(recipe.pl.enabled)

    def test_three_exposure_settings_are_independent_and_round_trip(self):
        recipe = Recipe()
        recipe.pl.enabled = True
        recipe.el_matrix.auto_target_percent = 30
        recipe.pl.oc.auto_target_percent = 50
        recipe.pl.sc.auto_target_percent = 70
        recipe.pl.oc.auto_exposure_stops.append(1)
        self.assertEqual([0], recipe.pl.sc.auto_exposure_stops)
        with tempfile.TemporaryDirectory() as directory:
            store = RecipeStore(Path(directory) / "recipes.json")
            store.upsert(recipe)
            loaded = RecipeStore(store.path).get(recipe.recipe_id)
        self.assertEqual(asdict(recipe.pl), asdict(loaded.pl))
        self.assertEqual(30, loaded.el_matrix.auto_target_percent)

    def test_pl_requires_a_mode_and_one_nonzero_light_channel(self):
        for field, value in (("light_channel", 0), ("light_channel", 5),
                             ("light_intensity", -1), ("light_intensity", 256)):
            with self.subTest(field=field, value=value):
                settings = PLRecipe(enabled=True)
                setattr(settings, field, value)
                self.assertTrue(settings.validate())
        settings = PLRecipe(enabled=True)
        settings.oc.enabled = settings.sc.enabled = False
        self.assertTrue(settings.validate())

    def test_inactive_capture_parameters_do_not_block_pl_or_dark_iv(self):
        recipe = Recipe()
        recipe.el_matrix.enabled = False
        recipe.el_matrix.exposures_ms = []
        recipe.el_matrix.current_density_ma_cm2 = []
        recipe.el_matrix.auto_timeout_s = -1
        recipe.pl.enabled = True
        recipe.pl.sc.enabled = False
        recipe.pl.sc.auto_exposure_stops = []
        self.assertEqual([], recipe.validate())
        recipe.pl.enabled = False
        self.assertEqual([], recipe.validate())

    def test_pl_validates_protection_wait_and_each_active_ae(self):
        for field, value in (("light_stabilization_s", -1), ("circuit_stabilization_s", float("nan")),
                             ("voltage_protection_v", 6), ("current_compliance_ma", 51)):
            with self.subTest(field=field):
                settings = PLRecipe(enabled=True)
                setattr(settings, field, value)
                self.assertTrue(settings.validate())
        settings = PLRecipe(enabled=True)
        settings.sc.auto_timeout_s = 1
        self.assertTrue(any("PL_SC" in item for item in settings.validate()))

    def test_current_schema_rejects_unknown_nested_pl_fields(self):
        recipe = Recipe().to_dict()
        recipe["pl"]["oc"]["unknown_exposure_override"] = 1
        with tempfile.TemporaryDirectory() as directory:
            store = RecipeStore(Path(directory) / "recipes.json")
            with self.assertRaisesRegex(ValueError, "unknown_exposure_override"):
                store.import_payload({"schema_version": 15, "recipe": recipe})

    def test_pl_only_still_checks_el_roi_excitation_compliance(self):
        recipe = Recipe()
        recipe.el_matrix.enabled = False
        recipe.pl.enabled = True
        recipe.el_matrix.voltage_compliance_v = 0
        self.assertTrue(recipe.validate())


class RecipePLDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ensure_qapplication()

    def test_five_tabs_and_independent_enable_gates_preserve_values(self):
        from gui.recipe_dialog import RecipeManagerDialog
        with tempfile.TemporaryDirectory() as directory:
            store = RecipeStore(Path(directory) / "recipes.json")
            recipe = Recipe()
            store.upsert(recipe)
            dialog = RecipeManagerDialog(store)
            try:
                self.assertEqual(5, dialog.tabs.count())
                self.assertFalse(dialog.pl_settings_widget.isEnabled())
                dialog.el_enabled_check.setChecked(False)
                self.assertFalse(dialog.matrix_current_density_edit.isEnabled())
                self.assertTrue(dialog.dark_frame_enabled_check.isEnabled())
                dialog.pl_enabled_check.setChecked(True)
                self.assertTrue(dialog.pl_light_intensity_spin.isEnabled())
                oc, sc = dialog.pl_mode_controls["oc"], dialog.pl_mode_controls["sc"]
                oc["auto_target_percent"].setCurrentIndex(5)
                sc["auto_target_percent"].setCurrentIndex(1)
                updated = dialog._read_form_to_recipe()
                self.assertEqual((70, 30), (updated.pl.oc.auto_target_percent, updated.pl.sc.auto_target_percent))
                sc["group"].setChecked(False)
                self.assertFalse(sc["auto_timeout_s"].isEnabled())
                dialog.pl_enabled_check.setChecked(False)
                self.assertFalse(oc["auto_timeout_s"].isEnabled())
                dialog.pl_enabled_check.setChecked(True)
                self.assertEqual(70, dialog._read_form_to_recipe().pl.oc.auto_target_percent)
            finally:
                dialog.close()

    def test_edits_remain_saved_when_el_pl_or_mode_is_disabled_after_editing(self):
        from gui.recipe_dialog import RecipeManagerDialog
        with tempfile.TemporaryDirectory() as directory:
            store = RecipeStore(Path(directory) / "recipes.json")
            store.upsert(Recipe())
            dialog = RecipeManagerDialog(store)
            try:
                dialog.auto_timeout_spin.setValue(150)
                dialog.auto_stops_edit.setText("-1, 0, 1")
                dialog.el_enabled_check.setChecked(False)
                dialog.pl_enabled_check.setChecked(True)
                dialog.pl_mode_controls["sc"]["auto_timeout_s"].setValue(180)
                dialog.pl_mode_controls["sc"]["auto_exposure_stops"].setText("-2, 0")
                dialog.pl_mode_controls["sc"]["group"].setChecked(False)
                dialog.pl_enabled_check.setChecked(False)
                recipe = dialog._read_form_to_recipe()
                store.upsert(recipe)
                loaded = RecipeStore(store.path).get(recipe.recipe_id)
                self.assertFalse(loaded.el_matrix.enabled)
                self.assertFalse(loaded.pl.enabled)
                self.assertFalse(loaded.pl.sc.enabled)
                self.assertEqual(150, loaded.el_matrix.auto_timeout_s)
                self.assertEqual([-1, 0, 1], loaded.el_matrix.auto_exposure_stops)
                self.assertEqual(180, loaded.pl.sc.auto_timeout_s)
                self.assertEqual([-2, 0], loaded.pl.sc.auto_exposure_stops)
                dialog.auto_stops_edit.setText("invalid inactive text")
                self.assertEqual([0], dialog._read_form_to_recipe().el_matrix.auto_exposure_stops)
            finally:
                dialog.close()


if __name__ == "__main__":
    unittest.main()
