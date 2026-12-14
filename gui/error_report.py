"""Local error capture and provider-independent email preparation, without login APIs."""
from __future__ import annotations

from collections import OrderedDict
from datetime import datetime
import logging
from pathlib import Path
import subprocess
import zipfile

from PySide6.QtCore import QBuffer, QIODevice, QMimeData, QObject, QRunnable, QThreadPool, QTimer, Qt, QUrl, Signal, Slot
from PySide6.QtGui import QAction, QDesktopServices, QImage, QPixmap
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QDialog, QDialogButtonBox, QFormLayout,
    QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton,
    QSizePolicy, QVBoxLayout,
)

from core.error_context import sanitize_text
from core.error_report_bundle import (
    RecentLogBuffer, create_error_bundle, mailto_url, save_email_draft, save_email_text, prune_report_bundles,
)
from core.error_reporter import ErrorEvent, format_diagnostics
from core.i18n import i18n, tr
from core.release_info import ROOT
from core.software_update import installed_sha
from . import __version__

LOG = logging.getLogger(__name__)
DEFAULT_REPORT_RECIPIENT = "Weihao.chiu@gmail.com"
MAX_CAPTURE_COUNT = 20
MAX_CAPTURE_BYTES = 32 * 1024 * 1024


class _Signals(QObject):
    completed = Signal(object)
    failed = Signal(str)


class _Task(QRunnable):
    def __init__(self, function) -> None:
        super().__init__()
        self.function = function
        self.signals = _Signals()

    def run(self) -> None:
        try:
            result = self.function()
        except Exception as exc:
            LOG.exception("Local error report preparation failed")
            self.signals.failed.emit(sanitize_text(exc))
        else:
            self.signals.completed.emit(result)


class ErrorReportController(QObject):
    def __init__(self, window, log_directory: Path, report_directory: Path) -> None:
        super().__init__(window)
        self.window = window
        self.logs = log_directory
        self.directory = report_directory
        self.snapshots: OrderedDict[str, dict] = OrderedDict()
        self.dialogs: dict[str, ErrorReportDialog] = {}
        self.log_buffer = RecentLogBuffer()
        logger = logging.getLogger()
        logger.addHandler(self.log_buffer)
        handler = self.log_buffer
        window.destroyed.connect(lambda *_: logger.removeHandler(handler))
        window.error_reporter.reported.connect(self.capture)
        self.action = QAction(window)
        self.action.triggered.connect(self.open_latest)
        window.settings_menu.addAction(self.action)
        i18n.language_changed.connect(self.retranslate)
        self.retranslate()

    @Slot()
    def retranslate(self, *_args) -> None:
        self.action.setText(tr("error_report.open_latest"))

    def _record(self, event: ErrorEvent) -> dict:
        return {
            "event": event, "image": QImage(), "recent_log": self.log_buffer.snapshot(),
            "diagnostics": sanitize_text(format_diagnostics(event)),
            "payload": {
                "schema_version": 1, "event_id": event.event_id, "error_code": event.code,
                "requested_error_code": event.requested_code,
                "error_timestamp": event.context.timestamp, "severity": event.severity.value,
                "app_version": __version__, "message": sanitize_text(event.message),
                "context": event.context.as_dict(), "screenshot_status": "not_captured_or_evicted",
            },
        }

    @Slot(object)
    def capture(self, event: ErrorEvent) -> None:
        # AutoConnection marshals worker-thread reports to the GUI thread. Never
        # touch instruments or take another screenshot when the user reports later.
        try:
            record = self._record(event)
            if self.window.isVisible() and not getattr(self.window, "_close_in_progress", False):
                active = QApplication.activeWindow()
                source = active if active is not None and (active is self.window or self.window.isAncestorOf(active)) else self.window
                image = source.grab().toImage()
                if not image.isNull():
                    image = image.scaled(1600, 1000, Qt.AspectRatioMode.KeepAspectRatio,
                                         Qt.TransformationMode.SmoothTransformation)
                    record["image"] = image
                    record["payload"].update({
                        "screenshot_status": "captured",
                        "screenshot_captured_at": datetime.now().astimezone().isoformat(timespec="milliseconds"),
                        "screenshot_scope": "application_window",
                    })
            self.snapshots[event.event_id] = record
            while len(self.snapshots) > MAX_CAPTURE_COUNT:
                self.snapshots.popitem(last=False)
            total = sum(item["image"].sizeInBytes() for item in self.snapshots.values())
            for item in self.snapshots.values():
                if total <= MAX_CAPTURE_BYTES:
                    break
                total -= item["image"].sizeInBytes()
                item["image"] = QImage()
                item["payload"]["screenshot_status"] = "evicted_memory_limit"
        except Exception:
            # Diagnostic capture must never prevent error presentation or safety.
            LOG.exception("Error-time diagnostic capture unavailable")

    def open_latest(self) -> None:
        history = self.window.error_reporter.history()
        if history:
            self.open_report(history[-1])
        else:
            QMessageBox.information(self.window, tr("error_report.title"), tr("error_report.no_errors"))

    def open_report(self, event: ErrorEvent) -> None:
        dialog = self.dialogs.get(event.event_id)
        if dialog is None:
            record = self.snapshots.get(event.event_id)
            if record is None:
                record = self._record(event)
                record["recent_log"] = "[Error-time log snapshot no longer retained]\n"
            # An open report owns its snapshot. Later cache eviction must not
            # change the screenshot after the user reviewed the preview.
            record = dict(record, image=QImage(record["image"]), payload=dict(record["payload"]))
            dialog = ErrorReportDialog(self, record)
            self.dialogs[event.event_id] = dialog
            dialog.finished.connect(lambda _result, key=event.event_id: self.dialogs.pop(key, None))
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()


