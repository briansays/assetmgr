"""Find Duplicates dialog (headless Qt)."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QApplication, QMessageBox

from assetmgr.model import Database
from assetmgr.ui.main_window import MainWindow


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope,
                      str(tmp_path_factory.mktemp("dup-settings")))
    a = QApplication.instance() or QApplication([])
    a.setOrganizationName("AssetMgrTest")
    a.setApplicationName("AssetMgrTest")
    return a


@pytest.fixture
def win(app, monkeypatch):
    asked = []
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *a, **k: asked.append(a[2]) or QMessageBox.StandardButton.Yes)
    db = Database()
    rack = db.add_item(values={"description": "Rack", "serial_number": "R1"}).uid
    db.add_item(rack, values={"description": "disk A", "serial_number": "SN1", "vendor": "Micron"})
    db.add_item(rack, values={"description": "disk B", "serial_number": "sn1 ", "vendor": "Micron"})
    shelf = db.add_item(values={"description": "Shelf", "serial_number": "R1"}).uid
    db.add_item(shelf, values={"description": "spare", "serial_number": "X9"})
    db.add_item(values={"description": "disk C", "serial_number": "SN1", "vendor": "Samsung"})
    w = MainWindow()
    w.model.set_database(db)
    w.view.expandAll()
    w.asked = asked
    yield w
    w.setWindowModified(False)
    w.close()


def names(w, uids):
    return [w.model.db.items[u].values["description"] for u in uids]


def test_groups_by_serial_number(win):
    win.find_duplicates()
    dlg = win._dups_dialog
    assert dlg.keys() == ["serial_number"]
    assert [names(win, g) for g in dlg.groups] == [["Rack", "Shelf"],
                                                   ["disk A", "disk B", "disk C"]]
    assert dlg.results.topLevelItemCount() == 2
    assert dlg.results.topLevelItem(1).text(0) == "Serial Number: SN1  (3 items)"
    assert "2 groups of duplicates, 5 items" in dlg.summary.text()
    assert not dlg.btn_remove.isEnabled()
    dlg.set_keys(["serial_number", "vendor"])
    assert [names(win, g) for g in dlg.groups] == [["disk A", "disk B"]]
    dlg.set_keys([])
    assert dlg.summary.text() == "Select one or more columns to compare."


def test_check_all_but_first_and_remove_in_one_undo_step(win):
    win.find_duplicates()
    dlg = win._dups_dialog
    dlg.check_all_but_first()
    assert sorted(names(win, dlg._checked)) == ["Shelf", "disk B", "disk C"]
    assert dlg.btn_remove.text() == "Remove 3 Checked…"
    dlg.remove_checked()
    assert "Remove 3 duplicate items and 1 sub-item inside them" in win.asked[-1]
    left = [it.values["description"] for it in win.model.db.items.values()]
    assert sorted(left) == ["Rack", "disk A"]
    assert dlg.groups == [] and dlg.summary.text() == "No duplicates found."
    assert win.undo_stack.undoText() == "Remove 3 Duplicates"
    win.undo_stack.undo()
    assert len(win.model.db.items) == 6
    QApplication.processEvents()
    dlg._timer.timeout.emit()        # the refresh the data change scheduled
    assert len(dlg.groups) == 2      # the dialog sees the restored items


def test_checks_survive_a_refresh_and_double_click_selects(win):
    win.find_duplicates()
    dlg = win._dups_dialog
    row = dlg.results.topLevelItem(1).child(2)            # disk C
    row.setCheckState(0, Qt.CheckState.Checked)
    uid = row.data(0, Qt.ItemDataRole.UserRole)
    win.model.set_value(uid, "vendor", "WD")              # a change elsewhere
    dlg.refresh()
    assert dlg._checked == {uid}
    assert dlg.results.topLevelItem(1).child(2).checkState(0) == Qt.CheckState.Checked
    dlg._show_item(dlg.results.topLevelItem(1).child(0), 0)
    assert names(win, [win._current_uid()]) == ["disk A"]


def test_removing_an_item_and_its_parent_removes_each_once(win):
    db = win.model.db
    rack = next(u for u, it in db.items.items() if it.values["description"] == "Rack")
    disk_a = next(u for u, it in db.items.items() if it.values["description"] == "disk A")
    assert win.remove_duplicates([rack, disk_a])
    assert rack not in db.items and disk_a not in db.items
    assert "Remove 1 duplicate item and 2 sub-items" in win.asked[-1]
