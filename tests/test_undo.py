"""Undo/redo tests (headless Qt)."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from PySide6.QtCore import QItemSelection, QItemSelectionModel, QSettings
from PySide6.QtWidgets import QApplication, QMessageBox

from assetmgr.model import ColumnDef, ColumnType, Database
from assetmgr.ui.main_window import MainWindow
from assetmgr.ui.tree_view import DropPosition as P


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope,
                      str(tmp_path_factory.mktemp("undo-settings")))
    a = QApplication.instance() or QApplication([])
    a.setOrganizationName("AssetMgrTest")
    a.setApplicationName("AssetMgrTest")
    return a


@pytest.fixture
def win(app, monkeypatch, tmp_path):
    # Answer "Yes" to delete confirmations.
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *a, **k: QMessageBox.StandardButton.Yes)
    db = Database()
    db.add_column(ColumnDef("cost", "Cost", ColumnType.NUMBER))
    srv = db.add_item(values={"description": "Server", "cost": 5000}).uid
    db.add_item(srv, values={"description": "CPU", "vendor": "AMD"})
    os_ = db.add_item(srv, values={"description": "OS"}).uid
    db.add_item(os_, values={"description": "License", "expiration": "2027-01-01"})
    db.add_item(values={"description": "Switch"})
    db.add_item(values={"description": "PDU"})
    path = tmp_path / "u.amdb"
    db.save(path)
    w = MainWindow(str(path))
    w.view.expandAll()
    yield w
    w.setWindowModified(False)
    w.close()


def state(w):
    """Database contents, minus the UID counter (undo never re-issues UIDs)."""
    d = w.model.db.to_dict()
    d.pop("next_uid")
    return d


def uid_of(w, name):
    return next(u for u, it in w.model.db.items.items() if it.values.get("description") == name)


def select(w, *names):
    sel = QItemSelection()
    for n in names:
        pix = w.proxy.mapFromSource(w.model.index_for(uid_of(w, n)))
        sel.select(pix, pix)
    sm = w.view.selectionModel()
    sm.select(sel, QItemSelectionModel.SelectionFlag.ClearAndSelect
              | QItemSelectionModel.SelectionFlag.Rows)
    sm.setCurrentIndex(w.proxy.mapFromSource(w.model.index_for(uid_of(w, names[0]))),
                       QItemSelectionModel.SelectionFlag.NoUpdate)


def edit(w, name, key, value):
    col = [w.model.column_def(i).key for i in range(w.model.columnCount())].index(key)
    ix = w.proxy.mapFromSource(w.model.index_for(uid_of(w, name), col))
    assert w.proxy.setData(ix, value)


def test_every_action_undoes_and_redoes_exactly(win):
    w = win
    snaps = [state(w)]

    def step(fn):
        fn()
        snaps.append(state(w))
        assert snaps[-1] != snaps[-2], "step changed nothing"

    step(lambda: edit(w, "CPU", "vendor", "Intel"))                   # cell edit
    step(lambda: edit(w, "Server", "cost", "7250.5"))                 # number edit
    step(lambda: (select(w, "Switch"), w.add_item()))                 # add
    step(lambda: (select(w, "OS"), w.add_sub_item()))                 # add sub-item
    step(lambda: (select(w, "Server"), w.duplicate_item()))           # duplicate subtree
    step(lambda: (select(w, "PDU"), w.move_sibling(-1)))              # move up
    step(lambda: (select(w, "PDU"), w.indent()))                      # indent
    step(lambda: (select(w, "CPU"), w.outdent()))                     # outdent
    step(lambda: w.drop_items([uid_of(w, "CPU"), uid_of(w, "PDU")],   # multi drag-drop
                              uid_of(w, "OS"), P.INSIDE))
    step(lambda: (select(w, "OS", "Switch"), w.hide_selected()))      # hide several
    w.a_show_hidden.setChecked(True)
    w._show_hidden_toggled()
    step(lambda: (select(w, "OS"), w.unhide_selected()))              # unhide
    step(lambda: w._hide_column("vendor"))                            # hide a column
    step(lambda: w._change_columns(                                   # remove a column
        "Change Columns", lambda: w.model.db.set_columns(
            [c for c in w.model.db.columns if c.key != "cost"])))
    step(lambda: (select(w, "License"), w.delete_items()))            # delete
    step(lambda: (select(w, "Server", "Switch"), w.delete_items()))   # delete subtrees

    stack = w.undo_stack
    assert stack.count() == len(snaps) - 1
    for i in range(len(snaps) - 2, -1, -1):
        stack.undo()
        assert state(w) == snaps[i], f"undo to step {i}"
    assert not stack.canUndo() and not w.isWindowModified()
    for i in range(1, len(snaps)):
        stack.redo()
        assert state(w) == snaps[i], f"redo to step {i}"
    assert w.isWindowModified()


def test_model_stays_consistent_through_undo(win):
    from PySide6.QtTest import QAbstractItemModelTester

    w = win
    QAbstractItemModelTester(w.model, QAbstractItemModelTester.FailureReportingMode.Fatal)
    select(w, "Server")
    w.duplicate_item()
    select(w, "OS")
    w.delete_items()
    w.drop_items([uid_of(w, "PDU")], uid_of(w, "CPU"), P.INSIDE)
    for _ in range(3):
        w.undo_stack.undo()
    for _ in range(3):
        w.undo_stack.redo()
    for _ in range(3):
        w.undo_stack.undo()


def test_undo_restores_uids_and_selection(win):
    w = win
    select(w, "OS")
    os_uid, lic_uid = uid_of(w, "OS"), uid_of(w, "License")
    w.delete_items()
    assert os_uid not in w.model.db.items
    w.undo_stack.undo()
    assert w.model.db.items[lic_uid].parent == os_uid  # same UIDs come back
    assert w._current_uid() == os_uid                   # and get selected
    assert w.view.isExpanded(w.proxy.mapFromSource(w.model.index_for(os_uid)))

    select(w, "Switch")
    w.add_item()
    new_uid = w._current_uid()
    w.undo_stack.undo()
    w.undo_stack.redo()
    assert new_uid in w.model.db.items  # redo reuses the UID


def test_undo_text_and_noops(win):
    w = win
    select(w, "Switch", "PDU")
    w.delete_items()
    assert w.a_undo.text().replace("&", "") == "Undo Delete 2 Items"
    w.undo_stack.undo()
    assert w.a_redo.text().replace("&", "") == "Redo Delete 2 Items"
    n = w.undo_stack.count()
    select(w, "Server")
    w.move_sibling(-1)          # already first: nothing to do
    edit(w, "CPU", "vendor", "AMD")  # same value
    assert w.undo_stack.count() == n


def test_save_point_and_untracked_changes(win):
    w = win
    assert not w.isWindowModified()
    edit(w, "CPU", "vendor", "Intel")
    assert w.isWindowModified()
    w.undo_stack.undo()
    assert not w.isWindowModified()          # back at the saved state
    edit(w, "CPU", "vendor", "Intel")
    assert w.save()
    assert not w.isWindowModified()
    w.undo_stack.undo()
    assert w.isWindowModified()              # now differs from the file
    w.undo_stack.redo()
    assert not w.isWindowModified()

    # a column resize is not undoable but still needs saving
    w.view.header().resizeSection(1, 333)
    assert w.isWindowModified()
    w.undo_stack.undo()
    assert w.isWindowModified()


def test_column_undo_restores_values(win):
    w = win
    srv = uid_of(w, "Server")
    w._change_columns("Change Columns", lambda: w.model.db.set_columns(
        [c for c in w.model.db.columns if c.key != "cost"]))
    assert "cost" not in w.model.db.items[srv].values
    assert "Cost" not in [w.model.column_def(i).label for i in range(w.model.columnCount())]
    w.undo_stack.undo()
    assert w.model.db.items[srv].values["cost"] == 5000
    assert "Cost" in [w.model.column_def(i).label for i in range(w.model.columnCount())]


def test_new_database_clears_history(win):
    w = win
    edit(w, "CPU", "vendor", "Intel")
    w.setWindowModified(False)
    w._untracked_changes = False
    w.undo_stack.setClean()
    w.new_database()
    assert w.undo_stack.count() == 0 and not w.a_undo.isEnabled()


def test_noop_keeps_redo_history(win):
    w = win
    select(w, "Switch")
    w.delete_items()
    w.undo_stack.undo()
    assert w.undo_stack.canRedo()
    select(w, "Server")
    w.move_sibling(-1)  # nothing to move
    w.indent()          # first row: nothing to indent into
    assert w.undo_stack.canRedo()
