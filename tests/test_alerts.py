"""Notifications about expired items and overdue loans."""

import datetime as dt
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from assetmgr.alerts import Alerts, alert_message, collect_alerts
from assetmgr.loans import loan_columns, loan_values
from assetmgr.model import Database

TODAY = dt.date(2026, 12, 15)


def _db():
    db = Database()
    for c in loan_columns():
        db.add_column(c)
    a = db.add_item(values={"description": "RHEL", "expiration": "2026-12-01"}).uid
    b = db.add_item(values={"description": "MATLAB", "expiration": "2026-12-20"}).uid
    c = db.add_item(values={"description": "Laptop", "expiration": "2030-01-01",
                            **loan_values("Dana", dt.date(2026, 12, 10), TODAY)}).uid
    d = db.add_item(values={"description": "Old", "expiration": "2020-01-01"}).uid
    db.items[d].hidden = True                                  # hidden: not counted
    e = db.add_item(values={"description": "Scope",            # due later: not overdue
                            **loan_values("Kim", dt.date(2026, 12, 18), TODAY)}).uid
    return db, a, b, c, d, e


def test_collect_and_message():
    db, a, b, c, d, e = _db()
    al = collect_alerts(db, TODAY)
    assert (al.expired, al.soon, al.overdue) == ([a], [b], [c])
    assert al and not Alerts()
    title, body = alert_message(db, al, 30)
    assert title == "1 expired, 1 overdue loan, 1 expiring within 30 days"
    assert body == "Expired: RHEL. Overdue: Laptop (Dana). Expiring: MATLAB."


def test_message_lists_at_most_three_names():
    db = Database()
    uids = [db.add_item(values={"description": f"L{i}", "expiration": "2026-01-01"}).uid
            for i in range(5)]
    al = collect_alerts(db, TODAY)
    assert al.expired == uids
    assert alert_message(db, al, 30)[1] == "Expired: L0, L1, L2 and 2 more."


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope,
                      str(tmp_path_factory.mktemp("alert-settings")))
    a = QApplication.instance() or QApplication([])
    a.setOrganizationName("AssetMgrTest")
    a.setApplicationName("AssetMgrTest")
    return a


def test_window_notifies_once_a_day(app, tmp_path, monkeypatch):
    from assetmgr.ui import notifier
    from assetmgr.ui.main_window import MainWindow
    day = [TODAY]
    monkeypatch.setattr(notifier.Notifier, "today", lambda self: day[0])
    db, a, b, c, d, e = _db()
    path = tmp_path / "lab.amdb"
    db.save(path)

    w = MainWindow(str(path))                                  # opening notifies
    n = w.notifier
    assert n.last_message[0] == "lab.amdb: 1 expired, 1 overdue loan, " \
                                "1 expiring within 30 days"
    assert "lab.amdb: 1 expired" in w.statusBar().currentMessage()
    n.last_message = None
    w._load(path)                                              # same day: not again
    assert n.last_message is None
    assert n.check(force=True) and n.last_message

    n.last_message = None
    n._tick()                                                  # same day: nothing
    assert n.last_message is None
    day[0] = TODAY + dt.timedelta(days=1)                      # a new day while open
    n._tick()
    assert n.last_message is not None

    w.a_expiring.setChecked(False)
    w.search.setText("zzz")
    n.show_items.emit()                                        # click on the notification
    assert w.a_expiring.isChecked() and w.search.text() == ""
    w.close()


def test_notifications_can_be_turned_off(app, tmp_path, monkeypatch):
    from assetmgr.ui import notifier
    from assetmgr.ui.main_window import MainWindow
    monkeypatch.setattr(notifier.Notifier, "today", lambda self: TODAY + dt.timedelta(days=9))
    db, *_ = _db()
    path = tmp_path / "off.amdb"
    db.save(path)
    w = MainWindow()
    w.theme.apply_settings(w.theme.settings.copy(notify=False))
    try:
        assert w._load(path)
        assert w.notifier.last_message is None and not w.notifier.alerts
    finally:
        w.theme.apply_settings(w.theme.settings.copy(notify=True))
        w.close()


def test_untitled_database_does_not_notify(app):
    from assetmgr.ui.main_window import MainWindow
    w = MainWindow()
    w.model.set_database(_db()[0])
    assert not w.notifier.check() and w.notifier.last_message is None
    w.setWindowModified(False)
    w.undo_stack.setClean()
    w.close()
