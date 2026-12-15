"""Sorting, detail panel, attachments, multi-line notes and import (headless Qt)."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QMessageBox, QPlainTextEdit

from assetmgr.model import Attachment, ColumnDef, ColumnType, Database
from assetmgr.ui.main_window import MainWindow
from assetmgr.ui.tree_view import DropPosition as P


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope,
                      str(tmp_path_factory.mktemp("feature-settings")))
    a = QApplication.instance() or QApplication([])
    a.setOrganizationName("AssetMgrTest")
    a.setApplicationName("AssetMgrTest")
    return a


@pytest.fixture
def win(app, monkeypatch, tmp_path):
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    db = Database()
    db.add_column(ColumnDef("cost", "Cost", ColumnType.NUMBER))
    rack = db.add_item(values={"description": "Rack"}).uid
    for name, cost in (("node-10", 5), ("node-2", 300), ("node-1", None), ("Node-3", 40)):
        db.add_item(rack, values={"description": name, **({"cost": cost} if cost else {})})
    db.add_item(values={"description": "Alpha"})
    path = tmp_path / "f.amdb"
    db.save(path)
    w = MainWindow(str(path))
    w.view.expandAll()
    yield w
    w.setWindowModified(False)
    w.close()


def uid(w, name):
    return next(u for u, it in w.model.db.items.items() if it.values.get("description") == name)


def shown(w, parent_name=None):
    """Descriptions in display order under a parent (proxy order)."""
    pix = w.proxy.mapFromSource(w.model.index_for(uid(w, parent_name))) if parent_name else \
        w.proxy.index(-1, -1)
    from PySide6.QtCore import QModelIndex
    pix = pix if parent_name else QModelIndex()
    return [w.proxy.index(r, 0, pix).data() for r in range(w.proxy.rowCount(pix))]


def col_of(w, key):
    return [w.model.column_def(i).key for i in range(w.model.columnCount())].index(key)


# ------------------------------------------------------------------ sorting
def test_header_click_cycles_and_sorts_naturally(win):
    w = win
    d = col_of(w, "description")
    saved = shown(w, "Rack")
    w._header_clicked(d)
    assert shown(w, "Rack") == ["node-1", "node-2", "Node-3", "node-10"]  # natural, no case
    assert shown(w) == ["Alpha", "Rack"]
    w._header_clicked(d)
    assert shown(w, "Rack") == ["node-10", "Node-3", "node-2", "node-1"]
    w._header_clicked(d)
    assert w._sort is None and shown(w, "Rack") == saved
    assert w.model.db.children(uid(w, "Rack")) == [uid(w, n) for n in saved]  # data untouched
    assert not w.isWindowModified()


def test_numeric_sort_puts_empty_last_both_ways(win):
    w = win
    w.set_sort("cost", Qt.SortOrder.AscendingOrder)
    assert shown(w, "Rack") == ["node-10", "Node-3", "node-2", "node-1"]
    w.set_sort("cost", Qt.SortOrder.DescendingOrder)
    assert shown(w, "Rack") == ["node-2", "Node-3", "node-10", "node-1"]
    assert "sorted by Cost ↓" in w.status_label.text()


def test_apply_sort_order_is_undoable(win):
    w = win
    rack = uid(w, "Rack")
    before = list(w.model.db.children(rack))
    w.set_sort("description", Qt.SortOrder.AscendingOrder)
    assert not w.a_up.isEnabled()  # manual moves are paused while sorted
    w.apply_sort_order()
    assert w._sort is None
    assert [w.model.db.items[u].values["description"] for u in w.model.db.children(rack)] == \
        ["node-1", "node-2", "Node-3", "node-10"]
    assert w.model.db.children(None) == [uid(w, "Alpha"), rack]
    w.undo_stack.undo()
    assert w.model.db.children(rack) == before


def test_sort_survives_edits_and_drops_pick_parent_only(win):
    w = win
    w.set_sort("description", Qt.SortOrder.AscendingOrder)
    ix = w.proxy.mapFromSource(w.model.index_for(uid(w, "node-10"), col_of(w, "description")))
    assert w.proxy.setData(ix, "node-0")
    assert shown(w, "Rack")[0] == "node-0"  # re-sorted live
    # dropping "between" rows while sorted just moves into that parent
    assert w.drop_items([uid(w, "Alpha")], uid(w, "node-2"), P.BEFORE)
    assert w.model.db.items[uid(w, "Alpha")].parent == uid(w, "Rack")
    assert shown(w, "Rack")[0] == "Alpha"
    # indent uses the row shown above
    w._select(w.model.index_for(uid(w, "node-1")))
    w.indent()
    assert w.model.db.items[uid(w, "node-1")].parent == uid(w, "node-0")


def test_sort_cleared_when_column_hidden(win):
    w = win
    w.set_sort("cost", Qt.SortOrder.AscendingOrder)
    w._hide_column("cost")
    assert w._sort is None


# ------------------------------------------------------------- detail panel
def test_detail_panel_edits_are_undoable(win):
    w = win
    n2 = uid(w, "node-2")
    w._select(w.model.index_for(n2))
    p = w.details
    assert p.uid == n2 and p.title.text() == "node-2"
    assert "in Rack" in p.subtitle.text()
    vendor = p._fields["vendor"]
    vendor.setText("Dell")
    vendor.editingFinished.emit()
    assert w.model.db.items[n2].values["vendor"] == "Dell"
    cost = p._fields["cost"]
    cost.setText("12.5")
    cost.editingFinished.emit()
    assert w.model.db.items[n2].values["cost"] == 12.5
    w.undo_stack.undo()
    assert w.model.db.items[n2].values["cost"] == 300
    assert p._fields["cost"].text() == "300"  # panel follows undo
    # hidden columns are still editable in the panel
    w._hide_column("vendor")
    assert "hidden column" in p.form.labelForField(p._fields["vendor"]).text()
    p._fields["vendor"].setText("HP")
    p._fields["vendor"].editingFinished.emit()
    assert w.model.db.items[n2].values["vendor"] == "HP"


def test_detail_panel_notes_and_multiselect(win):
    w = win
    n1 = uid(w, "node-1")
    w._select(w.model.index_for(n1))
    notes = w.details._fields["notes"]
    assert isinstance(notes, QPlainTextEdit)
    notes.setPlainText("first line\nsecond line")
    notes.committed.emit()
    assert w.model.db.items[n1].values["notes"] == "first line\nsecond line"
    ix = w.model.index_for(n1, col_of(w, "notes"))
    assert ix.data() == "first line …"                      # one line in the table
    assert "second line" in ix.data(Qt.ItemDataRole.ToolTipRole)
    w._select_many([n1, uid(w, "node-2")])
    assert w.details.uid is None and "2 items" in w.details.placeholder.text()


def test_multiline_cell_editor(win):
    w = win
    from assetmgr.ui.delegate import AssetDelegate
    ix = w.proxy.mapFromSource(w.model.index_for(uid(w, "Alpha"), col_of(w, "notes")))
    d = AssetDelegate(w.view)
    from PySide6.QtWidgets import QStyleOptionViewItem
    ed = d.createEditor(w.view.viewport(), QStyleOptionViewItem(), ix)
    assert isinstance(ed, QPlainTextEdit)
    ed.setPlainText("a\nb")
    d.setModelData(ed, w.proxy, ix)
    assert w.model.db.items[uid(w, "Alpha")].values["notes"] == "a\nb"


# -------------------------------------------------------------- attachments
def test_attachments_add_rename_remove_undo_and_persist(win, tmp_path, monkeypatch):
    w = win
    a = uid(w, "Alpha")
    w._select(w.model.index_for(a))
    cfg = tmp_path / "startup-config"
    cfg.write_text("hostname tor-a\ninterface Ethernet1\n")
    blob = tmp_path / "fw.bin"
    blob.write_bytes(b"\x00\x01\x02" * 10)
    w.details.attach_files([str(cfg), str(blob)])
    item = w.model.db.items[a]
    assert [x.name for x in item.attachments] == ["startup-config", "fw.bin"]
    assert w.undo_stack.undoText() == "Attach 2 Files"
    assert w.model.index_for(a).data(Qt.ItemDataRole.ToolTipRole).endswith(
        "startup-config, fw.bin")
    w.details.att_list.setCurrentRow(0)
    assert "hostname tor-a" in w.details.preview.toPlainText()
    w.details.att_list.setCurrentRow(1)
    assert "binary" in w.details.preview.toPlainText()

    monkeypatch.setattr("assetmgr.ui.detail_panel.QInputDialog.getText",
                        lambda *a, **k: ("tor-a.cfg", True))
    w.details.att_list.setCurrentRow(0)
    w.details.rename_attachment()
    assert item.attachments[0].name == "tor-a.cfg"
    w.details.att_list.setCurrentRow(1)
    w.details.remove_attachment()
    assert [x.name for x in item.attachments] == ["tor-a.cfg"]
    w.undo_stack.undo()
    w.undo_stack.undo()
    assert [x.name for x in item.attachments] == ["startup-config", "fw.bin"]

    # save as
    out = tmp_path / "saved.cfg"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(out), ""))
    w.details.att_list.setCurrentRow(0)
    w.details.save_attachment()
    assert out.read_text() == cfg.read_text()

    # survives save/load, delete/undo and duplicate
    assert w.save()
    db2 = Database.load(w.path)
    assert db2.items[a].attachments[1].data == blob.read_bytes()
    w._select(w.model.index_for(a))
    w.delete_items()
    w.undo_stack.undo()
    assert len(w.model.db.items[a].attachments) == 2
    w._select(w.model.index_for(a))
    w.duplicate_item()
    assert len(w.model.db.items[w._current_uid()].attachments) == 2


def test_corrupt_attachment_is_detected():
    from assetmgr.model import DatabaseError
    d = Attachment("x", b"hello").to_dict()
    d["sha256"] = "0" * 64
    with pytest.raises(DatabaseError):
        Attachment.from_dict(d)


# ------------------------------------------------------------------- import
def test_import_through_window_is_one_undo_step(win, tmp_path, monkeypatch):
    w = win
    csv_path = tmp_path / "in.csv"
    csv_path.write_text("Name,Serial Number,Warranty\nUPS,U1,2028-01-01\nFan,F9,\n")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(csv_path), ""))

    def fake_exec(dlg):
        from assetmgr.importers import Target
        box = dlg.grid.cellWidget(0, 2)  # Name -> Description
        box.setCurrentIndex(next(i for i in range(box.count())
                                 if box.itemData(i) == (Target.COLUMN, "description")))
        dlg.under_selected.setChecked(True)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr("assetmgr.ui.import_dialog.ImportDialog.exec", fake_exec)
    rack = uid(w, "Rack")
    w._select(w.model.index_for(rack))
    before = w.model.db.to_dict()
    w.import_data()
    db = w.model.db
    assert [db.items[u].values.get("description") for u in db.children(rack)][-2:] == ["UPS", "Fan"]
    assert db.column("warranty").type is ColumnType.DATE
    assert w.undo_stack.undoText() == "Import 2 Items"
    w.undo_stack.undo()
    after = w.model.db.to_dict()
    before.pop("next_uid"), after.pop("next_uid")
    assert after == before
