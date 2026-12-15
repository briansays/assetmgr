"""Compare two databases."""

import copy
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QDialog

from assetmgr.compare import ADDED, CHANGED, REMOVED, compare, comparison_rows
from assetmgr.model import Attachment, ColumnDef, ColumnType, Database


def _db():
    db = Database()
    db.add_column(ColumnDef("cost", "Cost", ColumnType.NUMBER))
    rack = db.add_item(values={"description": "Rack", "location": "Lab"}).uid
    node = db.add_item(rack, values={"description": "Node", "cost": 100,
                                     "serial_number": "SN1"}).uid
    spare = db.add_item(values={"description": "Spare"}).uid
    db.items[node].attachments.append(Attachment("cfg.txt", b"one"))
    db.items[node].attachments.append(Attachment("notes.txt", b"same"))
    return db, rack, node, spare


def test_same_database_has_no_differences():
    db, *_ = _db()
    r = compare(db, copy.deepcopy(db))
    assert r.same and r.summary() == "No differences."


def test_added_removed_changed():
    old, rack, node, spare = _db()
    new = copy.deepcopy(old)
    new.set_value(new.items[node], "cost", 120)
    new.set_value(new.items[node], "location", "Store")      # empty → value
    new.set_value(new.items[node], "serial_number", None)    # value → empty
    new.items[node].history.append({"what": "edit"})          # history does not count
    new.move_item(node, None, 0)                              # another parent
    new.items[rack].hidden = True
    new.remove_item(spare)
    added = new.add_item(rack, values={"description": "New disk"}).uid

    r = compare(old, new)
    assert [(d.kind, d.uid) for d in r.items] == [
        (CHANGED, node), (CHANGED, rack), (ADDED, added), (REMOVED, spare)]
    node_d = r.items[0]
    assert node_d.where == ""                                 # now top level
    assert [(c.field, c.old, c.new) for c in node_d.changes] == [
        ("Serial Number", "SN1", ""), ("Location", "", "Store"), ("Cost", "100", "120"),
        ("Parent", "Rack", "(top level)")]
    assert [(c.field, c.old, c.new) for c in r.items[1].changes] == [("Hidden", "No", "Yes")]
    assert r.items[2].where == "Rack"
    assert r.counts() == {ADDED: 1, REMOVED: 1, CHANGED: 2}
    assert r.summary() == "1 added, 1 removed, 2 changed."


def test_same_numbers_and_new_position_are_no_change():
    old, rack, node, spare = _db()
    new = copy.deepcopy(old)
    new.items[node].values["cost"] = 100.0
    new.move_item(spare, None, 0)                             # same parent, new position
    assert compare(old, new).same


def test_attachments_rename_change_add_remove():
    old, rack, node, spare = _db()
    new = copy.deepcopy(old)
    atts = new.items[node].attachments
    atts[0].data = b"two"                                     # same name, new content
    atts[1].name = "readme.txt"                               # same content, new name
    atts.append(Attachment("photo.jpg", b"x" * 2048))
    new.items[rack].attachments.append(Attachment("a.txt", b"a"))
    old.items[spare].attachments.append(Attachment("gone.txt", b"g"))
    r = {d.uid: d for d in compare(old, new).items}
    assert [(c.field, c.old, c.new) for c in r[node].changes] == [
        ("Attachment renamed", "notes.txt", "readme.txt"),
        ("Attachment changed", "cfg.txt (3 bytes)", "cfg.txt (3 bytes)"),
        ("Attachment added", "", "photo.jpg (2.0 KB)")]
    assert r[rack].changes[0].field == "Attachment added"
    assert [(c.field, c.old) for c in r[spare].changes] == [
        ("Attachment removed", "gone.txt (1 bytes)")]


def test_columns_and_removed_column_values():
    old, rack, node, spare = _db()
    new = copy.deepcopy(old)
    cols = [copy.deepcopy(c) for c in new.columns if c.key != "cost"]
    loc = next(c for c in cols if c.key == "location")
    loc.label = "Site"
    status = next(c for c in cols if c.key == "status")
    status.type = ColumnType.TEXT
    cols.append(ColumnDef("owner", "Owner"))
    new.set_columns(cols)
    new.set_value(new.items[spare], "owner", "Dana")
    r = compare(old, new)
    assert [(c.kind, c.label, c.detail) for c in r.columns] == [
        (CHANGED, "Status", "Type: Choice → Text"), (CHANGED, "Site", "Name: Location → Site"),
        (ADDED, "Owner", "Text"), (REMOVED, "Cost", "")]
    by = {d.uid: d for d in r.items}
    assert [(c.field, c.old, c.new) for c in by[node].changes] == [("Cost", "100", "")]
    assert [(c.field, c.new) for c in by[spare].changes] == [("Owner", "Dana")]
    assert "4 column changes" in r.summary()


