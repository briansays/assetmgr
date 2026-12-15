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
    assert w.details.uid is None and w.details.multi
    assert w.details.title.text() == "2 items selected"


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


# ------------------------------------------------------- multi-item editing
def _multi(w, names, extra_cols=True):
    db = w.model.db
    if extra_cols and db.column("ok") is None:
        w._do("Add", lambda: w.model.change_columns(lambda: [
            db.add_column(ColumnDef("ok", "OK", ColumnType.BOOL)),
            db.add_column(ColumnDef("due", "Due", ColumnType.DATE))]))
    uids = [uid(w, n) for n in names]
    w._select_many(uids)
    assert w.details.uids == uids
    return uids


def test_multi_edit_shows_shared_and_mixed_values(win):
    w = win
    a, b = uid(w, "node-10"), uid(w, "node-2")
    w._do("v", lambda: [w.model.set_value(u, "vendor", "Dell") for u in (a, b)])
    _multi(w, ["node-10", "node-2"])
    f = w.details._fields
    assert w.details.title.text() == "2 items selected"
    assert not w.details.att_box.isVisible() or w.details.att_box.isHidden()
    assert f["vendor"].text() == "Dell"                       # shared
    assert f["cost"].text() == "" and "mixed" in f["cost"].placeholderText()  # 5 vs 300
    assert f["uid"].text() == "(2 items)"
    assert f["ok"].checkState() == Qt.CheckState.Unchecked    # both unset: shared
    w._do("ok", lambda: w.model.set_value(a, "ok", True))
    assert f["ok"].checkState() == Qt.CheckState.PartiallyChecked
    assert f["due"].specialValueText() == " "                 # both empty: shared
    w._do("due", lambda: w.model.set_value(a, "due", "2027-01-01"))
    assert f["due"].specialValueText() == "(mixed values)"


def test_multi_edit_applies_to_all_as_one_undo_step(win):
    w = win
    uids = _multi(w, ["node-10", "node-2", "node-1"])
    field = w.details._fields["location"]
    field.setText("Bldg 2")
    field.editingFinished.emit()
    db = w.model.db
    assert [db.items[u].values.get("location") for u in uids] == ["Bldg 2"] * 3
    assert w.undo_stack.undoText() == "Edit Location (3 Items)"
    w.undo_stack.undo()
    assert [db.items[u].values.get("location") for u in uids] == [None] * 3
    w.undo_stack.redo()
    assert [db.items[u].values.get("location") for u in uids] == ["Bldg 2"] * 3


def test_leaving_a_mixed_field_unchanged_writes_nothing(win):
    w = win
    uids = _multi(w, ["node-10", "node-2"])
    before = w.undo_stack.count()
    for key in ("cost", "description", "notes", "status", "due"):
        fld = w.details._fields[key]
        if hasattr(fld, "editingFinished"):
            fld.editingFinished.emit()
        if key == "notes":
            fld.committed.emit()
        if key == "status":
            fld.lineEdit().editingFinished.emit()
    assert w.undo_stack.count() == before
    assert [w.model.db.items[u].values.get("cost") for u in uids] == [5, 300]


def test_multi_edit_checkbox_date_choice_and_notes(win):
    w = win
    uids = _multi(w, ["node-10", "node-2"])
    db, f = w.model.db, w.details._fields
    w._do("ok", lambda: w.model.set_value(uids[0], "ok", True))
    assert f["ok"].checkState() == Qt.CheckState.PartiallyChecked
    f["ok"].click()                      # partly checked -> checked for all
    assert [db.items[u].values.get("ok") for u in uids] == [True, True]
    assert f["ok"].checkState() == Qt.CheckState.Checked and not f["ok"].isTristate()
    f["ok"].click()
    assert [db.items[u].values.get("ok") for u in uids] == [False, False]

    from PySide6.QtCore import QDate
    f["due"].setDate(QDate(2027, 6, 30))
    f["due"].editingFinished.emit()
    assert [db.items[u].values.get("due") for u in uids] == ["2027-06-30"] * 2

    f["status"].setCurrentText("Retired")
    f["status"].lineEdit().editingFinished.emit()
    assert [db.items[u].values.get("status") for u in uids] == ["Retired"] * 2

    f["notes"].setPlainText("line 1\nline 2")
    f["notes"].committed.emit()
    assert [db.items[u].values.get("notes") for u in uids] == ["line 1\nline 2"] * 2
    assert w.undo_stack.undoText() == "Edit Notes (2 Items)"


