"""Operator wiring selection shared by Recipe and Manual output workers."""
from __future__ import annotations

from dataclasses import dataclass, field
from threading import Event
from typing import Callable

from PySide6.QtCore import QObject, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QDialog, QDialogButtonBox, QGridLayout, QGroupBox, QLabel,
    QRadioButton, QVBoxLayout, QWidget,
)

from core.i18n import tr
from .polarity_measurement import PolarityMeasurementResult, WiringSelection


@dataclass(frozen=True)
class WiringChoice:
    key: str
    structure: str
    red_layer: str
    factor: int

    @property
    def black_layer(self) -> str:
        return "P" if self.red_layer == "N" else "N"


WIRING_CHOICES = (
    WiringChoice("nip_red_n", "N-I-P", "N", -1),
    WiringChoice("nip_red_p", "N-I-P", "P", 1),
    WiringChoice("pin_red_n", "P-I-N", "N", -1),
    WiringChoice("pin_red_p", "P-I-N", "P", 1),
)


@dataclass(frozen=True)
class WiringGroup:
    key: str
    diagram_indices: tuple[int, int]

    @property
    def red_layer(self) -> str:
        return WIRING_CHOICES[self.diagram_indices[0]].red_layer

    @property
    def black_layer(self) -> str:
        return WIRING_CHOICES[self.diagram_indices[0]].black_layer

    @property
    def factor(self) -> int:
        return WIRING_CHOICES[self.diagram_indices[0]].factor


WIRING_GROUPS = (WiringGroup("red_n", (0, 2)), WiringGroup("red_p", (1, 3)))


@dataclass
class WiringRequest:
    result: PolarityMeasurementResult
    channel: str
    done: Event = field(default_factory=Event)
    cancelled: Event = field(default_factory=Event)
    choice: WiringSelection | None = None


class WiringDiagram(QWidget):
    """Resolution-independent drawings keep contacts and labels exact."""

    def __init__(self, choice: WiringChoice, parent: QWidget | None = None):
        super().__init__(parent)
        self.choice = choice
        self.setMinimumSize(300, 140)
        self.setAccessibleName(f"{choice.structure}: {tr('polarity.wiring.connections', red=choice.red_layer, black=choice.black_layer)}")

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.scale(self.width() / 340, self.height() / 150)
        painter.fillRect(0, 0, 340, 150, QColor("#ffffff"))
        painter.setFont(QFont("Arial", 17, QFont.Weight.Bold))
        colors = {"N": "#9bd5f5", "I": "#eeeeee", "P": "#ffd29b"}
        for index, layer in enumerate(self.choice.structure.split("-")):
            y = 12 + index * 42
            painter.setPen(QPen(QColor("#202020"), 2))
            painter.setBrush(QColor(colors[layer]))
            painter.drawRect(18, y, 125, 42)
            painter.drawText(18, y, 125, 42, Qt.AlignmentFlag.AlignCenter, layer)
            if layer == "I":
                continue
            red = layer == self.choice.red_layer
            painter.setPen(QPen(QColor("#dc2626" if red else "#171717"), 5))
            painter.drawLine(145, y + 21, 245, y + 21)
            painter.setBrush(QColor("#ffffff"))
            painter.drawEllipse(241, y + 16, 10, 10)
            painter.setFont(QFont("Arial", 11))
            painter.drawText(258, y, 80, 42, Qt.AlignmentFlag.AlignVCenter,
                             tr("polarity.wiring.red" if red else "polarity.wiring.black"))
            painter.setFont(QFont("Arial", 17, QFont.Weight.Bold))
        painter.end()