def test_rows_for_the_clipboard():
    old, rack, node, spare = _db()
    new = copy.deepcopy(old)
    new.set_value(new.items[node], "cost", 5)
    new.remove_item(spare)
    rows = comparison_rows(compare(old, new))
    assert rows[0][:3] == ["Change", "UID", "Item"]
    assert rows[1] == ["Changed", node, "Node", "Rack", "Cost", "100", "5"]
    assert rows[2][:3] == ["Removed", spare, "Spare"]


# ------------------------------------------------------------------- window
@pytest.fixture(scope="module")
def app(tmp_path_factory):
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope,
                      str(tmp_path_factory.mktemp("cmp-settings")))
    a = QApplication.instance() or QApplication([])
    a.setOrganizationName("AssetMgrTest")
    a.setApplicationName("AssetMgrTest")
    return a


def _texts(tree):
    out = []
    for i in range(tree.topLevelItemCount()):
        g = tree.topLevelItem(i)
        out.append(g.text(0))
        for j in range(g.childCount()):
            out.append("  " + g.child(j).text(0))
    return out


def test_compare_with_saved_file_follows_edits(app, tmp_path):
    from assetmgr.ui.main_window import MainWindow
    db, rack, node, spare = _db()
    path = tmp_path / "lab.amdb"
    db.save(path)
    w = MainWindow(str(path))
    assert w.a_compare_saved.isEnabled()
    w.compare_with_saved()
    dlg = w._compare_dialog
    assert dlg.result.same
    w._do("edit", lambda: w.model.set_value(node, "cost", 7))
    dlg.refresh()                                             # the timer does this too
    assert _texts(dlg.tree) == ["Changed (1)", "  Node   (Rack)"]
    change = dlg.tree.topLevelItem(0).child(0).child(0)
    assert [change.text(c) for c in (2, 3, 4)] == ["Cost", "100", "7"]
    assert "Old:</b> lab.amdb (saved file)" in dlg.sides.text()

    dlg.swap()                                                # the window is now the old side
    change = dlg.tree.topLevelItem(0).child(0).child(0)
    assert [change.text(c) for c in (3, 4)] == ["7", "100"]

    w.view.clearSelection()
    dlg._show_item(dlg.tree.topLevelItem(0).child(0), 0)
    assert w._current_uid() == node
    dlg.copy()
    assert QApplication.clipboard().text().splitlines()[1].startswith("Changed\t")
    w.undo_stack.setClean()
    w.setWindowModified(False)
    w.close()


def test_compare_from_backups_dialog(app, tmp_path, monkeypatch):
    from assetmgr.ui import backups_dialog
    from assetmgr.ui.main_window import MainWindow
    db, rack, node, spare = _db()
    path = tmp_path / "lab.amdb"
    db.save(path)
    os.utime(path, (1_800_000_000, 1_800_000_000))
    w = MainWindow(str(path))
    w.theme.apply_settings(w.theme.settings.copy(backups_keep=10))
    w._do("delete", lambda: w.model.remove_item(spare))
    assert w.save()                                           # makes a backup with Spare

    def fake_exec(dlg):
        assert not dlg.btn_restore.isVisible() or dlg.windowTitle() == "Restore Backup"
        dlg.btn_compare.click()
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(backups_dialog.BackupsDialog, "exec", fake_exec)
    w.restore_backup()                                        # Compare, not Restore
    assert spare not in w.model.db.items
    assert _texts(w._compare_dialog.tree) == ["Removed (1)", "  Spare"]
    w.compare_with_backup()
    assert _texts(w._compare_dialog.tree) == ["Removed (1)", "  Spare"]
    w.close()


def test_new_database_cannot_compare_with_saved(app):
    from assetmgr.ui.main_window import MainWindow
    w = MainWindow()
    w._set_path(None)
    assert not w.a_compare_saved.isEnabled() and not w.a_compare_backup.isEnabled()
    assert w.a_compare_file.isEnabled()
    w.close()