def test_multi_edit_bad_number_changes_nothing(win, monkeypatch):
    w = win
    warned = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: warned.append(a))
    uids = _multi(w, ["node-10", "node-2"])
    f = w.details._fields["cost"]
    f.setValidator(None)
    f.setText("lots")
    f.editingFinished.emit()
    assert warned and [w.model.db.items[u].values.get("cost") for u in uids] == [5, 300]


def test_multi_selection_follows_deletes_and_back_to_single(win):
    w = win
    a, b = _multi(w, ["node-10", "node-2"])
    w._do("Delete", lambda: w.model.remove_item(b))
    assert w.details.uids == [a] and w.details.uid == a and not w.details.multi
    assert w.details.title.text() == "node-10"
    assert w.details.att_box.isVisibleTo(w.details)


# ------------------------------------------------- linked attachments, write-back
def test_linked_attachment_round_trip(tmp_path):
    f = tmp_path / "running-config.txt"
    f.write_bytes(b"hostname a\n")  # bytes: write_text would add \r on Windows
    db = Database()
    u = db.add_item(values={"description": "sw"}).uid
    db.add_attachment(u, Attachment.from_file(f, link=True))
    a = db.items[u].attachments[0]
    assert a.is_link and a.data == b"" and a.size == 11 and a.text() == "hostname a\n"
    path = tmp_path / "db.amdb"
    db.save(path)
    raw = path.read_text()
    assert '"link"' in raw and "aG9zdG5hbWU" not in raw   # path stored, not the content
    b = Database.load(path).items[u].attachments[0]
    assert b.link == str(f.resolve()) and b.read() == b"hostname a\n"
    f.write_bytes(b"hostname b\n")                         # edits show through
    assert b.text() == "hostname b\n"
    f.unlink()
    assert not b.exists and b.size == 0 and b.text() is None and b.sha256 == ""
    assert Database.load(path).items[u].attachments[0].link  # a missing file still loads


def test_link_open_embed_and_remove(win, tmp_path, monkeypatch):
    from PySide6.QtGui import QDesktopServices
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url.toLocalFile()))
    w = win
    f = tmp_path / "notes.cfg"
    f.write_bytes(b"v1\n")
    u = uid(w, "node-2")
    w._select(w.model.index_for(u))
    p = w.details
    p.attach_files([str(f)], link=True)
    a = w.model.db.items[u].attachments[0]
    assert a.is_link and w.undo_stack.undoText() == "Link 1 File"
    assert "(missing)" not in p.att_list.item(0).text() and p.preview.toPlainText() == "v1\n"
    assert p.btn_embed.isVisibleTo(p) and p.btn_embed.isEnabled()

    p.open_attachment()
    from pathlib import Path
    assert [Path(x) for x in opened] == [f.resolve()]   # the real file, not a copy

    p.embed_attachment()
    b = w.model.db.items[u].attachments[0]
    assert not b.is_link and b.data == b"v1\n" and b.name == "notes.cfg"
    assert not p.btn_embed.isVisibleTo(p)
    w.undo_stack.undo()
    assert w.model.db.items[u].attachments[0].is_link

    f.unlink()
    p._load_attachments()
    assert "(missing)" in p.att_list.item(0).text()
    assert not p.btn_open.isEnabled() and not p.btn_embed.isEnabled()
    p.remove_attachment()
    assert w.model.db.items[u].attachments == []


def test_alt_drop_links_instead_of_embedding(win, tmp_path):
    from PySide6.QtCore import QMimeData, QPointF, QUrl
    from PySide6.QtGui import QDropEvent
    w = win
    f = tmp_path / "x.txt"
    f.write_text("x")
    u = uid(w, "Alpha")
    w._select(w.model.index_for(u))
    lst = w.details.att_list
    for mods, expect_link in ((Qt.KeyboardModifier.NoModifier, False),
                              (Qt.KeyboardModifier.AltModifier, True)):
        md = QMimeData()
        md.setUrls([QUrl.fromLocalFile(str(f))])
        ev = QDropEvent(QPointF(5, 5), Qt.DropAction.CopyAction, md,
                        Qt.MouseButton.LeftButton, mods)
        lst.dropEvent(ev)
        assert w.model.db.items[u].attachments[-1].is_link is expect_link


