"""Desktop notifications about expired items and overdue loans.

The notifier shows an icon in the system tray (the menu bar on macOS) while
items need attention, and a notification once a day for each database: when
the database opens, and when the date changes while it is open.
"""

from __future__ import annotations

import datetime as dt
import hashlib
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QObject, QSettings, QTimer, Signal
from PySide6.QtGui import QAction, QGuiApplication, QIcon
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from ..alerts import Alerts, alert_message, collect_alerts
from ..model import Database
from . import theme

CHECK_INTERVAL_MS = 10 * 60 * 1000  # how often to look for a new day


def _settings_key(path: Path) -> str:
    return "notified/" + hashlib.sha1(str(path.resolve()).encode()).hexdigest()[:16]


class Notifier(QObject):
    """``db()`` and ``path()`` give the open database and its file.
    ``show_items`` is emitted when the user clicks the notification or the icon.
    ``status(text)`` also shows each notification in the window (the status
    bar), so it is not lost where the system does not show notifications."""

    show_items = Signal()
    open_preferences = Signal()

    def __init__(self, db: Callable[[], Database], path: Callable[[], Path | None],
                 status: Callable[[str], None], parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._db = db
        self._path = path
        self._status = status
        self.enabled = True
        self.warning_days = 30
        self.alerts = Alerts()
        self.last_message: tuple[str, str] | None = None  # for tests and the tooltip
        self._tray: QSystemTrayIcon | None = None
        self._day = dt.date.today()
        self._clock = QTimer(self)
        self._clock.setInterval(CHECK_INTERVAL_MS)
        self._clock.timeout.connect(self._tick)
        self._clock.start()
        self._soon = QTimer(self)  # joins many edits into one update of the icon
        self._soon.setSingleShot(True)
        self._soon.setInterval(400)
        self._soon.timeout.connect(self.update_icon)

    # --------------------------------------------------------------- settings
    def configure(self, enabled: bool, warning_days: int) -> None:
        self.enabled = enabled
        self.warning_days = warning_days
        self.update_icon()

    # ----------------------------------------------------------------- checks
    def today(self) -> dt.date:
        return dt.date.today()

    def _tick(self) -> None:
        if self.today() != self._day:
            self._day = self.today()
            self.check()

    def data_changed(self) -> None:
        self._soon.start()

    def update_icon(self) -> Alerts:
        """Collect the alerts again and show or hide the tray icon. No notification."""
        path = self._path()
        self.alerts = collect_alerts(self._db(), self.today()) \
            if self.enabled and path is not None else Alerts()
        if not self.alerts:
            if self._tray is not None:
                self._tray.hide()
            return self.alerts
        title, body = alert_message(self._db(), self.alerts, self.warning_days)
        tray = self._ensure_tray()
        if tray is not None:
            tray.setToolTip(f"{path.name}: {title}")
            tray.show()
        return self.alerts

    def check(self, force: bool = False) -> bool:
        """Notify if there is something to tell and no notification for this
        database was shown today (``force``: notify anyway). True if it did."""
        alerts = self.update_icon()
        path = self._path()
        if not alerts or path is None:
            return False
        qs = QSettings()
        today = self.today().isoformat()
        if not force and qs.value(_settings_key(path)) == today:
            return False
        qs.setValue(_settings_key(path), today)
        title, body = alert_message(self._db(), alerts, self.warning_days)
        title = f"{path.name}: {title}"
        self.last_message = (title, body)
        tray = self._tray
        if tray is not None and tray.isVisible() and QSystemTrayIcon.supportsMessages():
            tray.showMessage(title, body, QSystemTrayIcon.MessageIcon.Warning, 15000)
        self._status(f"{title}. {body}")
        return True

    # ------------------------------------------------------------------- tray
    def _ensure_tray(self) -> QSystemTrayIcon | None:
        if self._tray is not None:
            return self._tray
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return None
        icon = QGuiApplication.windowIcon()
        if icon.isNull():
            icon = theme.icon("calendar-clock")
        tray = QSystemTrayIcon(QIcon(icon), self)
        menu = QMenu()
        show = QAction("Show Expired and Expiring Items", menu)
        show.triggered.connect(self.show_items)
        prefs = QAction("Notification Settings…", menu)
        prefs.triggered.connect(self.open_preferences)
        menu.addAction(show)
        menu.addSeparator()
        menu.addAction(prefs)
        tray.setContextMenu(menu)
        self._menu = menu  # keep a reference: the tray does not own the menu
        tray.messageClicked.connect(self.show_items)
        tray.activated.connect(self._activated)
        self._tray = tray
        return tray

    def _activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger,
                      QSystemTrayIcon.ActivationReason.DoubleClick):
            self.show_items.emit()

    def shutdown(self) -> None:
        self._clock.stop()
        if self._tray is not None:
            self._tray.hide()
