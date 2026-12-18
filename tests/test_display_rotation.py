from __future__ import annotations

import math
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
from PySide6.QtCore import QPoint, QPointF, QSettings, Qt
from PySide6.QtGui import QImage, QTransform
from PySide6.QtTest import QTest

from core.i18n import Language, configure_i18n, set_language
from gui.camera_controller import SDKAutoExposureMode
from gui.display_roi_ae import DisplayROIExposure
from gui.preview_roi import display_roi_selection
from gui.preview_rotation import PreviewRotationControl
from gui.main_window import MainWindow
from gui.main_window_measurement import _clear_measurement_worker, _set_measurement_controls_locked
from gui.scientific_dn import mean_effective_dn_selection
from gui.sdk import nncam
from gui.widgets import ImageView
from tests.qt_test_utils import ensure_qapplication
from tests.test_camera_exposure import FakeModeCamera, configured_controller
from tests.test_live_view_dn_roi import _LiveViewROIHarness
from tests.test_camera_scientific import _FakeMonoCamera, _mono_device, _open


def pixels(selection):
    return {(x, y) for y, left, right in selection.row_spans for x in range(left, right)}


class DisplayROIGeometryTests(unittest.TestCase):
    def test_mirror_inverse_mapping_matches_qt_all_combinations(self):
        for horizontal, vertical in ((False, False), (True, False), (False, True), (True, True)):
            for angle in (-90, -33.2, 0, 12.3, 90):
                transform = (QTransform().translate(20, 15).rotate(angle)
                             .scale(-1 if horizontal else 1, -1 if vertical else 1).translate(-20, -15))
                rect = (7.2, 5.3, 19.4, 14.6)
                expected = set()
                for y in range(30):
                    for x in range(40):
                        point = transform.map(QPointF(x + .5, y + .5))
                        if rect[0] <= point.x() < rect[0] + rect[2] and rect[1] <= point.y() < rect[1] + rect[3]:
                            expected.add((x, y))
                selection = display_roi_selection(rect, 40, 30, angle,
                    mirror_horizontal=horizontal, mirror_vertical=vertical)
                with self.subTest(horizontal=horizontal, vertical=vertical, angle=angle):
                    self.assertEqual(expected, pixels(selection))
                    self.assertEqual(len(expected), selection.pixel_count)

    def test_mirrored_dn_uses_original_selected_pixels(self):
        raw = np.arange(1200, dtype=np.uint16).reshape(30, 40)
        for horizontal, vertical in ((True, False), (False, True), (True, True)):
            selection = display_roi_selection((5, 6, 14, 10), 40, 30, 23,
                mirror_horizontal=horizontal, mirror_vertical=vertical)
            expected = np.mean([raw[y, x] for x, y in pixels(selection)])
            for alignment in ("right", "left"):
                source = raw if alignment == "right" else raw << 4
                original = source.copy()
                self.assertEqual(expected, mean_effective_dn_selection(source, 12, 16, alignment, selection))
                self.assertTrue(np.array_equal(source, original))

    def test_inverse_mapping_matches_qt_forward_rotation_at_all_angles(self):
        width, height = 40, 30
        for angle in (-90, -45, -12.3, 0, 8.2, 45, 90):
            transform = QTransform().translate(width / 2, height / 2).rotate(angle).translate(-width / 2, -height / 2)
            for rect in ((8.2, 6.3, 18.4, 12.6), (-8.2, 2.3, 28.4, 25.6), (-30, -30, 100, 100)):
                with self.subTest(angle=angle, rect=rect):
                    left, top, rw, rh = rect
                    expected = set()
                    for y in range(height):
                        for x in range(width):
                            point = transform.map(QPointF(x + .5, y + .5))
                            if left <= point.x() < left + rw and top <= point.y() < top + rh:
                                expected.add((x, y))
                    selection = display_roi_selection(rect, width, height, angle)
                    self.assertEqual(expected, pixels(selection))
                    self.assertEqual(len(expected), selection.pixel_count)
                    self.assertLessEqual(len(selection.row_spans), height)

    def test_dn_uses_mask_instead_of_bounding_box_and_preserves_raw(self):
        selection = display_roi_selection((10, 8, 18, 12), 40, 30, 33)
        for alignment in ("right", "left"):
            with self.subTest(alignment=alignment):
                raw = np.full((30, 40), 4000, dtype=np.uint16)
                for x, y in pixels(selection):
                    raw[y, x] = 1000
                if alignment == "left":
                    raw = np.left_shift(raw, 4)
                original = raw.copy()
                self.assertEqual(1000, mean_effective_dn_selection(raw, 12, 16, alignment, selection))
                self.assertTrue(np.array_equal(original, raw))
                x, y, width, height = selection.source_bounds
                self.assertGreater(float(raw[y:y + height, x:x + width].mean()), 1000)

    def test_gray_margins_never_count_as_zero_dn(self):
        selection = display_roi_selection((-12, -12, 40, 40), 16, 12, 45)
        raw = np.full((12, 16), 1234, dtype=np.uint16)
        self.assertEqual(1234, mean_effective_dn_selection(raw, 12, 16, "right", selection))
        with self.assertRaisesRegex(ValueError, "no original"):
            display_roi_selection((-100, -100, 1, 1), 16, 12, 45)

    def test_invalid_geometry_alignment_and_resolution_are_rejected(self):
        for rect, angle in (((0, 0, 0, 2), 0), ((0, 0, 2, 2), 91), ((math.nan, 0, 2, 2), 0)):
            with self.subTest(rect=rect, angle=angle), self.assertRaises(ValueError):
                display_roi_selection(rect, 4, 3, angle)
        selection = display_roi_selection((0, 0, 3, 2), 4, 3, 20)
        with self.assertRaises(ValueError):
            mean_effective_dn_selection(np.zeros((3, 5), np.uint16), 12, 16, "right", selection)
        with self.assertRaises(ValueError):
            mean_effective_dn_selection(np.zeros((3, 4), np.uint16), 12, 16, "unknown", selection)


class DisplayRotationViewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ensure_qapplication()

    def setUp(self):
        configure_i18n(None)
        self.view = ImageView()
        self.view.resize(700, 500)
        self.image = QImage(160, 120, QImage.Format.Format_Grayscale8)
        self.image.fill(80)
        self.view.set_image(self.image)
        self.view.show()
        self.app.processEvents()

    def tearDown(self):
        self.view.close()
        self.view.deleteLater()
        self.app.processEvents()
        configure_i18n(None)

    def test_only_pixmap_rotates_and_roi_stays_screen_aligned(self):
        self.view.set_roi(30, 25, 40, 30)
        rect = self.view._roi_item.rect()
        original_key = self.view._pixmap_item.pixmap().cacheKey()
        for angle in (-90, -31.2, 12.5, 90, 0):
            with self.subTest(angle=angle):
                self.view.set_rotation(angle)
                self.assertEqual(rect, self.view._roi_item.rect())
                self.assertEqual(original_key, self.view._pixmap_item.pixmap().cacheKey())
                self.assertEqual(angle, self.view._pixmap_item.rotation())
                a = self.view.mapFromScene(rect.topLeft())
                b = self.view.mapFromScene(rect.topRight())
                c = self.view.mapFromScene(rect.bottomRight())
                self.assertEqual(a.y(), b.y())
                self.assertEqual(b.x(), c.x())

    def test_drag_on_rotated_image_selects_screen_rectangle(self):
        self.view.set_rotation(28)
        self.view.begin_roi_selection()
        start, end = QPointF(40.2, 30.2), QPointF(99.8, 79.8)
        QTest.mousePress(self.view.viewport(), Qt.MouseButton.LeftButton, pos=self.view.mapFromScene(start))
        QTest.mouseMove(self.view.viewport(), self.view.mapFromScene(end))
        QTest.mouseRelease(self.view.viewport(), Qt.MouseButton.LeftButton, pos=self.view.mapFromScene(end))
        selection = self.view.pixel_selection
        self.assertIsNotNone(selection)
        self.assertFalse(selection.is_source_rectangle)
        self.assertLessEqual(abs(selection.display_rect[0] - 40), 1)
        self.assertLessEqual(abs(selection.display_rect[1] - 30), 1)
        self.assertEqual(selection.source_bounds, self.view.roi)

    def test_fit_actual_size_and_wheel_work_at_both_ninety_degree_limits(self):
        zooms = []
        self.view.zoom_changed.connect(zooms.append)
        for angle in (-90, 90):
            self.view.set_rotation(angle)
            bounds = self.view.mapFromScene(self.view._pixmap_item.mapToScene(self.view._pixmap_item.boundingRect())).boundingRect()
            self.assertLessEqual(bounds.width(), self.view.viewport().width())
            self.assertLessEqual(bounds.height(), self.view.viewport().height())
            self.assertGreater(zooms[-1], 0)
            self.view.actual_size()
            self.assertEqual(100, zooms[-1])
            self.view.wheelEvent(SimpleNamespace(angleDelta=lambda: QPoint(0, 120)))
            self.assertAlmostEqual(120, zooms[-1])
            self.assertEqual(angle, self.view.rotation_degrees)
            self.view.fit_to_window()

    def test_angle_change_reprojects_roi_and_cancels_in_progress_drag(self):
        self.view.set_roi(30, 25, 40, 30)
        previous = self.view.pixel_selection
        selected = Mock()
        self.view.roi_selected.connect(selected)
        self.view.begin_roi_selection()
        self.view.set_rotation(15)
        self.assertFalse(self.view.roi_selection_mode)
        self.assertEqual(previous.display_rect, self.view.pixel_selection.display_rect)
        self.assertNotEqual(previous.source_polygon, self.view.pixel_selection.source_polygon)
        selected.assert_called_once_with(*self.view.roi)

    def test_frames_and_reconnect_keep_angle_without_reprocessing_source(self):
        self.view.set_rotation(-8.5)
        self.view.set_display_roi(30, 25, 40, 30)
        transform = self.view.transform()
        selection = self.view.pixel_selection
        for _ in range(5):
            self.view.set_image(self.image)
        self.assertEqual(transform, self.view.transform())
        self.assertEqual(selection, self.view.pixel_selection)
        self.view.clear_image()
        self.assertEqual(-8.5, self.view.rotation_degrees)
        self.assertIsNone(self.view.pixel_selection)
        self.view.set_image(self.image)
        self.assertEqual(-8.5, self.view._pixmap_item.rotation())

    def test_angle_range_and_finite_values_are_enforced(self):
        for value in (-90.1, 90.1, math.nan, math.inf):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.view.set_rotation(value)

    def test_mirror_toggles_reflect_current_screen_and_keep_roi_fixed(self):
        self.view.set_rotation(28)
        self.view.set_display_roi(35, 30, 65, 45)
        rect = self.view._roi_item.rect()
        original_key = self.view._pixmap_item.pixmap().cacheKey()
        source = QPointF(55, 35)
        original = self.view._pixmap_item.mapToScene(source)
        self.view.set_mirrors(True, False)
        mirrored = self.view._pixmap_item.mapToScene(source)
        self.assertAlmostEqual(160 - original.x(), mirrored.x())
        self.assertAlmostEqual(original.y(), mirrored.y())
        self.assertEqual(-28, self.view.rotation_degrees)
        self.assertEqual(rect, self.view._roi_item.rect())
        self.assertTrue(self.view.pixel_selection.mirror_horizontal)
        self.view.set_mirrors(True, True)
        both = self.view._pixmap_item.mapToScene(source)
        self.assertAlmostEqual(mirrored.x(), both.x())
        self.assertAlmostEqual(120 - mirrored.y(), both.y())
        self.assertEqual(rect, self.view._roi_item.rect())
        self.view.set_mirrors(False, False)
        restored = self.view._pixmap_item.mapToScene(source)
        self.assertAlmostEqual(original.x(), restored.x())
        self.assertAlmostEqual(original.y(), restored.y())
        self.assertEqual(original_key, self.view._pixmap_item.pixmap().cacheKey())

    def test_clockwise_rotation_after_any_mirror_keeps_direction(self):
        source = QPointF(55, 35)
        clockwise = QTransform().translate(80, 60).rotate(1).translate(-80, -60)
        for horizontal, vertical in ((False, False), (True, False), (False, True), (True, True)):
            self.view.set_mirrors(horizontal, vertical)
            self.view.set_rotation(25)
            before = self.view._pixmap_item.mapToScene(source)
            self.view.set_rotation(26)
            after = self.view._pixmap_item.mapToScene(source)
            expected = clockwise.map(before)
            self.assertAlmostEqual(expected.x(), after.x())
            self.assertAlmostEqual(expected.y(), after.y())

    def test_mirrors_survive_frames_reconnect_and_resolution_change(self):
        self.view.set_mirrors(True, True)
        self.view.set_rotation(12)
        self.view.set_display_roi(35, 30, 65, 45)
        for _ in range(3):
            self.view.set_image(self.image)
        self.view.clear_image()
        self.view.set_image(self.image)
        larger = QImage(320, 240, QImage.Format.Format_Grayscale8)
        larger.fill(100)
        self.view.set_image(larger)
        self.assertIsNone(self.view.pixel_selection)
        self.assertTrue(self.view.mirror_horizontal)
        self.assertTrue(self.view.mirror_vertical)
        self.assertEqual(12, self.view.rotation_degrees)
        point = self.view._pixmap_item.mapToScene(QPointF(150, 110))
        reference = QTransform().translate(160, 120).rotate(12).scale(-1, -1).translate(-160, -120).map(QPointF(150, 110))
        self.assertAlmostEqual(reference.x(), point.x())
        self.assertAlmostEqual(reference.y(), point.y())

    def test_mirror_buttons_toggle_independently_and_sync_without_extra_signals(self):
        control = PreviewRotationControl()
        self.addCleanup(control.deleteLater)
        control.mirroring_changed.connect(self.view.set_mirrors)
        self.view.mirroring_changed.connect(control.set_mirrors)
        self.view.rotation_changed.connect(control.set_angle)
        control.rotation_changed.connect(self.view.set_rotation)
        flips = []
        control.mirroring_changed.connect(lambda *state: flips.append(state))
        self.view.set_rotation(20)
        control.horizontal_mirror_button.click()
        self.assertEqual([(True, False)], flips)
        self.assertEqual(-20, control.angle_spin.value())
        control.vertical_mirror_button.click()
        self.assertEqual((True, True), flips[-1])
        self.assertEqual(20, control.angle_spin.value())
        set_language(Language.EN_US, persist=False)
        self.assertEqual(2, len(flips))
        self.assertTrue(control.horizontal_mirror_button.isChecked())
        self.assertTrue(control.vertical_mirror_button.isChecked())
        self.assertIn("left/right", control.horizontal_mirror_button.toolTip())
        control.reset_button.click()
        self.assertEqual(0, self.view.rotation_degrees)
        self.assertTrue(self.view.mirror_horizontal)
        self.assertTrue(self.view.mirror_vertical)

    def test_control_steps_limits_reset_and_translation_do_not_double_emit(self):
        control = PreviewRotationControl()
        self.addCleanup(control.deleteLater)
        changes = []
        control.rotation_changed.connect(changes.append)
        control.left_button.click()
        self.assertEqual([-1], changes)
        control.angle_spin.stepBy(1)
        self.assertAlmostEqual(-.9, changes[-1])
        control.set_angle(-90)
        self.assertFalse(control.left_button.isEnabled())
        control.set_angle(90)
        self.assertFalse(control.right_button.isEnabled())
        count = len(changes)
        set_language(Language.EN_US, persist=False)
        self.assertEqual("Angle ", control.angle_spin.prefix())
        self.assertEqual(count, len(changes))
        control.reset_button.click()
        self.assertEqual(0, changes[-1])

    def test_main_window_routes_same_selection_to_dn_and_software_ae(self):
        host = _LiveViewROIHarness()
        self.addCleanup(host.image_view.deleteLater)
        host.controller.set_display_auto_exposure_roi = Mock(return_value=True)
        host.image_view.set_image(self.image)
        host.image_view.set_rotation(25)
        host.image_view.set_display_roi(30, 25, 40, 30)
        selection = host.image_view.pixel_selection
        host._latest_scientific_frame = np.full((120, 160), 1000, np.uint16)
        host._latest_effective_dn_status = {"SensorBitDepth": 12, "ContainerBitDepth": 16,
                                          "RawValueAlignment": "right", "EffectiveDNMax": 4095}
        host.on_live_view_dn_roi_selected(*selection.source_bounds)
        host.controller.set_display_auto_exposure_roi.assert_called_once_with(selection)
        self.assertIn("1000 /4095", host.live_view_roi_dn_value.text())


