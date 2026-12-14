from __future__ import annotations

"""Local log snapshots and a background ZIP export action for Settings."""

from datetime import datetime
import json
import logging
import os
from pathlib import Path
from tempfile import TemporaryDirectory, mkstemp
import zipfile

from PySide6.QtCore import QObject, QRunnable, QStandardPaths, QThreadPool, Signal, Slot
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QFileDialog, QMainWindow, QMessageBox

from core.export_redaction import sanitize_export_text
from core.i18n import i18n, tr
from core.error_report_bundle import collect_logs


LOG = logging.getLogger(__name__)


class NoLogsError(RuntimeError):
    """There are no log files to export yet."""


def create_log_zip(log_directory: Path, destination: Path) -> int:
    """Snapshot logs, then atomically publish a ZIP without modifying originals.

    Export only bounded, redacted .log tails (including numbered rotations).
    Handler locks are used only for flushing; concurrent rotation is tolerated.
    Existing ZIP exports and links outside the log directory are excluded.
    """

    source = log_directory.resolve()
    destination = destination.resolve()
    if destination.suffix.lower() != ".zip":
        raise ValueError("The log archive must have a .zip extension")
    files, inventory = collect_logs(source, only_logs=True)
    if not files:
        raise NoLogsError()
    archive_path = None
    try:
        with TemporaryDirectory(prefix="luminescence-log-snapshot-") as temporary:
            snapshot = Path(temporary)
            for name, content in files.items():
                target = snapshot / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8", newline="")
            descriptor, name = mkstemp(prefix=".luminescence-logs-", suffix=".zip", dir=destination.parent)
            os.close(descriptor)
            archive_path = Path(name)
            with zipfile.ZipFile(archive_path, "w", zipfile.ZIP_DEFLATED, strict_timestamps=False) as archive:
                for name in files:
                    archive.write(snapshot / name, name)
                archive.writestr("export_inventory.json", json.dumps([{key: sanitize_export_text(value) if isinstance(value, str) else value for key, value in entry.items()} for entry in inventory], ensure_ascii=False, indent=2))
            os.replace(archive_path, destination)
            return len(files)
    finally:
        if archive_path is not None:
            archive_path.unlink(missing_ok=True)


class _ExportSignals(QObject):
    completed = Signal(str, int)
    failed = Signal(str, bool)


class _ExportTask(QRunnable):
    def __init__(self, source: Path, destination: Path) -> None:
        super().__init__()
        self.source = source
        self.destination = destination
        self.signals = _ExportSignals()

    def run(self) -> None:
        try:
            count = create_log_zip(self.source, self.destination)
        except NoLogsError:
            self.signals.failed.emit("", True)
        except Exception as exc:
            LOG.exception("Log ZIP export failed")
            self.signals.failed.emit(str(exc), False)
        else:
            self.signals.completed.emit(str(self.destination), count)


class LogExportController(QObject):
    def __init__(self, window: QMainWindow, log_directory: Path) -> None:
        super().__init__(window)
        self.window = window
        self.log_directory = log_directory
        self._task: _ExportTask | None = None
        self.action = QAction(window)
        self.action.triggered.connect(self.choose_destination)
        window.settings_menu.addSeparator()
        window.settings_menu.addAction(self.action)
        i18n.language_changed.connect(self._retranslate)
        self._retranslate()

    @Slot()
    def _retranslate(self) -> None:
        self.action.setText(tr("logs.export_busy" if self._task else "logs.export"))
        self.action.setToolTip(tr("logs.export_tooltip"))

    @Slot()
    def choose_destination(self) -> None:
        if self._task is not None:
            return
        default_directory = QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.DocumentsLocation,
        ) or str(Path.home())
        directory = str(self.window.settings.value("logs/export_directory", default_directory))
        filename = f"luminescence_logs_{datetime.now():%Y%m%d_%H%M%S}.zip"
        selected, _filter = QFileDialog.getSaveFileName(
            self.window, tr("logs.export"), str(Path(directory) / filename),
            tr("logs.zip_filter"),
        )
        if not selected:
            return
        destination = Path(selected)
        if destination.suffix.lower() != ".zip":
            destination = destination.with_name(destination.name + ".zip")
            # The native save dialog checked the name without the added suffix.
            if destination.exists() and QMessageBox.question(
                self.window, tr("logs.export"),
                tr("logs.confirm_replace", path=str(destination)),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            ) != QMessageBox.StandardButton.Yes:
                return
        self.window.settings.setValue("logs/export_directory", str(destination.parent))
        task = _ExportTask(self.log_directory, destination)
        task.signals.completed.connect(self._completed)
        task.signals.failed.connect(self._failed)
        self._task = task
        self.action.setEnabled(False)
        self._retranslate()
        self.window.status_message.setText(tr("logs.export_busy"))
        QThreadPool.globalInstance().start(task)

    def _finish(self) -> bool:
        self._task = None
        self.action.setEnabled(True)
        self._retranslate()
        # Do not reopen message boxes while the main window is shutting down.
        return not getattr(self.window, "_close_in_progress", False)

    @Slot(str, int)
    def _completed(self, path: str, count: int) -> None:
        if self._finish():
            message = tr("logs.export_complete", path=path, count=count)
            message += "\n" + tr("logs.export_inventory")
            self.window.status_message.setText(message)
            QMessageBox.information(self.window, tr("logs.export"), message)

    @Slot(str, bool)
    def _failed(self, detail: str, empty: bool) -> None:
        if self._finish():
            message = tr("logs.no_logs") if empty else tr("logs.export_failed", detail=detail)
            self.window.status_message.setText(message)
            QMessageBox.warning(self.window, tr("logs.export"), message)