class ErrorReportDialog(QDialog):
    def __init__(self, controller: ErrorReportController, record: dict) -> None:
        super().__init__(controller.window)
        self.controller = controller
        self.record = record
        self.attachment: Path | None = None
        self.task: _Task | None = None
        self._closed = False
        self.setObjectName("errorReportDialog")
        self.resize(800, 700)
        saved_recipient = str(controller.window.settings.value("error_report/recipient", "") or "").strip()
        self.recipient = QLineEdit(saved_recipient or DEFAULT_REPORT_RECIPIENT)
        event = record["event"]
        self.subject = QLineEdit(tr("error_report.subject_template", code=event.code, version=__version__, timestamp=event.context.timestamp))
        self.body = QPlainTextEdit(tr("error_report.body_template", code=event.code,
            timestamp=event.context.timestamp, event_id=event.event_id, version=__version__,
            diagnostics=record["diagnostics"], filename=f"{event.code}.zip"))
        self.instructions = QLabel()
        self.instructions.setWordWrap(True)
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        image = record["image"]
        if not image.isNull():
            self.preview.setPixmap(QPixmap.fromImage(image).scaled(640, 200,
                Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        self.include_screenshot = QCheckBox()
        self.include_screenshot.setChecked(not image.isNull())
        self.include_screenshot.setEnabled(not image.isNull())
        self.prepare = QPushButton()
        self.prepare.clicked.connect(self.prepare_bundle)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.path_label = QLabel()
        self.path_label.setWordWrap(True)
        self.path_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.path_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.form = QFormLayout()
        self.form.addRow(QLabel(), self.recipient)
        self.form.addRow(QLabel(), self.subject)
        self.form.addRow(QLabel(), self.body)
        self.buttons: dict[str, QPushButton] = {}
        copy_row = QHBoxLayout()
        open_row = QHBoxLayout()
        callbacks = {
            "copy_recipient": lambda: self.copy_text(self.recipient.text()),
            "copy_subject": lambda: self.copy_text(self.subject.text()),
            "copy_body": lambda: self.copy_text(self.body.toPlainText()),
            "copy_attachment": self.copy_attachment,
            "open_folder": self.open_folder,
            "open_mail": self.open_mail,
            "open_eml": self.open_eml,
        }
        for key, callback in callbacks.items():
            button = QPushButton()
            button.setObjectName(key)
            button.clicked.connect(callback)
            self.buttons[key] = button
            (copy_row if key.startswith("copy_") else open_row).addWidget(button)
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(self.close)
        layout = QVBoxLayout(self)
        layout.addWidget(self.instructions)
        layout.addLayout(self.form)
        layout.addWidget(self.preview)
        layout.addWidget(self.include_screenshot)
        layout.addWidget(self.prepare)
        layout.addWidget(self.path_label)
        layout.addLayout(copy_row)
        layout.addLayout(open_row)
        layout.addWidget(self.status)
        layout.addWidget(close)
        self.close_buttons = close
        self.recipient.editingFinished.connect(self.save_text)
        self.subject.editingFinished.connect(self.save_text)
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(500)
        self._save_timer.timeout.connect(self.save_text)
        self.body.textChanged.connect(lambda: self._save_timer.start())
        self.finished.connect(lambda _result: self.save_text())
        self.finished.connect(self._finished)
        # Changes to the screenshot choice require rebuilding the ZIP; do not
        # silently leave an excluded screenshot in an earlier prepared attachment.
        self.include_screenshot.toggled.connect(self.invalidate_bundle)
        i18n.language_changed.connect(self.retranslate)
        self.retranslate()
        self.set_ready(False)

    def retranslate(self, *_args) -> None:
        self.setWindowTitle(tr("error_report.title"))
        self.instructions.setText(tr("error_report.instructions"))
        self.recipient.setPlaceholderText(tr("error_report.recipient_placeholder"))
        for row, key in enumerate(("recipient", "subject", "body")):
            self.form.labelForField((self.recipient, self.subject, self.body)[row]).setText(tr("error_report." + key))
        self.include_screenshot.setText(tr("error_report.include_screenshot"))
        self.prepare.setText(tr("error_report.preparing" if self.task else "error_report.prepare"))
        for key, button in self.buttons.items():
            button.setText(tr("error_report." + key))
        self.close_buttons.button(QDialogButtonBox.StandardButton.Close).setText(tr("common.close"))
        if self.record["image"].isNull():
            self.preview.setText(tr("error_report.screenshot_missing"))

    def set_ready(self, ready: bool) -> None:
        for key in ("copy_attachment", "open_folder", "open_mail", "open_eml"):
            self.buttons[key].setEnabled(ready)
        self.prepare.setEnabled(self.task is None)
        self.include_screenshot.setEnabled(self.task is None and not self.record["image"].isNull())

    def invalidate_bundle(self) -> None:
        self._remove_bundle(self.attachment)
        self.attachment = None
        self.path_label.clear()
        self.set_ready(False)

    def prepare_bundle(self) -> None:
        if self.task is not None:
            return
        image = QImage(self.record["image"]) if self.include_screenshot.isChecked() else QImage()
        payload = dict(self.record["payload"])
        if not self.include_screenshot.isChecked() and payload["screenshot_status"] == "captured":
            payload["screenshot_status"] = "excluded_by_user"
        controller, record = self.controller, self.record

        def work():
            png = None
            if not image.isNull():
                buffer = QBuffer()
                buffer.open(QIODevice.OpenModeFlag.WriteOnly)
                if not image.save(buffer, "PNG"):
                    raise OSError("Unable to encode the error screenshot")
                png = bytes(buffer.data())
            payload["installation_commit"] = installed_sha(ROOT)
            payload["git_checkout"] = (ROOT / ".git").exists()
            if payload["git_checkout"]:
                try:
                    result = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True,
                        text=True, timeout=5, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                    payload["installation_commit"] = result.stdout.strip() if result.returncode == 0 else None
                    status = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, capture_output=True,
                        text=True, timeout=5, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                    payload["working_tree_modified"] = bool(status.stdout.strip()) if status.returncode == 0 else None
                except (OSError, subprocess.TimeoutExpired):
                    payload["git_status"] = "unavailable"
            return create_error_bundle(controller.directory, payload, record["diagnostics"],
                                       record["recent_log"], png, controller.logs)

        self.task = _Task(work)
        self.task.signals.completed.connect(self.bundle_ready)
        self.task.signals.failed.connect(self.failed)
        self.set_ready(False)
        self.retranslate()
        self.status.setText(tr("error_report.preparing"))
        QThreadPool.globalInstance().start(self.task)

    @Slot(object)
    def bundle_ready(self, attachment: Path) -> None:
        self.task = None
        if self._closed:
            self._remove_bundle(attachment)
            self.deleteLater()
            return
        try:
            with zipfile.ZipFile(attachment) as archive:
                contents = "\n".join(archive.namelist())
                if archive.testzip() is not None:
                    raise zipfile.BadZipFile("Report archive failed CRC verification")
        except (OSError, zipfile.BadZipFile, RuntimeError) as exc:
            LOG.exception("Invalid generated report archive: %s", attachment)
            self.failed(sanitize_text(exc))
            return
        self._remove_bundle(self.attachment)
        self.attachment = attachment
        try:
            prune_report_bundles(self.controller.directory, {
                dialog.attachment for dialog in self.controller.dialogs.values()
                if dialog.attachment is not None
            } | {attachment})
        except OSError:
            LOG.exception("Unable to prune older generated reports")
        self.path_label.setText(str(attachment) + "\n" + contents)
        self.set_ready(True)
        self.retranslate()
        if self.save_text():
            self.status.setText(tr("error_report.ready"))

    @Slot(str)
    def failed(self, detail: str) -> None:
        self.task = None
        if self._closed:
            self.deleteLater()
            return
        self.set_ready(self.attachment is not None)
        self.retranslate()
        self.status.setText(tr("error_report.failed", detail=detail))

    def save_text(self) -> bool:
        if self.attachment is None:
            return False
        try:
            save_email_text(self.attachment.parent, self.recipient.text(), self.subject.text(), self.body.toPlainText())
            self.controller.window.settings.setValue("error_report/recipient", self.recipient.text().strip())
            return True
        except (OSError, ValueError) as exc:
            self.status.setText(tr("error_report.failed", detail=sanitize_text(exc)))
            return False

    def copy_text(self, value: str) -> None:
        QApplication.clipboard().setText(value)
        self.save_text()
        self.status.setText(tr("error_report.text_copied"))

    def copy_attachment(self) -> None:
        if self.attachment is None or not self.attachment.is_file():
            self.status.setText(tr("error_report.attachment_missing"))
            return
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(self.attachment))])
        QApplication.clipboard().setMimeData(mime)
        self.status.setText(tr("error_report.attachment_copied"))

    def open_folder(self) -> None:
        if self.attachment is not None and not QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.attachment.parent))):
            self.status.setText(tr("error_report.open_failed"))

    def open_mail(self) -> None:
        if not self.save_text():
            return
        if not self.recipient.text().strip():
            self.status.setText(tr("error_report.recipient_required"))
            self.recipient.setFocus()
            return
        url = QUrl(mailto_url(self.recipient.text(), self.subject.text(), self.body.toPlainText()))
        if QDesktopServices.openUrl(url):
            self.status.setText(tr("error_report.mail_opened"))
        else:
            self.status.setText(tr("error_report.open_failed"))

    def open_eml(self) -> None:
        if self.task is not None or not self.save_text():
            return
        attachment = self.attachment
        recipient, subject, body = self.recipient.text(), self.subject.text(), self.body.toPlainText()
        self.task = _Task(lambda: save_email_draft(attachment, recipient, subject, body))
        self.task.signals.completed.connect(self.eml_ready)
        self.task.signals.failed.connect(self.failed)
        self.set_ready(False)
        self.retranslate()
        self.status.setText(tr("error_report.preparing"))
        QThreadPool.globalInstance().start(self.task)

    @Slot(object)
    def eml_ready(self, path: Path) -> None:
        self.task = None
        if self._closed:
            self.deleteLater()
            return
        self.set_ready(True)
        self.retranslate()
        # Do not launch another application after the user closed the dialog.
        if self.isVisible():
            if QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
                self.status.setText(tr("error_report.eml_opened"))
            else:
                self.status.setText(tr("error_report.open_failed"))

    def closeEvent(self, event) -> None:
        self.save_text()
        super().closeEvent(event)

    def _finished(self, _result: int) -> None:
        self._closed = True
        self._save_timer.stop()
        if self.task is None:
            self.deleteLater()

    def _remove_bundle(self, attachment: Path | None) -> None:
        if attachment is None:
            return
        root = self.controller.directory.resolve()
        folder = attachment.parent.resolve()
        if folder.parent != root or attachment.name != self.record["event"].code + ".zip":
            LOG.error("Refusing to remove report outside its owned directory")
            return
        for name in (attachment.name, "email.eml", "email.txt"):
            path = folder / name
            if path.is_symlink() or path.resolve().parent != folder:
                continue
            try:
                path.unlink(missing_ok=True)
            except OSError:
                LOG.exception("Unable to remove superseded error report %s", path)
        try:
            folder.rmdir()  # Only remove an empty directory, never unrelated files.
        except OSError:
            pass
