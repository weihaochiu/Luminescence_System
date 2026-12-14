"""Regression coverage for malformed settings, shutdown races and wiring audit."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QComboBox

from core.i18n import Language, configure_i18n, i18n, set_language
from gui.general_settings_dialog import GeneralSettingsDialog
from gui.instrument_state_manager import InstrumentStateManager, SMUInstrumentState
from gui.main_window_close import _wait_for_measurement_stop, closeEvent
from gui.measurement_worker import MeasurementCancelled
from gui.polarity_measurement import PolarityWiringSession, WiringSelection
from gui.polarity_settings import PolarityMeasurementSettings, PolaritySettingsStore
from gui.polarity_settings_dialog import PolaritySettingsDialog
from gui.polarity_wiring import PolarityWiringDialog, WiringRequest
from gui.recipe_dialog_logic import RecipeDialogLogicMixin
from gui.recipe_store import Recipe, RecipeStore
from gui.relay_controller import RelayError, RelayService
from gui.relay_settings import RelaySettings, RelaySettingsStore
from gui.smu_control import SMUComplianceError, SMUControlManager, SMUOperationState, SMUOutputState, SMUOwnership, SMUSafetyService
from gui.smu_safety_dialog import SMUSafetyDialog, load_global_safety
from tests import test_close_safety as close_support
from tests import test_polarity_wiring as wiring_support
from tests import test_smu_manual_sequence as sequence_support
from tests.qt_test_utils import ensure_qapplication


class SettingsBoundaryTests(unittest.TestCase):
    def test_recipe_validation_reports_invalid_types_without_arithmetic_errors(self):
        mutations = (
            lambda r: setattr(r.geometry, "active_area_cm2", "0.1"),
            lambda r: setattr(r.channels[0], "enabled", "false"),
            lambda r: setattr(r.el_matrix, "estimated_capture_overhead_s", float("inf")),
            lambda r: setattr(r.dark_iv, "dwell_s", float("nan")),
            lambda r: setattr(r.el_matrix, "gains_percent", [0]),
            lambda r: setattr(r.el_matrix, "exposures_ms", [1, 1]),
            lambda r: setattr(r.dark_iv, "step_v", 1e-20),
            lambda r: setattr(r.pl.oc, "enabled", "false"),
        )
        for mutation in mutations:
            with self.subTest(mutation=mutation):
                recipe = Recipe()
                mutation(recipe)
                self.assertTrue(recipe.validate())

    def test_invalid_import_preserves_existing_memory_and_disk(self):
        with TemporaryDirectory() as directory:
            store = RecipeStore(Path(directory) / "recipes.json")
            original = Recipe(name="retained")
            store.upsert(original)
            before = store.path.read_bytes()
            for field, value in (("active_area_cm2", "0.1"), ("active_area_cm2", float("nan")),
                                 ("active_area_cm2", 10 ** 400),
                                 ("forward_polarity", "unexpected")):
                raw = Recipe().to_dict()
                raw["geometry"][field] = value
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    store.import_payload({"schema_version": 16, "recipe": raw})
                self.assertEqual(before, store.path.read_bytes())
                self.assertEqual([original.recipe_id], [item.recipe_id for item in store.recipes])

    def test_repository_structure_rejects_missing_recipes_schema_zero_and_duplicate_ids(self):
        recipe = Recipe().to_dict()
        payloads = ({"schema_version": 16}, {"schema_version": 0, "recipes": []},
                    {"schema_version": 16, "recipes": [recipe, recipe]})
        with TemporaryDirectory() as directory:
            path = Path(directory) / "recipes.json"
            for payload in payloads:
                path.write_text(json.dumps(payload), encoding="utf-8")
                with self.subTest(payload=payload), self.assertRaises(RuntimeError):
                    RecipeStore(path)

    def test_recovery_retains_corrupt_file_until_explicit_successful_save(self):
        with TemporaryDirectory() as directory:
            for model in (RecipeStore, PolaritySettingsStore, RelaySettingsStore):
                path = Path(directory) / f"{model.__name__}.json"
                path.write_bytes(b"broken JSON")
                with self.subTest(store=model):
                    store = model(path, recover=True)
                    self.assertTrue(store.load_error)
                    self.assertEqual(b"broken JSON", path.read_bytes())
                    store.save()
                    self.assertEqual("", store.load_error)
                    json.loads(path.read_text(encoding="utf-8"))

    def test_polarity_invalid_finite_integer_and_range_values_are_rejected(self):
        for field, value in (("jsc_minimum_valid_ma_cm2", float("nan")),
                             ("voc_compliance_v", float("inf")),
                             ("jsc_sample_count", 2.5), ("anti_flicker_enabled", "false"),
                             ("white_light_stabilization_ms", 600001)):
            settings = PolarityMeasurementSettings()
            setattr(settings, field, value)
            with self.subTest(field=field):
                self.assertTrue(settings.validate())

    def test_qsettings_cannot_disable_safety_with_nonfinite_or_invalid_values(self):
        with TemporaryDirectory() as directory:
            settings = QSettings(str(Path(directory) / "settings.ini"), QSettings.Format.IniFormat)
            for key, value in (("maximum_power_w", float("inf")), ("minimum_voltage_v", "bad"),
                               ("maximum_current_compliance_a", float("nan")),
                               ("max_recipe_time_s", "inf"), ("max_output_time_s", -1)):
                settings.setValue(f"safety/{key}", value)
            limits, recipe_timeout, output_timeout = load_global_safety(settings)
            self.assertEqual(0.150, limits.maximum_power_w)
            self.assertEqual(-5, limits.minimum_voltage_v)
            self.assertEqual(0.050, limits.maximum_current_compliance_a)
            self.assertEqual((1800, 600), (recipe_timeout, output_timeout))

    def test_import_review_mentions_missing_geometry_and_fixed_stop_policy(self):
        with TemporaryDirectory() as directory:
            store = RecipeStore(Path(directory) / "recipes.json")
            raw = Recipe().to_dict()
            del raw["geometry"]
            raw["dark_iv"].update(return_to_zero=False, output_off_after=False, compliance_action="confirm")
            recipe = store.import_payload({"schema_version": 15, "recipe": raw})
            self.assertTrue(any("geometry" in text for text in recipe.import_review_items))
            self.assertGreaterEqual(len(recipe.import_review_items), 2)
            self.assertEqual("abort", recipe.dark_iv.compliance_action)
            self.assertTrue(recipe.dark_iv.return_to_zero and recipe.dark_iv.output_off_after)


class SettingsDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ensure_qapplication()

    def test_polarity_dialog_save_failure_restores_memory_and_cleans_temporary_file(self):
        with TemporaryDirectory() as directory:
            store = PolaritySettingsStore(Path(directory) / "polarity.json")
            store.save()
            before = store.path.read_bytes()
            previous = store.settings
            dialog = PolaritySettingsDialog(store)
            self.addCleanup(dialog.close)
            dialog.voc_compliance.setValue(7)
            with patch("gui.polarity_settings.Path.replace", side_effect=OSError("disk unavailable")), \
                 patch("gui.polarity_settings_dialog.report_error") as reported:
                dialog._save()
            self.assertIs(previous, store.settings)
            self.assertEqual(before, store.path.read_bytes())
            self.assertFalse(store.path.with_suffix(".json.tmp").exists())
            reported.assert_called_once()
            dialog._save()
            self.assertEqual(7, PolaritySettingsStore(store.path).settings.voc_compliance_v)

    def test_general_language_cancel_has_no_effect_and_apply_updates_language(self):
        configure_i18n(None)
        previous = i18n.language
        self.addCleanup(lambda: set_language(previous, persist=False))
        dialog = GeneralSettingsDialog()
        self.addCleanup(dialog.close)
        target = Language.EN_US if previous is Language.ZH_TW else Language.ZH_TW
        dialog.language_combo.setCurrentIndex(dialog.language_combo.findData(target.value))
        dialog.reject()
        self.assertEqual(previous, i18n.language)
        dialog._apply()
        self.assertEqual(target, i18n.language)

    def test_safety_dialog_saves_limits_used_by_service_and_next_session(self):
        with TemporaryDirectory() as directory:
            settings = QSettings(str(Path(directory) / "settings.ini"), QSettings.Format.IniFormat)
            safety = SMUSafetyService()
            dialog = SMUSafetyDialog(safety, settings)
            self.addCleanup(dialog.close)
            dialog.max_voltage.setValue(2)
            dialog.max_current.setValue(10)
            dialog.max_recipe_time.setValue(90)
            dialog._save()
            loaded, timeout, _ = load_global_safety(settings)
            self.assertEqual(safety.limits, loaded)
            self.assertEqual((-2, 2, .010), (loaded.minimum_voltage_v, loaded.maximum_voltage_v, loaded.maximum_current_a))
            self.assertEqual(90, timeout)

    def test_unknown_enum_remains_visible_and_is_not_silently_changed(self):
        combo = QComboBox()
        combo.addItem("positive", "positive")
        RecipeDialogLogicMixin._set_combo_data(None, combo, "unexpected")
        self.assertEqual("unexpected", combo.currentData())

    def test_copy_and_export_report_form_parse_errors(self):
        for operation in ("_copy_recipe", "_export_recipe"):
            owner = SimpleNamespace(current_recipe=Recipe(), _read_form_to_recipe=Mock(side_effect=ValueError("invalid number")),
                                    _show_recipe_operation_failure=Mock())
            getattr(RecipeDialogLogicMixin, operation)(owner)
            owner._show_recipe_operation_failure.assert_called_once()

    def test_manual_dialog_disables_measurement_scope(self):
        result = replace(wiring_support.low_result(), wiring_measurement_scope_allowed=False)
        dialog = PolarityWiringDialog(WiringRequest(result, "Ch1"))
        self.addCleanup(dialog.close)
        self.assertFalse(dialog.scopes.button(1).isEnabled())


class ShutdownReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ensure_qapplication()

    def test_close_waits_for_worker_before_teardown(self):
        window, events = close_support.close_fixture([True])
        thread = SimpleNamespace(isRunning=lambda: "WORKER_STOPPED" not in events,
                                 wait=lambda _: events.append("WORKER_STOPPED"))
        window._measurement_thread = thread
        event = close_support.FakeCloseEvent()
        closeEvent(window, event)
        self.assertTrue(event.accepted)
        self.assertLess(events.index("WORKER_STOPPED"), events.index("SMU_CONFIRM_OFF"))

    def test_close_refuses_active_preflight_and_unstopped_worker(self):
        for state in ("_preflight_in_progress", "_measurement_starting"):
            self.assertFalse(_wait_for_measurement_stop(SimpleNamespace(**{state: True}), 0))
        thread = SimpleNamespace(isRunning=lambda: True)
        self.assertFalse(_wait_for_measurement_stop(SimpleNamespace(_measurement_thread=thread), 0))
        window, events = close_support.close_fixture([True])
        window._measurement_starting = True
        with patch("gui.main_window_close.QMessageBox.warning"):
            event = close_support.FakeCloseEvent()
            closeEvent(window, event)
        self.assertFalse(event.accepted)
        self.assertNotIn("CAMERA_CLOSE", events)
        self.assertNotIn("RELAY_SHUTDOWN", events)

    def test_normal_close_refuses_unverified_connected_relay(self):
        window, events = close_support.close_fixture([True])
        window.relay_controller = SimpleNamespace(connected=True, last_raw_status=[1])
        window.relay_service.shutdown = Mock(return_value=False)
        with patch("gui.main_window_close.QMessageBox.warning"):
            event = close_support.FakeCloseEvent()
            closeEvent(window, event)
        self.assertFalse(event.accepted)
        self.assertNotIn("CAMERA_CLOSE", events)

    def test_failed_relay_shutdown_keeps_connection_for_retry(self):
        controller = SimpleNamespace(disconnect=Mock())
        service = RelayService(controller, SimpleNamespace(settings=RelaySettings.defaults()))
        service.safe_smu_output_channels_off = Mock(return_value=True)
        service.safe_white_light_off = Mock(side_effect=[False, True])
        self.assertFalse(service.shutdown())
        controller.disconnect.assert_not_called()
        self.assertTrue(service.shutdown())
        controller.disconnect.assert_called_once()

    def test_rescan_honors_configuration_guard_and_operation_lock(self):
        controller = SimpleNamespace(refresh_connection=Mock(return_value="connected"))
        service = RelayService(controller, SimpleNamespace(settings=RelaySettings.defaults()))
        service.set_configuration_guard(Mock(side_effect=RelayError("active Manual")))
        with self.assertRaises(RelayError):
            service.refresh_connection()
        controller.refresh_connection.assert_not_called()
        service.set_configuration_guard(lambda: None)
        finished = Event()
        with service._operation_lock:
            worker = Thread(target=lambda: (service.refresh_connection(), finished.set()))
            worker.start()
            self.assertFalse(finished.wait(.02))
        worker.join(1)
        self.assertTrue(finished.is_set())

    def test_stale_control_signal_reloads_current_authoritative_state(self):
        control = SMUControlManager()
        self.addCleanup(control.shutdown)
        manager = InstrumentStateManager(control)
        manager.set_connected("test", True)
        with control._lock:
            control._ownership = SMUOwnership.RECIPE
            control._operation_state = SMUOperationState.RECIPE_LOCKED
            control._output_state = SMUOutputState.OFF
            control._output_confirmed_off = True
        control.ownership_changed.emit(SMUOwnership.MANUAL.value)
        control.output_changed.emit(True)
        self.app.processEvents()
        self.assertEqual(SMUInstrumentState.AUTO_RUNNING, manager.current.state)
        self.assertFalse(manager.current.output_enabled)


class PolarityAuditReviewTests(unittest.TestCase):
    def prepared(self, key="red_p", factor=1):
        result = replace(wiring_support.low_result(), factor=factor, manual_wiring=key,
                         manual_wiring_scope="MEASUREMENT", manual_wiring_origin_channel="CH1",
                         manual_confirmed_at="2026-12-14T21:00:00+08:00")
        return {**result.to_dict(), "polarity_check_status": "COMPLETED"}

    def test_prepared_wiring_requires_complete_consistent_valid_snapshots(self):
        good = self.prepared()
        for field in ("manual_wiring", "manual_wiring_origin_channel", "manual_confirmed_at"):
            bad = dict(good)
            del bad[field]
            with self.subTest(field=field), self.assertRaises(ValueError):
                PolarityWiringSession.from_prepared_results([bad])
        with self.assertRaises(ValueError):
            PolarityWiringSession.from_prepared_results([good, self.prepared("red_n", -1)])
        for invalid in ("unknown", [], {}):
            bad = {**good, "manual_wiring": invalid}
            with self.assertRaises(ValueError):
                PolarityWiringSession.from_prepared_results([bad])
        self.assertEqual("red_p", PolarityWiringSession.from_prepared_results([good, good]).selection.wiring)

    def test_snapshot_contains_the_displayed_diagrams_and_contacts(self):
        details = self.prepared("red_n", -1)["manual_wiring_details"]
        self.assertEqual([1, 3], details["diagrams"])
        self.assertEqual(["N-I-P", "P-I-N"], details["structures"])
        self.assertEqual(("N", "P"), (details["red_contact"], details["black_contact"]))

    def test_compliance_shuts_output_off_before_readback_exception_is_returned(self):
        control = SMUControlManager()
        driver = sequence_support.SequenceSMU([])
        self.addCleanup(control.shutdown)
        control.bind_driver(driver, output_confirmed_off=True)
        control.acquire_recipe()
        control.set_recipe_polarity_factor(1)
        control.recipe_output("CC", .001, 2)
        driver.query_compliance_tripped = lambda _: True
        with self.assertRaises(SMUComplianceError) as raised:
            control.recipe_readback()
        self.assertFalse(driver.output)
        self.assertTrue(raised.exception.readback.compliance_tripped)
        self.assertEqual(driver.voc_v, raised.exception.readback.voltage_v)

    def test_emergency_wait_requires_completion_and_verified_off(self):
        control = SMUControlManager()
        self.addCleanup(control.shutdown)
        control._emergency_shutdown_done.clear()
        self.assertFalse(control.wait_for_emergency_shutdown(0))
        control._emergency_shutdown_done.set()
        self.assertFalse(control.wait_for_emergency_shutdown(0))

    def test_cancel_after_selection_logs_cancelled_without_confirmed_decision(self):
        harness = wiring_support.WiringControlTests()
        harness.setUp()
        self.addCleanup(harness.tearDown)
        cancelled = Event()
        def selector(*_):
            cancelled.set()
            return WiringSelection("red_p", "MEASUREMENT")
        def check():
            if cancelled.is_set():
                raise MeasurementCancelled()
        harness.control.wiring_selector = selector
        harness.control.acquire_recipe()
        with patch.object(harness.control, "_log_polarity_decision") as logged:
            with self.assertRaises(MeasurementCancelled):
                harness.recipe("CH1", PolarityWiringSession(), check)
        self.assertEqual("CANCELLED", logged.call_args.kwargs["decision_status"])
        self.assertTrue(all(call.args[0].factor is None for call in logged.call_args_list))
