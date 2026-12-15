"""Lending items and returning them."""

import datetime as dt
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from assetmgr.history import describe_change
from assetmgr.loans import LOAN_DUE, LOANED_ON, LOANED_TO, borrowers
from assetmgr.model import Database, ExpiryStatus


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope,
                      str(tmp_path_factory.mktemp("loan-settings")))
    a = QApplication.instance() or QApplication([])
    a.setOrganizationName("AssetMgrTest")
    a.setApplicationName("AssetMgrTest")
    return a


@pytest.fixture
def win(app, monkeypatch):
    from assetmgr.ui.main_window import MainWindow
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    db = Database()
    for name in ("Laptop 1", "Laptop 2", "Projector"):
        db.add_item(values={"description": name})
    w = MainWindow()
    w.model.set_database(db)
    yield w
    w.setWindowModified(False)
    w.close()


def lend(w, monkeypatch, to, due, note=""):
    from assetmgr.ui import lend_dialog

    def fake_exec(dlg):
        dlg.person.setText(to)
        dlg.due_check.setChecked(due is not None)
        if due:
            from PySide6.QtCore import QDate
            dlg.due.setMinimumDate(QDate(2000, 1, 1))
            dlg.due.setDate(QDate(due.year, due.month, due.day))
        dlg.note.setText(note)
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(lend_dialog.LendDialog, "exec", fake_exec)
    w.lend_items()


def uid(w, name):
    return next(u for u, it in w.model.db.items.items() if it.values.get("description") == name)


def test_lend_adds_columns_sets_values_and_one_history_entry(win, monkeypatch):
    w, db = win, win.model.db
    a, b = uid(w, "Laptop 1"), uid(w, "Laptop 2")
    cols_before = len(db.columns)
    w._select_many([a, b])
    lend(w, monkeypatch, "Dana", dt.date(2000, 1, 2), "for the offsite")
    assert len(db.columns) == cols_before + 3
    assert db.column(LOAN_DUE).track_expiry
    for u in (a, b):
        v = db.items[u].values
        assert v[LOANED_TO] == "Dana" and v[LOAN_DUE] == "2000-01-02"
        assert v[LOANED_ON] == dt.date.today().isoformat()
        assert [e["what"] for e in db.items[u].history] == ["lend"]   # no edit entries
        assert db.expiry_status(db.items[u]) is ExpiryStatus.EXPIRED    # overdue
    assert describe_change(db, db.items[a].history[0]) == \
        "Lent to Dana, due 2000-01-02 (for the offsite)"
    assert w.undo_stack.undoText() == "Lend 2 Items"
    assert w.a_return.isEnabled()
    assert borrowers(db) == ["Dana"]
    w.undo_stack.undo()                       # one step: values, history and columns
    assert len(db.columns) == cols_before and db.items[a].history == []
    assert LOANED_TO not in db.items[a].values


def test_return_clears_the_loan_and_records_it(win, monkeypatch):
    w, db = win, win.model.db
    a, p = uid(w, "Laptop 1"), uid(w, "Projector")
    w._select_many([a])
    lend(w, monkeypatch, "Lee", None)
    assert db.items[a].values.get(LOAN_DUE) is None
    assert describe_change(db, db.items[a].history[-1]) == "Lent to Lee"
    w._select_many([a, p])                    # the projector is not on loan
    w.return_items()
    assert all(db.items[a].values.get(k) is None for k in (LOANED_TO, LOANED_ON, LOAN_DUE))
    assert db.items[p].history == []
    assert describe_change(db, db.items[a].history[-1]) == "Returned by Lee"
    assert w.undo_stack.undoText() == "Return 1 Item"
    assert not w.a_return.isEnabled()
    assert borrowers(db) == ["Lee"]           # from the history, for suggestions
    w.undo_stack.undo()
    assert db.items[a].values[LOANED_TO] == "Lee"