class PolarityWiringDialog(QDialog):
    def __init__(self, request: WiringRequest, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle(tr("polarity.wiring.title"))
        self.setMinimumWidth(720)
        layout = QVBoxLayout(self)
        key, args = request.result.failure_translation()
        for text in (tr("polarity.wiring.channel", channel=request.channel),
                     tr(key, **args), tr("polarity.wiring.instructions")):
            label = QLabel(text)
            label.setWordWrap(True)
            layout.addWidget(label)
        grid = QGridLayout()
        self.choices = QButtonGroup(self)
        self.choices.setExclusive(True)
        for index, group in enumerate(WIRING_GROUPS):
            card = QGroupBox()
            card_layout = QVBoxLayout(card)
            radio = QRadioButton(tr(f"polarity.wiring.group_{group.key}"))
            if request.result.wiring_conflicts(group.factor):
                radio.setEnabled(False)
                warning = QLabel(tr("polarity.error.wiring_conflict",
                                    voc=request.result.voc_v.representative,
                                    jsc=request.result.jsc_ma_cm2.representative))
                warning.setWordWrap(True)
                card_layout.addWidget(warning)
            self.choices.addButton(radio, index)
            card_layout.addWidget(radio)
            for diagram_index in group.diagram_indices:
                choice = WIRING_CHOICES[diagram_index]
                card_layout.addWidget(QLabel(tr("polarity.wiring.diagram_label",
                                               number=diagram_index + 1, structure=choice.structure)))
                card_layout.addWidget(WiringDiagram(choice))
            grid.addWidget(card, 0, index)
        layout.addLayout(grid)
        self.scopes = QButtonGroup(self)
        for index, key in enumerate(("channel", "measurement")):
            radio = QRadioButton(tr(f"polarity.wiring.scope_{key}"))
            if index == 1 and not request.result.wiring_measurement_scope_allowed:
                radio.setEnabled(False)
                radio.setVisible(False)
            self.scopes.addButton(radio, index)
            layout.addWidget(radio)
        self.scopes.button(0).setChecked(True)
        scope_note = QLabel(tr("polarity.wiring.scope_note" if request.result.wiring_measurement_scope_allowed
                               else "polarity.wiring.manual_scope_note"))
        scope_note.setWordWrap(True)
        layout.addWidget(scope_note)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText(tr("polarity.wiring.continue"))
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("polarity.wiring.cancel"))
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(False)
        self.choices.idToggled.connect(lambda _id, checked: self.buttons.button(
            QDialogButtonBox.StandardButton.Ok).setEnabled(checked or self.choices.checkedId() >= 0))
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        # Word-wrapped translations need more height than minimumSizeHint;
        # otherwise Qt's initial screen-size cap can clip the lower diagrams.
        self.setMinimumHeight(layout.totalHeightForWidth(self.minimumWidth()))

    @property
    def selected_wiring(self) -> str | None:
        index = self.choices.checkedId()
        return WIRING_GROUPS[index].key if index >= 0 else None

    @property
    def selected_selection(self) -> WiringSelection | None:
        wiring = self.selected_wiring
        return WiringSelection(wiring, "MEASUREMENT" if self.scopes.checkedId() == 1
                               else "CHANNEL") if wiring is not None else None


class PolarityWiringBridge(QObject):
    requested = Signal(object)

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.dialogs: set[PolarityWiringDialog] = set()
        self.requested.connect(self._show, Qt.ConnectionType.QueuedConnection)

    def select(self, result: PolarityMeasurementResult, channel: str,
               check_cancel: Callable[[], None]) -> WiringSelection | None:
        request = WiringRequest(result, channel)
        check_cancel()
        self.requested.emit(request)
        try:
            while not request.done.wait(0.05):
                check_cancel()
            check_cancel()
            return request.choice
        finally:
            request.cancelled.set()

    @Slot(object)
    def _show(self, request: WiringRequest) -> None:
        if request.cancelled.is_set():
            return
        dialog = PolarityWiringDialog(request, QApplication.activeModalWidget() or self.parent())
        self.dialogs.add(dialog)
        timer = QTimer(dialog)
        timer.setInterval(50)
        timer.timeout.connect(lambda: dialog.reject() if request.cancelled.is_set() else None)

        def finished(code: int) -> None:
            timer.stop()
            if code == QDialog.DialogCode.Accepted and not request.cancelled.is_set():
                request.choice = dialog.selected_selection
            request.done.set()
            self.dialogs.discard(dialog)
            dialog.deleteLater()

        dialog.finished.connect(finished)
        dialog.destroyed.connect(lambda: request.done.set())
        timer.start()
        # Keep Stop / Emergency controls available while awaiting the operator.
        dialog.setWindowModality(Qt.WindowModality.NonModal)
        dialog.show()
        dialog.raise_()