class DisplayAEFeedbackTests(unittest.TestCase):
    def model(self, mode="Once"):
        return DisplayROIExposure(mode, 1000, 100, 100, 10000, 100, 800, 2000, 10, 1, 0)

    def test_old_missing_and_wrong_exposure_frames_cannot_drive_feedback(self):
        for sequence, exposure, gain in ((10, 1000, 100), (11, None, None), (11, 900, 100), (11, 1000, 200)):
            with self.subTest(sequence=sequence, exposure=exposure):
                self.assertIsNone(self.model().observe(100, sequence, exposure, gain, 1))

    def test_exposure_priority_and_gain_only_after_exposure_limit(self):
        model = self.model()
        self.assertEqual((2000, 100), model.observe(100, 11, 1000, 100, 1))
        model.applied(10000, 100, 11)
        self.assertEqual((10000, 400), model.observe(100, 12, 10000, 100, 2))

    def test_convergence_requires_two_distinct_fresh_frames(self):
        model = self.model()
        self.assertIsNone(model.observe(2000, 11, 1000, 100, 1))
        self.assertIsNone(model.observe(2000, 11, 1000, 100, 1))
        self.assertEqual("converged", model.observe(2000, 12, 1000, 100, 2))

    def test_unreachable_target_and_timeout_are_failures(self):
        model = self.model()
        model.exposure_us, model.gain_percent = 10000, 800
        with self.assertRaisesRegex(RuntimeError, "unreachable"):
            model.observe(0, 11, 10000, 800, 1)
        with self.assertRaisesRegex(RuntimeError, "timed out"):
            self.model().observe(None, 11, None, None, 16)


class DisplayRotationMainWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ensure_qapplication()

    def test_capture_records_mirrors_without_changing_saved_pixels(self):
        self.addCleanup(configure_i18n, None)
        with TemporaryDirectory() as runtime:
            settings = QSettings(str(Path(runtime) / "capture.ini"), QSettings.Format.IniFormat)
            with patch("gui.main_window.QSettings", return_value=settings), patch(
                "gui.main_window.QStandardPaths.writableLocation", return_value=runtime,
            ), patch("gui.main_window.QTimer.singleShot"):
                window = MainWindow()
            try:
                image = QImage(320, 240, QImage.Format.Format_Grayscale8)
                image.fill(80)
                image.setPixelColor(10, 20, Qt.GlobalColor.white)
                window.on_frame_ready(image)
                window.image_view.set_rotation(13)
                output = Path(runtime) / "capture.png"
                with patch.object(window.controller, "current_exposure", return_value=(1000, 100)), patch.object(
                    window.controller, "capture_metadata", return_value={"EffectiveDNMax": 4095},
                ), patch("gui.main_window_devices.save_image_and_metadata", return_value=(output, output.with_suffix(".json"))) as save, patch(
                    "gui.main_window_devices.QMessageBox.information",
                ):
                    for horizontal, vertical in ((True, False), (False, True), (True, True)):
                        window.image_view.set_mirrors(horizontal, vertical)
                        window._save_image(str(output), "manual", None)
                        saved_image, _, metadata = save.call_args.args
                        self.assertEqual(image, saved_image)
                        self.assertEqual(horizontal, metadata["DisplayMirrorHorizontal"])
                        self.assertEqual(vertical, metadata["DisplayMirrorVertical"])
                        self.assertFalse(metadata["DisplayMirroringAppliedToSavedPixels"])
                        self.assertFalse(metadata["DisplayRotationAppliedToSavedPixels"])
                        self.assertIsNone(metadata["AutoExposureController"])
            finally:
                window.close()

    def test_recipe_cleanup_restores_exact_preview_selection_instead_of_envelope(self):
        selection = display_roi_selection((10, 8, 18, 12), 40, 30, 33)
        host = SimpleNamespace(
            controller=Mock(is_open=True), emergency_manager=SimpleNamespace(is_active=False),
            smu_manager=SimpleNamespace(control=SimpleNamespace(ownership=None)),
            _recipe_rois_active=True, _live_view_dn_roi=selection.source_bounds,
            image_view=SimpleNamespace(pixel_selection=selection),
            stop_measurement_button=Mock(), _update_measurement_controls=Mock(),
        )
        _clear_measurement_worker(host)
        host.controller.set_display_auto_exposure_roi.assert_called_once_with(selection)
        host.controller.set_auto_exposure_roi.assert_not_called()
        self.assertIsNone(host._measurement_worker)

    def test_bilingual_header_preserves_visible_dn_and_ae_on_small_window(self):
        self.addCleanup(configure_i18n, None)
        with TemporaryDirectory() as runtime:
            settings = QSettings(str(Path(runtime) / "ui.ini"), QSettings.Format.IniFormat)
            with patch("gui.main_window.QSettings", return_value=settings), patch(
                "gui.main_window.QStandardPaths.writableLocation", return_value=runtime,
            ), patch("gui.main_window.QTimer.singleShot"):
                window = MainWindow()
            try:
                image = QImage(320, 240, QImage.Format.Format_Grayscale8)
                image.fill(80)
                window.image_view.set_image(image)
                window.image_view.set_rotation(20)
                window.image_view.set_display_roi(100, 80, 90, 60)
                selection = window.image_view.pixel_selection
                window._latest_scientific_frame = np.full((240, 320), 1000, np.uint16)
                status = {"SensorBitDepth": 12, "ContainerBitDepth": 16,
                          "RawValueAlignment": "right", "EffectiveDNMax": 4095,
                          "AutoExposureController": "DisplayROI", "AutoExposureMode": "Continuous",
                          "AutoExposureTargetDN": 2048, "AutoExposureROIMode": "DisplayROI",
                          "AutoExposureROIVerified": True}
                with patch.object(window.controller, "set_display_auto_exposure_roi", return_value=True) as apply:
                    window.on_live_view_dn_roi_selected(*selection.source_bounds)
                    window.on_effective_dn_status_changed(status)
                    window.show()
                    for language in (Language.ZH_TW, Language.EN_US):
                        set_language(language, persist=False)
                        window.view_title.setText(window.view_title.text() + " [IUA8300KMB]")
                        for width in (800, 1500):
                            window.resize(width, 800)
                            for _ in range(3):
                                self.app.processEvents()
                            self.assertLessEqual(window.width(), width)
                            header = window.rotation_control.parentWidget()
                            self.assertLess(window.rotation_control.geometry().right(),
                                            window.select_dn_roi_button.geometry().left())
                            for control in (window.rotation_control, window.select_dn_roi_button,
                                            window.clear_dn_roi_button):
                                self.assertTrue(header.rect().contains(control.geometry()))
                            for label in (window.live_view_roi_value, window.live_view_roi_dn_value,
                                          window.live_view_ae_metering_value):
                                self.assertTrue(label.isVisible())
                                self.assertGreater(label.width(), 50)
                                self.assertTrue(header.rect().contains(label.geometry()))
                        self.assertIn("1000 /4095", window.live_view_roi_dn_value.text())
                        if language is Language.EN_US:
                            self.assertIn("Display ROI", window.live_view_roi_value.text())
                            self.assertIn("original-pixel", window.auto_exposure_target_dn_value.toolTip())
                        self.assertEqual(selection, window.image_view.pixel_selection)
                    window.image_view.begin_roi_selection()
                    window._measurement_worker = object()
                    _set_measurement_controls_locked(window, True)
                    self.assertFalse(window.image_view.roi_selection_mode)
                    window._update_live_view_roi_controls()
                    for control in (window.rotation_control, window.select_dn_roi_button, window.clear_dn_roi_button):
                        self.assertFalse(control.isEnabled())
                    window.on_live_view_dn_roi_selected(*selection.source_bounds)
                    window.clear_live_view_dn_roi()
                    apply.assert_called_once_with(selection)
            finally:
                window._measurement_worker = None
                window.close()


