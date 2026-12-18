from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QImage, QPainter, QPen, QPixmap, QTransform
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsPixmapItem,
    QGraphicsRectItem,
    QGraphicsScene,
    QGraphicsTextItem,
    QGraphicsView,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from core.i18n import i18n, tr
from .preview_roi import DisplayROISelection, display_roi_selection


class ImageView(QGraphicsView):
    """Zoomable, pannable image canvas similar to the vendor viewer."""

    zoom_changed = Signal(float)
    rotation_changed = Signal(float)
    mirroring_changed = Signal(bool, bool)
    roi_selected = Signal(int, int, int, int)
    roi_cleared = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._scene = QGraphicsScene(self)
        self._pixmap_item = QGraphicsPixmapItem()
        self._scene.addItem(self._pixmap_item)
        self._roi_item = QGraphicsRectItem()
        roi_pen = QPen(QColor("#ffcc00"), 2.0)
        roi_pen.setCosmetic(True)
        self._roi_item.setPen(roi_pen)
        self._roi_item.setBrush(Qt.BrushStyle.NoBrush)
        self._roi_item.setZValue(10.0)
        self._roi_item.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self._roi_item.setVisible(False)
        self._scene.addItem(self._roi_item)
        self._message_item = QGraphicsTextItem(tr("camera.not_connected"))
        self._message_item.setDefaultTextColor(QColor("#edf0f2"))
        self._scene.addItem(self._message_item)
        self._scene.setSceneRect(0, 0, 800, 600)
        self._center_message()
        self.setScene(self._scene)
        self.setBackgroundBrush(QBrush(QColor("#74787c")))
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setMinimumSize(320, 240)
        self._has_image = False
        self._fit_mode = True
        self._rotation_degrees = 0.0
        self._mirror_horizontal = False
        self._mirror_vertical = False
        self._roi: tuple[int, int, int, int] | None = None
        self._display_roi: QRectF | None = None
        self._pixel_selection: DisplayROISelection | None = None
        self._roi_selection_mode = False
        self._roi_selection_start: QPointF | None = None
        self._selection_previous_roi: tuple[int, int, int, int] | None = None
        i18n.language_changed.connect(self.retranslate)

    def retranslate(self, _language: str = "") -> None:
        self._message_item.setPlainText(tr("camera.not_connected"))
        self._center_message()

    def set_image(self, image: QImage) -> None:
        previous_size = (
            (self._pixmap_item.pixmap().width(), self._pixmap_item.pixmap().height())
            if self._has_image
            else None
        )
        new_size = (image.width(), image.height())
        if previous_size is not None and previous_size != new_size:
            self.clear_roi()
        self._pixmap_item.setPixmap(QPixmap.fromImage(image))
        self._apply_image_orientation()
        self._message_item.setVisible(False)
        self._scene.setSceneRect(self._pixmap_item.mapRectToScene(self._pixmap_item.boundingRect()))
        if not self._has_image or (previous_size != new_size and self._fit_mode):
            self.fit_to_window()
        self._has_image = True

    def clear_image(self) -> None:
        self.clear_roi()
        self._pixmap_item.setPixmap(QPixmap())
        self._has_image = False
        self._fit_mode = True
        self.resetTransform()
        self._scene.setSceneRect(0, 0, max(self.viewport().width(), 640), max(self.viewport().height(), 480))
        self._message_item.setVisible(True)
        self._center_message()

    @property
    def has_image(self) -> bool:
        return self._has_image and not self._pixmap_item.pixmap().isNull()

    @property
    def roi(self) -> tuple[int, int, int, int] | None:
        return self._roi

    @property
    def roi_selection_mode(self) -> bool:
        return self._roi_selection_mode

    @property
    def rotation_degrees(self) -> float:
        return self._rotation_degrees

    @property
    def mirror_horizontal(self) -> bool:
        return self._mirror_horizontal

    @property
    def mirror_vertical(self) -> bool:
        return self._mirror_vertical

    @property
    def pixel_selection(self) -> DisplayROISelection | None:
        return self._pixel_selection

    def set_rotation(self, degrees: float) -> None:
        """Rotate only the image; the display ROI stays horizontal/vertical."""
        self._set_orientation(degrees, self._mirror_horizontal, self._mirror_vertical)

    def set_mirrors(self, horizontal: bool, vertical: bool) -> None:
        if not isinstance(horizontal, bool) or not isinstance(vertical, bool):
            raise ValueError("Display mirror states must be booleans")
        # Reflect about the current screen axes. Re-express the angle so later
        # left/right rotation still turns the displayed image left/right.
        odd_change = (horizontal != self._mirror_horizontal) != (vertical != self._mirror_vertical)
        angle = -self._rotation_degrees if odd_change else self._rotation_degrees
        self._set_orientation(angle, horizontal, vertical)

    def _apply_image_orientation(self) -> None:
        center = self._pixmap_item.boundingRect().center()
        sx = -1 if self._mirror_horizontal else 1
        sy = -1 if self._mirror_vertical else 1
        self._pixmap_item.setTransformOriginPoint(center)
        self._pixmap_item.setTransform(QTransform(sx, 0, 0, sy, (1 - sx) * center.x(), (1 - sy) * center.y()))
        # Qt applies the item's rotation before its base transform.
        self._pixmap_item.setRotation(sx * sy * self._rotation_degrees)

    def _set_orientation(self, degrees: float, horizontal: bool, vertical: bool) -> None:
        angle = float(degrees)
        if not math.isfinite(angle) or not -90.0 <= angle <= 90.0:
            raise ValueError("Display rotation must be finite and between -90 and +90 degrees")
        angle_changed = angle != self._rotation_degrees
        mirrors_changed = (horizontal, vertical) != (self._mirror_horizontal, self._mirror_vertical)
        if not angle_changed and not mirrors_changed:
            return
        self.cancel_roi_selection()
        center = self.mapToScene(self.viewport().rect().center())
        scale = self._view_scale()
        self._rotation_degrees = angle
        self._mirror_horizontal, self._mirror_vertical = horizontal, vertical
        if self.has_image:
            self._apply_image_orientation()
            self._scene.setSceneRect(self._pixmap_item.mapRectToScene(self._pixmap_item.boundingRect()))
            if self._fit_mode:
                self.fit_to_window()
            else:
                self.setTransform(QTransform().scale(scale, scale))
                self.centerOn(center)
                self.zoom_changed.emit(scale * 100.0)
            if self._display_roi is not None:
                rect = self._display_roi
                try:
                    self.set_display_roi(rect.x(), rect.y(), rect.width(), rect.height())
                except ValueError:
                    self.clear_roi()
                else:
                    self.roi_selected.emit(*self._roi)
        if angle_changed:
            self.rotation_changed.emit(angle)
        if mirrors_changed:
            self.mirroring_changed.emit(horizontal, vertical)

    def _view_scale(self) -> float:
        # m11 alone is scale*cos(angle), and becomes zero at +/-90 degrees.
        transform = self.transform()
        return math.hypot(transform.m11(), transform.m12())

    def begin_roi_selection(self) -> bool:
        if not self.has_image:
            return False
        self._roi_selection_mode = True
        self._roi_selection_start = None
        self._selection_previous_roi = self._roi
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.viewport().setCursor(Qt.CursorShape.CrossCursor)
        return True

    def cancel_roi_selection(self) -> None:
        if not self._roi_selection_mode:
            return
        if self._roi is None:
            self._roi_item.setVisible(False)
        else:
            self._apply_roi_overlay(self._roi)
        self._finish_roi_selection()

    def set_roi(self, x: int, y: int, width: int, height: int) -> None:
        if not self.has_image:
            raise ValueError("Cannot set an ROI without an image")
        if self._rotation_degrees != 0.0 or self._mirror_horizontal or self._mirror_vertical:
            raise ValueError("Use display coordinates for an ROI on a rotated or mirrored image")
        image_width = self._pixmap_item.pixmap().width()
        image_height = self._pixmap_item.pixmap().height()
        roi = (int(x), int(y), int(width), int(height))
        if (
            roi[0] < 0
            or roi[1] < 0
            or roi[2] <= 0
            or roi[3] <= 0
            or roi[0] + roi[2] > image_width
            or roi[1] + roi[3] > image_height
        ):
            raise ValueError("ROI must be a non-empty rectangle inside the image")
        self.set_display_roi(*roi)

    def set_display_roi(self, x: float, y: float, width: float, height: float) -> None:
        if not self.has_image:
            raise ValueError("Cannot set an ROI without an image")
        pixmap = self._pixmap_item.pixmap()
        selection = display_roi_selection(
            (x, y, width, height), pixmap.width(), pixmap.height(), self._rotation_degrees,
            mirror_horizontal=self._mirror_horizontal, mirror_vertical=self._mirror_vertical,
        )
        self._pixel_selection = selection
        self._roi = selection.source_bounds
        self._display_roi = QRectF(*selection.display_rect)
        self._apply_roi_overlay(self._roi)

    def clear_roi(self) -> None:
        had_roi = self._roi is not None
        self._roi = None
        self._display_roi = None
        self._pixel_selection = None
        self._roi_item.setVisible(False)
        self._finish_roi_selection()
        if had_roi:
            self.roi_cleared.emit()

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt API name
        if (
            self._roi_selection_mode
            and event.button() is Qt.MouseButton.LeftButton
            and self.has_image
        ):
            self._roi_selection_start = self._clamped_image_point(
                self.mapToScene(event.position().toPoint())
            )
            self._roi_item.setRect(QRectF(self._roi_selection_start, self._roi_selection_start))
            self._roi_item.setVisible(True)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt API name
        if self._roi_selection_mode and self._roi_selection_start is not None:
            current = self._clamped_image_point(
                self.mapToScene(event.position().toPoint())
            )
            self._roi_item.setRect(
                QRectF(self._roi_selection_start, current).normalized()
            )
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt API name
        if (
            self._roi_selection_mode
            and self._roi_selection_start is not None
            and event.button() is Qt.MouseButton.LeftButton
        ):
            current = self._clamped_image_point(
                self.mapToScene(event.position().toPoint())
            )
            roi = self._integer_roi(self._roi_selection_start, current)
            if roi is not None:
                try:
                    self.set_display_roi(*roi)
                except ValueError:
                    roi = None
            if roi is None:
                self._roi = self._selection_previous_roi
                if self._roi is None:
                    self._roi_item.setVisible(False)
                else:
                    self._apply_roi_overlay(self._roi)
            else:
                self._apply_roi_overlay(self._roi)
            self._finish_roi_selection()
            if roi is not None:
                self.roi_selected.emit(*self._roi)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _finish_roi_selection(self) -> None:
        self._roi_selection_mode = False
        self._roi_selection_start = None
        self._selection_previous_roi = None
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.viewport().unsetCursor()

    def _clamped_image_point(self, point: QPointF) -> QPointF:
        bounds = self._pixmap_item.mapRectToScene(self._pixmap_item.boundingRect())
        return QPointF(
            min(max(point.x(), bounds.left()), bounds.right()),
            min(max(point.y(), bounds.top()), bounds.bottom()),
        )

    def _integer_roi(
        self, start: QPointF, end: QPointF
    ) -> tuple[int, int, int, int] | None:
        bounds = self._pixmap_item.mapRectToScene(self._pixmap_item.boundingRect())
        x0 = max(math.floor(min(start.x(), end.x())), math.floor(bounds.left()))
        y0 = max(math.floor(min(start.y(), end.y())), math.floor(bounds.top()))
        x1 = min(math.ceil(max(start.x(), end.x())), math.ceil(bounds.right()))
        y1 = min(math.ceil(max(start.y(), end.y())), math.ceil(bounds.bottom()))
        if x1 <= x0 or y1 <= y0:
            return None
        return x0, y0, x1 - x0, y1 - y0

    def _apply_roi_overlay(self, roi: tuple[int, int, int, int]) -> None:
        self._roi_item.setRect(self._display_roi if self._display_roi is not None else QRectF(*roi))
        self._roi_item.setVisible(True)

    def fit_to_window(self) -> None:
        if self._pixmap_item.pixmap().isNull():
            return
        self.resetTransform()
        self.fitInView(self._pixmap_item, Qt.AspectRatioMode.KeepAspectRatio)
        self._fit_mode = True
        self.zoom_changed.emit(self._view_scale() * 100.0)

    def actual_size(self) -> None:
        if self._pixmap_item.pixmap().isNull():
            return
        self.resetTransform()
        self.centerOn(self._pixmap_item)
        self._fit_mode = False
        self.zoom_changed.emit(100.0)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt API name
        super().resizeEvent(event)
        if not self._has_image:
            self._scene.setSceneRect(0, 0, max(self.viewport().width(), 640), max(self.viewport().height(), 480))
            self._center_message()
        elif self._fit_mode:
            self.fit_to_window()

    def wheelEvent(self, event) -> None:  # noqa: N802 - Qt API name
        if self._pixmap_item.pixmap().isNull():
            return
        factor = 1.20 if event.angleDelta().y() > 0 else (1.0 / 1.20)
        proposed = self._view_scale() * factor
        if 0.02 <= proposed <= 20.0:
            self.scale(factor, factor)
            self._fit_mode = False
            self.zoom_changed.emit(self._view_scale() * 100.0)

    def _center_message(self) -> None:
        bounds = self._message_item.boundingRect()
        scene = self._scene.sceneRect()
        self._message_item.setPos(
            scene.center().x() - bounds.width() / 2,
            scene.center().y() - bounds.height() / 2,
        )


class CollapsibleSection(QWidget):
    """Compact accordion section used by the camera control sidebar."""

    def __init__(self, title: str, content: QWidget, expanded: bool = True) -> None:
        super().__init__()
        self._button = QToolButton()
        self._button.setText(title)
        self._button.setCheckable(True)
        self._button.setChecked(expanded)
        self._button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self._button.setArrowType(Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow)
        self._button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._button.clicked.connect(self._toggle)
        self._content = content
        self._content.setVisible(expanded)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(1)
        layout.addWidget(self._button)
        layout.addWidget(self._content)

    def _toggle(self, expanded: bool) -> None:
        self._button.setArrowType(Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow)
        self._content.setVisible(expanded)

    def set_title(self, title: str) -> None:
        self._button.setText(title)
