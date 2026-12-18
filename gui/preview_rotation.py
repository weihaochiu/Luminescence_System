from __future__ import annotations

"""Compact display angle and mirror controls for the live-view header."""

from PySide6.QtCore import QPointF, QSignalBlocker, Qt, Signal
from PySide6.QtGui import QIcon, QPainter, QPen, QPixmap, QPolygonF, QTransform
from PySide6.QtWidgets import QDoubleSpinBox, QHBoxLayout, QStyle, QToolButton, QWidget

from core.i18n import i18n, tr


class PreviewRotationControl(QWidget):
    rotation_changed = Signal(float)
    mirroring_changed = Signal(bool, bool)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.left_button = QToolButton()
        self.right_button = QToolButton()
        clockwise = self.style().standardIcon(QStyle.StandardPixmap.SP_BrowserReload)
        self.right_button.setIcon(clockwise)
        self.left_button.setIcon(QIcon(clockwise.pixmap(16, 16).transformed(QTransform().scale(-1, 1))))
        self.reset_button = QToolButton()
        self.horizontal_mirror_button = QToolButton()
        self.vertical_mirror_button = QToolButton()
        for button, horizontal in ((self.horizontal_mirror_button, True), (self.vertical_mirror_button, False)):
            button.setCheckable(True)
            button.setIcon(self._mirror_icon(horizontal))
        for button in (self.left_button, self.right_button, self.reset_button,
                       self.horizontal_mirror_button, self.vertical_mirror_button):
            button.setFixedWidth(24)
            button.setStyleSheet("QToolButton { padding: 2px; } QToolButton:checked { background: #bfdff2; border: 1px solid #1689c9; }")
        self.left_button.setAutoRepeat(True)
        self.right_button.setAutoRepeat(True)
        self.angle_spin = QDoubleSpinBox()
        self.angle_spin.setDecimals(1)
        self.angle_spin.setRange(-90.0, 90.0)
        self.angle_spin.setSingleStep(0.1)
        self.angle_spin.setSuffix("°")
        self.angle_spin.setKeyboardTracking(False)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        for widget in (self.left_button, self.angle_spin, self.right_button, self.reset_button,
                       self.horizontal_mirror_button, self.vertical_mirror_button):
            layout.addWidget(widget)
        self.left_button.clicked.connect(lambda: self.angle_spin.setValue(self.angle_spin.value() - 1.0))
        self.right_button.clicked.connect(lambda: self.angle_spin.setValue(self.angle_spin.value() + 1.0))
        self.reset_button.clicked.connect(lambda: self.angle_spin.setValue(0.0))
        self.angle_spin.valueChanged.connect(self._on_angle_changed)
        self.horizontal_mirror_button.toggled.connect(self._on_mirroring_changed)
        self.vertical_mirror_button.toggled.connect(self._on_mirroring_changed)
        i18n.language_changed.connect(self.retranslate)
        self.retranslate()
        self._update_buttons()

    def _mirror_icon(self, horizontal: bool) -> QIcon:
        pixmap = QPixmap(18, 18)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not horizontal:
            painter.translate(9, 9)
            painter.rotate(90)
            painter.translate(-9, -9)
        color = self.palette().buttonText().color()
        painter.setPen(QPen(color, 1, Qt.PenStyle.DotLine))
        painter.drawLine(9, 1, 9, 17)
        painter.setPen(QPen(color, 1))
        painter.setBrush(color)
        painter.drawPolygon(QPolygonF([QPointF(2, 3), QPointF(6, 3), QPointF(6, 15)]))
        painter.drawPolygon(QPolygonF([QPointF(16, 3), QPointF(12, 3), QPointF(12, 15)]))
        painter.end()
        return QIcon(pixmap)

    def retranslate(self, _language: str = "") -> None:
        self.angle_spin.setPrefix(tr("view.rotation_prefix"))
        self.reset_button.setText(tr("view.rotation_reset_label"))
        self.angle_spin.setAccessibleName(tr("view.rotation_angle"))
        self.angle_spin.setToolTip(tr("view.rotation_tooltip"))
        self.angle_spin.setFixedWidth(self.fontMetrics().horizontalAdvance("Angle -90.0°") + 30)
        for button, key in (
            (self.left_button, "view.rotate_left"),
            (self.right_button, "view.rotate_right"),
            (self.reset_button, "view.rotation_reset"),
        ):
            button.setToolTip(tr(key))
            button.setAccessibleName(tr(key))
        for button, name_key, tooltip_key in (
            (self.horizontal_mirror_button, "view.mirror_horizontal", "view.mirror_horizontal_tooltip"),
            (self.vertical_mirror_button, "view.mirror_vertical", "view.mirror_vertical_tooltip"),
        ):
            button.setAccessibleName(tr(name_key))
            button.setToolTip(tr(tooltip_key))

    def set_angle(self, angle: float) -> None:
        blocker = QSignalBlocker(self.angle_spin)
        self.angle_spin.setValue(angle)
        del blocker
        self._update_buttons()

    def _on_angle_changed(self, angle: float) -> None:
        self._update_buttons()
        self.rotation_changed.emit(angle)

    def set_mirrors(self, horizontal: bool, vertical: bool) -> None:
        horizontal_blocker = QSignalBlocker(self.horizontal_mirror_button)
        vertical_blocker = QSignalBlocker(self.vertical_mirror_button)
        self.horizontal_mirror_button.setChecked(horizontal)
        self.vertical_mirror_button.setChecked(vertical)
        del horizontal_blocker, vertical_blocker

    def _on_mirroring_changed(self, _checked: bool) -> None:
        self.mirroring_changed.emit(self.horizontal_mirror_button.isChecked(), self.vertical_mirror_button.isChecked())

    def _update_buttons(self) -> None:
        angle = self.angle_spin.value()
        self.left_button.setEnabled(angle > -90.0)
        self.right_button.setEnabled(angle < 90.0)
        self.reset_button.setEnabled(angle != 0.0)
