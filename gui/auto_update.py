"""Read-only startup checks; this module never commands hardware or downloads code."""
from __future__ import annotations

import json
import logging
import math
from pathlib import Path
from queue import Empty, Queue
import re
from threading import Thread
import time

from PySide6.QtCore import QObject, QSettings, Qt, QTimer
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QTextBrowser, QVBoxLayout

from core.i18n import i18n, tr
from core.release_info import format_changes, validate_history, version_tuple
from core.software_update import UpdateOffer, check_latest
from . import __version__
from .software_update import operation_active

LOG = logging.getLogger(__name__)
INTERVAL_HOURS = 24
CHECK_TIMEOUT = 5


def update_settings(directory: Path) -> QSettings:
    return QSettings(str(directory / "update_check.ini"), QSettings.Format.IniFormat)


def _timestamp(settings: QSettings, key: str) -> float:
    try:
        value = float(settings.value(key, 0))
        return value if math.isfinite(value) and value >= 0 else 0
    except (ValueError, TypeError):
        return 0


def check_due(settings: QSettings, now: float) -> bool:
    if not settings.value("enabled", True, type=bool):
        return False
    last = _timestamp(settings, "last_check_utc")
    # Recover from a clock rollback instead of disabling checks indefinitely.
    return last == 0 or now < last or now - last >= INTERVAL_HOURS * 3600


def _check_in_background(results: Queue) -> None:
    # No Qt objects or window references cross the thread boundary. A stalled
    # DNS/socket cannot delay equipment shutdown or keep the process alive.
    try:
        results.put(check_latest(timeout=CHECK_TIMEOUT))
    except Exception:
        LOG.exception("Automatic update check failed (no operator action required)")
        results.put(None)


class AutoUpdateController(QObject):
    def __init__(self, window) -> None:
        super().__init__(window)
        self.window = window
        self.settings = update_settings(window.application_directory)
        self.offer: UpdateOffer | None = None
        self.results: Queue | None = None
        self.deadline = 0.0
        self.remind_at = 0.0
        self.notification = QDialog(window)
        self.notification.setObjectName("automaticUpdateNotification")
        self.notification.setModal(False)
        self.notification.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.notification.resize(640, 130)
        layout = QVBoxLayout(self.notification)
        self.label = QLabel()
        self.label.setTextFormat(Qt.TextFormat.PlainText)
        self.label.setWordWrap(True)
        layout.addWidget(self.label)
        row = QHBoxLayout()
        self.notes_button = QPushButton()
        self.update_button = QPushButton()
        self.later_button = QPushButton()
        for button in (self.notes_button, self.update_button, self.later_button):
            button.setAutoDefault(False)
            row.addWidget(button)
        layout.addLayout(row)
        self.notes = QTextBrowser()
        self.notes.setMaximumHeight(160)
        self.notes.hide()
        layout.addWidget(self.notes)
        self.notification.hide()
        # The title-bar close button and Escape defer the notice too, rather
        # than allowing the polling timer to reopen it a second later.
        self.notification.rejected.connect(self.remind_later)
        self.notes_button.clicked.connect(self.toggle_notes)
        self.update_button.clicked.connect(self.open_update)
        self.later_button.clicked.connect(self.remind_later)
        i18n.language_changed.connect(self.retranslate)
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.poll)
        self.retranslate()

    def start(self) -> None:
        try:
            self.settings.setValue("enabled", self.settings.value("enabled", True, type=bool))
            self.settings.setValue("interval_hours", INTERVAL_HOURS)
            self.remind_at = min(_timestamp(self.settings, "remind_after_utc"),
                                 time.time() + INTERVAL_HOURS * 3600)
            cached = self.settings.value("cached_offer", "")
            if cached:
                try:
                    payload = json.loads(cached)
                    sha = payload["sha"]
                    if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{40}", sha):
                        raise ValueError("Invalid cached SHA")
                    self.offer = UpdateOffer(sha, validate_history(payload))
                except Exception:
                    LOG.exception("Ignoring invalid automatic update cache")
                    self.settings.remove("cached_offer")
            if check_due(self.settings, time.time()):
                # Persist attempts too: outages/rate limits must not cause a
                # new API request on every restart.
                self.settings.setValue("last_check_utc", time.time())
                self.settings.sync()
                if self.settings.status() != QSettings.Status.NoError:
                    raise OSError("Cannot save automatic update check time")
                self.results = Queue(maxsize=1)
                self.deadline = time.monotonic() + 2 * CHECK_TIMEOUT + 2
                Thread(target=_check_in_background, args=(self.results,),
                       name="update-metadata", daemon=True).start()
            self.settings.sync()
            self.retranslate()
            self.timer.start()
        except Exception:
            LOG.exception("Automatic update check unavailable")

    def blocked(self) -> bool:
        try:
            return bool(not self.window.isVisible() or not self.window.isEnabled()
                        or self.window._close_in_progress
                        or self.window._pending_software_update is not None
                        or self.window.emergency_manager.is_active
                        or self.window.light_service.busy
                        or operation_active(self.window))
        except Exception:
            # Missing/unknown state never authorizes presentation or handoff.
            return True

    def poll(self) -> None:
        if self.results is not None:
            try:
                offer = self.results.get_nowait()
            except Empty:
                if time.monotonic() >= self.deadline:
                    LOG.warning("Automatic update check exceeded deadline; ignoring late result")
                    self.results = None
            else:
                self.results = None
                if offer is not None:
                    self.offer = offer
                    self.settings.setValue("cached_offer", json.dumps({
                        "schema_version": 1, "sha": offer.sha, "releases": offer.releases,
                    }, ensure_ascii=False))
                    self.settings.sync()
                    if self.settings.status() != QSettings.Status.NoError:
                        LOG.warning("Cannot persist automatic update metadata")
                    LOG.info("Automatic update check: installed=%s latest=%s", __version__, offer.version)
                    self.retranslate()
        visible = bool(self.offer and version_tuple(self.offer.version) > version_tuple(__version__)
                       and self.settings.value("enabled", True, type=bool)
                       and time.time() >= self.remind_at and not self.blocked())
        self.notification.setVisible(visible)

    def retranslate(self, _language: str = "") -> None:
        self.notification.setWindowTitle(tr("update.title"))
        self.notes_button.setText(tr("update.auto.notes"))
        self.update_button.setText(tr("update.auto.open"))
        self.later_button.setText(tr("update.auto.later"))
        if self.offer:
            self.label.setText(tr("update.auto.available", latest=self.offer.version, current=__version__))
            self.notes.setPlainText(format_changes(self.offer.releases, i18n.language.value, after=__version__))

    def toggle_notes(self) -> None:
        if not self.blocked():
            self.notes.setVisible(self.notes.isHidden())

    def open_update(self) -> None:
        if self.blocked():
            self.notification.hide()
            return
        # Recheck through the existing operator flow. Cached metadata never
        # authorizes installation, restart, or a download of executable files.
        self.remind_later()
        self.window.check_software_updates()

    def remind_later(self) -> None:
        self.remind_at = time.time() + INTERVAL_HOURS * 3600
        self.settings.setValue("remind_after_utc", self.remind_at)
        self.settings.sync()
        self.notes.hide()
        self.notification.hide()


def start_auto_update(window) -> None:
    try:
        window.auto_update = AutoUpdateController(window)
        window.auto_update.start()
    except Exception:
        LOG.exception("Cannot initialize automatic update notification")