def _wait_for(app, cond, ms=5000):
    import time
    end = time.monotonic() + ms / 1000
    while time.monotonic() < end:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.02)
    return False


def test_saving_an_opened_copy_updates_the_attachment(win, app, monkeypatch):
    from PySide6.QtGui import QDesktopServices
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url.toLocalFile()))
    w = win
    u = uid(w, "node-10")
    w._do("att", lambda: w.model.add_attachment(u, Attachment("cfg.txt", b"old\n")))
    w._select(w.model.index_for(u))
    w.details.open_attachment()
    copy_path = opened[0]
    from pathlib import Path
    assert Path(copy_path).read_bytes() == b"old\n"

    # The other app saves the copy by writing a new file and renaming it over the old one.
    tmp = Path(copy_path + ".swp")
    tmp.write_bytes(b"new\n")
    import os
    os.replace(tmp, copy_path)
    assert _wait_for(app, lambda: w.model.db.items[u].attachments[0].data == b"new\n")
    att = w.model.db.items[u].attachments[0]
    assert att.name == "cfg.txt" and w.undo_stack.undoText() == "Update Attachment “cfg.txt”"
    assert "Saved changes" in w.statusBar().currentMessage()

    # A second save is picked up too (the watch survived the rename).
    Path(copy_path).write_bytes(b"newer\n")
    assert _wait_for(app, lambda: w.model.db.items[u].attachments[0].data == b"newer\n")
    w.undo_stack.undo()
    assert w.model.db.items[u].attachments[0].data == b"new\n"


def test_saved_copy_of_a_removed_attachment_changes_nothing(win, app, monkeypatch):
    from pathlib import Path
    from PySide6.QtGui import QDesktopServices
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url.toLocalFile()))
    w = win
    u = uid(w, "node-1")
    w._do("att", lambda: w.model.add_attachment(u, Attachment("a.txt", b"1")))
    w._select(w.model.index_for(u))
    w.details.open_attachment()
    w._do("rm", lambda: w.model.remove_attachment(u, 0))
    count = w.undo_stack.count()
    Path(opened[0]).write_bytes(b"2")
    assert _wait_for(app, lambda: "Not saved" in w.statusBar().currentMessage())
    assert w.undo_stack.count() == count and w.model.db.items[u].attachments == []


def test_polling_catches_a_save_the_watcher_misses(win, app, monkeypatch):
    """Simulates Windows, where the file watcher can miss a rename-over save."""
    from pathlib import Path
    from PySide6.QtGui import QDesktopServices
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url.toLocalFile()))
    w = win
    copies = w.details.opened
    copies._watcher.fileChanged.disconnect(copies._changed)  # the watcher sees nothing
    u = uid(w, "node-2")
    w._do("att", lambda: w.model.add_attachment(u, Attachment("c.txt", b"one")))
    w._select(w.model.index_for(u))
    w.details.open_attachment()
    tmp = Path(opened[0] + ".tmp")
    tmp.write_bytes(b"two")
    os.replace(tmp, opened[0])
    assert _wait_for(app, lambda: w.model.db.items[u].attachments[0].data == b"two")
    count = w.undo_stack.count()
    os.utime(opened[0])  # touched but not changed: no new undo step
    _wait_for(app, lambda: False, ms=1600)
    assert w.undo_stack.count() == count


# ------------------------------------------------------ multi-row cell editing
def _edit_cell(w, name, key, text):
    """Open the real cell editor on row ``name``, type ``text``, commit it."""
    from PySide6.QtWidgets import QStyleOptionViewItem
    pix = w.proxy.mapFromSource(w.model.index_for(uid(w, name)))
    pix = pix.siblingAtColumn(col_of(w, key))
    ed = w.delegate.createEditor(w.view.viewport(), QStyleOptionViewItem(), pix)
    w.delegate.setEditorData(ed, pix)
    if hasattr(ed, "setCurrentText"):
        ed.setCurrentText(text)
    else:
        ed.setText(text)
    w.delegate.setModelData(ed, w.proxy, pix)
    return ed