class DisplayAECamera(FakeModeCamera):
    def get_MinAutoExpoTimeAGain(self):
        return 100, 100

    def get_MaxAutoExpoTimeAGain(self):
        return 400000, 800


class DisplayAEControllerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ensure_qapplication()

    def setUp(self):
        self.camera = DisplayAECamera(exposure_us=1000, gain=100)
        self.control = configured_controller(self.camera)
        self.control._width, self.control._height = 40, 30
        self.control._effective_dn_max = 4095
        self.selection = display_roi_selection((10, 8, 18, 12), 40, 30, 33)
        self.results = []
        self.control.auto_exposure_result.connect(lambda *values: self.results.append(values))

    def tearDown(self):
        self.control.close_camera()

    def select(self, continuous=False):
        if continuous:
            self.control._sdk_auto_exposure_mode = SDKAutoExposureMode.CONTINUOUS
            self.camera.auto_exposure_enable = 1
        self.assertTrue(self.control.set_display_auto_exposure_roi(self.selection))

    def feed(self, mean, *, exposure=True, gain=True):
        self.control._frame_sequence += 1
        sequence = self.control._frame_sequence
        self.control._latest_metering_mean_effective_dn = mean
        self.control._frame_capture_metadata[sequence] = {
            "FrameExposureUs": self.camera.exposure_us if exposure else None,
            "FrameGainPercent": self.camera.gain if gain else None,
        }
        self.control._advance_display_auto_exposure(sequence)

    def test_native_ae_is_off_before_software_feedback_and_status_is_truthful(self):
        self.select(continuous=True)
        self.assertLess(self.camera.calls.index(("sdk_auto", 0)),
                        self.camera.calls.index(("ae_roi", *self.selection.source_bounds)))
        self.assertEqual(0, self.camera.auto_exposure_enable)
        self.assertIs(self.control.sdk_auto_exposure_mode, SDKAutoExposureMode.MANUAL)
        status = self.control._effective_dn_status()
        self.assertEqual("DisplayROI", status["AutoExposureController"])
        self.assertEqual("Continuous", status["AutoExposureMode"])
        self.assertEqual("DisplayROI", status["AutoExposureROIMode"])
        self.control._sync_sdk_ae_readback(0)
        self.assertTrue(self.control._continuous_auto_exposure_requested)

    def test_once_converges_on_mask_mean_and_never_enables_native_ae(self):
        self.select()
        self.control.start_auto_exposure_once()
        for _ in range(30):
            self.feed(min(4095, 100 * self.camera.exposure_us / 1000 * self.camera.gain / 100))
            if self.results:
                break
        self.assertTrue(self.results, "feedback did not complete")
        self.assertTrue(self.results[-1][0], self.results)
        self.assertLessEqual(abs(100 * self.camera.exposure_us / 1000 * self.camera.gain / 100 - 2048), 41)
        self.assertIsNone(self.control._display_ae)
        self.assertFalse(any(call[0] == "sdk_auto" and call[1] != 0 for call in self.camera.calls))

    def test_missing_frame_metadata_does_not_write_exposure(self):
        self.select(continuous=True)
        self.camera.calls.clear()
        self.feed(100, exposure=False)
        self.feed(100, gain=False)
        self.assertFalse(any(call[0] in {"exposure", "gain"} for call in self.camera.calls))

    def test_manual_lock_formal_measurement_and_close_stop_pending_feedback(self):
        for stop in (self.control.switch_to_manual_exposure, self.control.lock_current_exposure,
                     self.control.disable_auto_exposure_for_formal_measurement):
            self.select(continuous=True)
            stop()
            self.camera.calls.clear()
            self.feed(100)
            self.assertIsNone(self.control._display_ae)
            self.assertFalse(any(call[0] in {"exposure", "gain"} for call in self.camera.calls))

    def test_stream_change_and_limit_failure_do_not_report_convergence(self):
        self.select()
        self.control.start_auto_exposure_once()
        self.control._stream_generation += 1
        self.feed(100)
        self.assertFalse(self.results[-1][0])
        self.assertIsNone(self.control._display_ae)
        self.assertEqual(0, self.camera.auto_exposure_enable)

    def test_readback_failure_disables_feedback(self):
        self.select(continuous=True)
        with patch.object(self.camera, "get_ExpoAGain", return_value=999):
            self.assertFalse(self.control.set_display_auto_exposure_roi(self.selection))
        self.assertIsNone(self.control._display_ae)
        self.assertFalse(self.control.auto_exposure_roi_verified)

    def test_unverified_native_ae_off_cannot_start_mask_feedback(self):
        self.camera.auto_exposure_enable = 1
        with patch.object(self.camera, "put_AutoExpoEnable"):
            self.assertFalse(self.control.set_display_auto_exposure_roi(self.selection))
        self.assertIsNone(self.control._display_ae)
        self.assertFalse(self.control.auto_exposure_roi_verified)
        self.assertFalse(any(call[0] in {"exposure", "gain"} for call in self.camera.calls))

    def test_native_calibration_is_not_claimed_for_display_roi_metering(self):
        self.select(continuous=True)
        self.control._ae_calibration_profile = SimpleNamespace(
            profile_id="native-only", created_at="2026-12-17", resolution=(40, 30),
        )
        self.assertFalse(self.control._effective_dn_status()["AutoExposureCalibrationApplied"])
        self.assertFalse(self.control.capture_metadata()["AutoExposureCalibrationApplied"])
        self.assertEqual("DisplayROI", self.control.auto_exposure_roi_status()["mode"])

    def test_target_change_restarts_stability_with_new_effective_dn_target(self):
        self.select(continuous=True)
        self.control.set_auto_exposure_target_percent(30)
        self.assertEqual(round(4095 * .3), self.control._display_ae.target_dn)
        self.assertEqual(0, self.control._display_ae.stable_frames)

    def test_clear_roi_restores_continuous_native_ae_without_leaking_mask(self):
        self.select(continuous=True)
        self.assertTrue(self.control.reset_auto_exposure_roi())
        self.assertIsNone(self.control.display_roi_selection)
        self.assertIsNone(self.control._display_ae)
        self.assertEqual(1, self.camera.auto_exposure_enable)

    def test_recipe_restore_reinstates_exact_mask_and_software_mode(self):
        self.select(continuous=True)
        snapshot = self.control.capture_metadata()
        self.control.disable_auto_exposure_for_formal_measurement()
        self.control.restore_exposure_state(snapshot)
        self.assertEqual(self.selection, self.control.display_roi_selection)
        self.assertEqual("Continuous", self.control._display_ae.mode)
        self.assertEqual(0, self.camera.auto_exposure_enable)
        self.assertFalse(self.control.capture_metadata()["SDKAutoExposureEnabled"])

    def test_recipe_restore_preserves_both_mirror_flags_and_exact_mask(self):
        self.selection = display_roi_selection((10, 8, 18, 12), 40, 30, -33,
            mirror_horizontal=True, mirror_vertical=True)
        self.select(continuous=True)
        snapshot = self.control.capture_metadata()
        self.assertTrue(snapshot["DisplayROI"]["mirror_horizontal"])
        self.assertTrue(snapshot["DisplayROI"]["mirror_vertical"])
        self.control.disable_auto_exposure_for_formal_measurement()
        self.control.restore_exposure_state(snapshot)
        self.assertEqual(self.selection, self.control.display_roi_selection)
        self.assertEqual("Continuous", self.control._display_ae.mode)
        self.assertEqual(0, self.camera.auto_exposure_enable)

    def test_native_convergence_event_cannot_finish_software_once(self):
        self.select()
        self.control.start_auto_exposure_once()
        self.control._handle_sdk_ae_event(nncam.NNCAM_EVENT_AUTOEXPO_CONV,
                                          self.control._stream_generation,
                                          self.control._ae_operation_generation)
        self.assertEqual([], self.results)
        self.assertIsNotNone(self.control._display_ae)


class DisplayROIPullIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ensure_qapplication()

    def test_pull_failure_cancels_feedback_and_cannot_complete_once_successfully(self):
        camera = _FakeMonoCamera()
        control, errors = _open(camera)
        self.addCleanup(control.close_camera)
        self.assertTrue(control.is_open, errors)
        selection = display_roi_selection((-.2, -.2, 2.8, 2.2), 3, 2, 33)
        self.assertTrue(control.set_display_auto_exposure_roi(selection))
        results = []
        control.auto_exposure_result.connect(lambda *values: results.append(values))
        control.start_auto_exposure_once()
        self.assertIsNotNone(control._display_ae)
        camera.pull_error = RuntimeError("injected frame failure")
        control._pull_live_frame()
        self.assertIsNone(control._display_ae)
        self.assertFalse(control.auto_exposure_roi_verified)
        self.assertFalse(control._continuous_auto_exposure_requested)
        self.assertFalse(results[-1][0])
        self.assertEqual(0, camera.auto_exposure_enable)

    def test_pulled_frame_drives_ae_from_exact_pixels_outside_envelope_are_ignored(self):
        camera = _FakeMonoCamera()
        device = _mono_device()
        device.model.res[0].width, device.model.res[0].height = 40, 30
        control, errors = _open(camera, device)
        self.addCleanup(control.close_camera)
        self.assertTrue(control.is_open, errors)
        control._raw_value_alignment = "right"
        control._alignment_verifier = None
        selection = display_roi_selection((10, 8, 18, 12), 40, 30, 33,
                                          mirror_horizontal=True)
        self.assertFalse(selection.is_source_rectangle)
        self.assertTrue(control.set_display_auto_exposure_roi(selection))
        raw = np.full((30, 40), 4000, dtype=np.uint16)
        for x, y in pixels(selection):
            raw[y, x] = 100
        padded = np.zeros((30, control._pitch // 2), dtype="<u2")
        padded[:, :40] = raw
        control._buffer = padded.tobytes()
        frames = []
        control.scientific_frame_ready.connect(lambda source, *_: frames.append(source))
        control._pull_live_frame()
        self.assertEqual(100, control._latest_metering_mean_effective_dn)
        self.assertTrue(np.array_equal(raw, frames[-1]))
        self.assertGreater(control._latest_mean_effective_dn, 100)
        self.assertGreater(camera.exposure_us, 1000)
        self.assertEqual(0, camera.auto_exposure_enable)
        self.assertEqual(selection.pixel_count, control.capture_metadata()["DisplayROI"]["pixel_count"])


if __name__ == "__main__":
    unittest.main()
