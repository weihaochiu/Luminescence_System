"""PL editor, separate from the existing EL matrix form."""
from __future__ import annotations

from PySide6.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QGroupBox,
                              QLabel, QLineEdit, QScrollArea, QSpinBox, QVBoxLayout, QWidget)
from core.i18n import tr
from .recipe_dialog_pages import _double_spin


class PLRecipeDialogMixin:
    def _build_pl_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        self.pl_enabled_check = QCheckBox(tr("recipe.pl.enabled"))
        layout.addWidget(self.pl_enabled_check)
        self.pl_settings_widget = QWidget()
        contents = QVBoxLayout(self.pl_settings_widget)
        form = QFormLayout()
        self.pl_light_channel_combo = QComboBox()
        for channel in range(1, 5):
            self.pl_light_channel_combo.addItem(tr("recipe.pl.channel_label", channel=channel), channel)
        self.pl_light_intensity_spin = QSpinBox()
        self.pl_light_intensity_spin.setRange(0, 255)
        self.pl_light_intensity_spin.setValue(128)
        self.pl_light_wait_spin = _double_spin(0, 3600, 1, " s")
        self.pl_circuit_wait_spin = _double_spin(0, 3600, 1, " s")
        self.pl_voltage_protection_spin = _double_spin(0.000001, 210, 3, " V", 6)
        self.pl_current_compliance_spin = _double_spin(0.000001, 10000, 20, " mA", 6)
        for label, widget in (
            ("recipe.pl.light_channel", self.pl_light_channel_combo),
            ("recipe.pl.light_intensity", self.pl_light_intensity_spin),
            ("recipe.pl.light_wait", self.pl_light_wait_spin),
            ("recipe.pl.circuit_wait", self.pl_circuit_wait_spin),
            ("recipe.pl.voltage_protection", self.pl_voltage_protection_spin),
            ("smu.current_compliance", self.pl_current_compliance_spin),
        ):
            form.addRow(tr(label), widget)
        contents.addLayout(form)
        note = QLabel(tr("recipe.pl.note"))
        note.setWordWrap(True)
        contents.addWidget(note)
        self.pl_mode_controls = {}
        self._pl_summary_widgets = [self.pl_enabled_check, self.pl_light_channel_combo,
            self.pl_light_intensity_spin, self.pl_light_wait_spin, self.pl_circuit_wait_spin,
            self.pl_voltage_protection_spin, self.pl_current_compliance_spin]
        for mode in ("oc", "sc"):
            group = QGroupBox(tr(f"recipe.pl.{mode}"))
            group.setCheckable(True)
            group.setChecked(True)
            form = QFormLayout(group)
            gain_mode = QComboBox()
            gain_mode.addItem(tr("recipe.auto_gain"), "auto")
            gain_mode.addItem(tr("recipe.fixed_gain"), "fixed")
            gain = QSpinBox()
            gain.setRange(100, 65535)
            gain.setSuffix(" %")
            target = QComboBox()
            for value in (20, 30, 40, 50, 60, 70, 80):
                target.addItem(f"{value} %", value)
            target.setCurrentIndex(3)
            repeat = QSpinBox()
            repeat.setRange(1, 999)
            controls = {"group": group, "auto_gain_mode": gain_mode, "auto_gain_percent": gain,
                        "auto_target_percent": target,
                        "auto_max_exposure_ms": _double_spin(0.03, 15000, 15000, " ms"),
                        "auto_timeout_s": _double_spin(0.1, 3600, 120, " s"),
                        "auto_exposure_stops": QLineEdit("0"), "repeat": repeat,
                        "capture_timeout_s": _double_spin(0.1, 3600, 20, " s")}
            for label, field in (("camera.gain", "auto_gain_mode"), ("recipe.fixed_gain", "auto_gain_percent"),
                                 ("camera.auto_exposure_target", "auto_target_percent"),
                                 ("recipe.ae_max_exposure", "auto_max_exposure_ms"),
                                 ("recipe.ae_timeout", "auto_timeout_s"), ("recipe.ae_stops", "auto_exposure_stops"),
                                 ("recipe.captures_per_condition", "repeat"),
                                 ("measurement.capture_timeout", "capture_timeout_s")):
                form.addRow(tr(label), controls[field])
            self.pl_mode_controls[mode] = controls
            gain_mode.currentIndexChanged.connect(self._set_pl_mode_ui)
            group.toggled.connect(self._set_pl_mode_ui)
            self._pl_summary_widgets.extend(controls.values())
            contents.addWidget(group)
        layout.addWidget(self.pl_settings_widget)
        layout.addStretch()
        self.pl_enabled_check.toggled.connect(self.pl_settings_widget.setEnabled)
        self.pl_settings_widget.setEnabled(False)
        self._set_pl_mode_ui()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(page)
        return scroll

    def _set_pl_mode_ui(self, *_args) -> None:
        for controls in self.pl_mode_controls.values():
            controls["auto_gain_percent"].setEnabled(controls["auto_gain_mode"].currentData() == "fixed")

    def _write_pl_to_form(self, recipe) -> None:
        pl = recipe.pl
        self.pl_enabled_check.setChecked(pl.enabled)
        self.pl_settings_widget.setEnabled(pl.enabled)
        self._set_combo_data(self.pl_light_channel_combo, pl.light_channel)
        for widget, value in ((self.pl_light_intensity_spin, pl.light_intensity),
                              (self.pl_light_wait_spin, pl.light_stabilization_s),
                              (self.pl_circuit_wait_spin, pl.circuit_stabilization_s),
                              (self.pl_voltage_protection_spin, pl.voltage_protection_v),
                              (self.pl_current_compliance_spin, pl.current_compliance_ma)):
            widget.setValue(value)
        for mode, controls in self.pl_mode_controls.items():
            settings = getattr(pl, mode)
            controls["group"].setChecked(settings.enabled)
            for field, widget in controls.items():
                if field == "group":
                    continue
                value = getattr(settings, field)
                if isinstance(widget, QComboBox):
                    self._set_combo_data(widget, value)
                elif isinstance(widget, QLineEdit):
                    widget.setText(", ".join(f"{number:g}" for number in value))
                else:
                    widget.setValue(value)
        self._set_pl_mode_ui()

    def _read_pl_from_form(self, recipe) -> None:
        pl = recipe.pl
        pl.enabled = self.pl_enabled_check.isChecked()
        pl.light_channel = self.pl_light_channel_combo.currentData()
        pl.light_intensity = self.pl_light_intensity_spin.value()
        pl.light_stabilization_s = self.pl_light_wait_spin.value()
        pl.circuit_stabilization_s = self.pl_circuit_wait_spin.value()
        pl.voltage_protection_v = self.pl_voltage_protection_spin.value()
        pl.current_compliance_ma = self.pl_current_compliance_spin.value()
        for mode, controls in self.pl_mode_controls.items():
            settings = getattr(pl, mode)
            settings.enabled = controls["group"].isChecked()
            for field, widget in controls.items():
                if field == "group":
                    continue
                if isinstance(widget, QComboBox):
                    value = widget.currentData()
                elif isinstance(widget, QLineEdit):
                    from .recipe_dialog_logic import _parse_finite_numbers, _parse_inactive_finite_numbers
                    if pl.enabled and settings.enabled:
                        value = _parse_finite_numbers(widget.text(), float, field_name=tr("recipe.ae_stops"))
                    else:
                        value = _parse_inactive_finite_numbers(widget.text(), getattr(settings, field),
                                                               field_name=tr("recipe.ae_stops"))
                else:
                    value = widget.value()
                setattr(settings, field, value)