def test_cell_edit_applies_to_all_selected_rows(win):
    w = win
    names = ["node-10", "node-2", "node-1"]
    w._select_many([uid(w, n) for n in names])
    ed = _edit_cell(w, "node-2", "vendor", "Dell")
    assert ed.placeholderText() == "Applies to 3 selected rows"
    db = w.model.db
    assert [db.items[uid(w, n)].values.get("vendor") for n in names] == ["Dell"] * 3
    assert db.items[uid(w, "Node-3")].values.get("vendor") is None   # not selected
    assert w.undo_stack.undoText() == "Edit Vendor (3 Items)"
    w.undo_stack.undo()
    assert [db.items[uid(w, n)].values.get("vendor") for n in names] == [None] * 3


def test_unchanged_cell_edit_does_not_copy_to_other_rows(win):
    w = win
    a, b = uid(w, "node-10"), uid(w, "node-2")
    w._select_many([a, b])
    count = w.undo_stack.count()
    _edit_cell(w, "node-10", "cost", "5")     # node-10 already costs 5; node-2 costs 300
    assert w.model.db.items[b].values["cost"] == 300 and w.undo_stack.count() == count


def test_choice_number_and_bad_value_in_multi_edit(win, monkeypatch):
    w = win
    names = ["node-10", "node-2"]
    w._select_many([uid(w, n) for n in names])
    _edit_cell(w, "node-10", "status", "Retired")
    _edit_cell(w, "node-10", "cost", "42")
    db = w.model.db
    assert [db.items[uid(w, n)].values.get("status") for n in names] == ["Retired"] * 2
    assert [db.items[uid(w, n)].values.get("cost") for n in names] == [42, 42]
    count = w.undo_stack.count()
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: None)
    _edit_cell(w, "node-10", "cost", "lots")  # invalid: falls back to the one-cell path
    assert [db.items[uid(w, n)].values.get("cost") for n in names] == [42, 42]
    assert w.undo_stack.count() == count


def test_single_selection_edits_one_cell(win):
    w = win
    w._select(w.model.index_for(uid(w, "node-1")))
    ed = _edit_cell(w, "node-1", "vendor", "HPE")
    assert ed.placeholderText() == ""
    assert w.model.db.items[uid(w, "node-1")].values["vendor"] == "HPE"
    assert w.undo_stack.undoText() == "Edit Vendor"


def test_editing_an_unselected_row_edits_only_that_row(win):
    w = win
    w._select_many([uid(w, "node-10"), uid(w, "node-2")])
    _edit_cell(w, "Alpha", "vendor", "Cisco")
    db = w.model.db
    assert db.items[uid(w, "Alpha")].values["vendor"] == "Cisco"
    assert db.items[uid(w, "node-10")].values.get("vendor") is None


def test_typing_in_a_multi_selection_with_real_keys(win, app):
    from PySide6.QtCore import QItemSelectionModel
    from PySide6.QtTest import QTest
    w = win
    w.show()
    names = ["node-10", "node-2", "Node-3"]
    w._select_many([uid(w, n) for n in names])
    cur = w.proxy.mapFromSource(w.model.index_for(uid(w, "node-2"))).siblingAtColumn(
        col_of(w, "location"))
    w.view.selectionModel().setCurrentIndex(cur, QItemSelectionModel.SelectionFlag.NoUpdate)
    w.view.setFocus()
    app.processEvents()
    QTest.keyClick(w.view, "R")              # the first key opens the editor
    app.processEvents()
    editor = app.focusWidget()
    QTest.keyClicks(editor, "ack B")         # the keyboard now types into the editor
    assert editor is not w.view and "3 selected rows" in editor.toolTip()
    QTest.keyClick(editor, Qt.Key.Key_Return)
    app.processEvents()
    db = w.model.db
    assert [db.items[uid(w, n)].values.get("location") for n in names] == ["Rack B"] * 3
    assert w.undo_stack.undoText() == "Edit Location (3 Items)"
