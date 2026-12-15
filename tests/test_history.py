"""Change history for each item (headless Qt)."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QMessageBox

from assetmgr.model import Attachment, ColumnDef, ColumnType, Database
from assetmgr.ui.detail_panel import describe_change
from assetmgr.ui.main_window import MainWindow


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope,
                      str(tmp_path_factory.mktemp("hist-settings")))
    a = QApplication.instance() or QApplication([])
    a.setOrganizationName("AssetMgrTest")
    a.setApplicationName("AssetMgrTest")
    return a


@pytest.fixture
def win(app, monkeypatch):
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    db = Database()
    rack = db.add_item(values={"description": "Rack"}).uid
    db.add_item(rack, values={"description": "node", "vendor": "HPE"})
    db.add_item(values={"description": "Shelf"})
    w = MainWindow()
    w.theme.apply_settings(w.theme.settings.copy(history_name="Dana"))
    w.model.set_database(db)
    w.view.expandAll()
    yield w
    w.theme.apply_settings(w.theme.settings.copy(history_name=""))
    w.setWindowModified(False)
    w.close()


def uid(w, name):
    return next(u for u, it in w.model.db.items.items() if it.values.get("description") == name)


def history(w, name):
    return w.model.db.items[uid(w, name)].history


def test_each_kind_of_change_is_recorded(win):
    w, m = win, win.model
    node, shelf = uid(w, "node"), uid(w, "Shelf")
    w._do("v", lambda: m.set_value(node, "vendor", "Dell"))
    w._do("mv", lambda: m.move_item(node, shelf, 0))
    w._do("hide", lambda: m.set_hidden([node], True))
    w._do("unhide", lambda: m.set_hidden([node], False))
    w._do("att", lambda: m.add_attachment(node, Attachment("cfg", b"x")))
    w._do("ren", lambda: m.rename_attachment(node, 0, "cfg.txt"))
    w._do("upd", lambda: m.replace_attachment(node, 0, Attachment("cfg.txt", b"y")))
    w._do("rm", lambda: m.remove_attachment(node, 0))
    h = history(w, "node")
    assert [e["what"] for e in h] == ["edit", "move", "hide", "unhide", "attach", "rename",
                                      "update", "detach"]
    assert all(e["by"] == "Dana" and len(e["at"]) == 19 for e in h)
    assert h[0] == {**h[0], "field": "vendor", "old": "HPE", "new": "Dell"}
    db = m.db
    words = [describe_change(db, e) for e in h]
    assert words[0] == "Vendor: “HPE” → “Dell”"
    assert words[1] == "Moved from Rack to Shelf"
    assert words[4:] == ["Attached “cfg”", "Renamed attachment “cfg” to “cfg.txt”",
                         "Updated attachment “cfg.txt”", "Removed attachment “cfg.txt”"]


def test_new_and_duplicated_items_start_their_own_history(win):
    w = win
    w._select(w.model.index_for(uid(w, "node")))
    w.add_item()
    new = w._current_uid()
    assert [e["what"] for e in w.model.db.items[new].history] == ["create"]
    w._select(w.model.index_for(uid(w, "Rack")))
    w.duplicate_item()
    copy_uid = w._current_uid()
    h = w.model.db.items[copy_uid].history
    assert len(h) == 1 and h[0]["source"] == uid(w, "Rack")
    assert describe_change(w.model.db, h[0]) == "Created as a copy of Rack"
    # The copy's sub-items do not copy the originals' history.
    node_copy = w.model.db.children(copy_uid)[0]
    assert w.model.db.items[node_copy].history == []


def test_undo_removes_entries_and_redo_restores_them(win):
    w, m = win, win.model
    node = uid(w, "node")
    w._do("v", lambda: m.set_value(node, "vendor", "Dell"))
    assert len(m.db.items[node].history) == 1
    w.undo_stack.undo()
    assert m.db.items[node].history == []
    w.undo_stack.redo()
    assert m.db.items[node].history[0]["new"] == "Dell"


def test_delete_and_undo_keeps_the_history(win):
    w, m = win, win.model
    node = uid(w, "node")
    w._do("v", lambda: m.set_value(node, "vendor", "Dell"))
    w._select(m.index_for(node))
    w.delete_items()
    assert node not in m.db.items
    w.undo_stack.undo()
    assert [e["what"] for e in m.db.items[node].history] == ["edit"]


def test_history_is_saved_and_loaded(win, tmp_path):
    w, m = win, win.model
    node = uid(w, "node")
    w._do("v", lambda: m.set_value(node, "vendor", "Dell"))
    m.db.save(tmp_path / "h.amdb")
    loaded = Database.load(tmp_path / "h.amdb")
    assert loaded.items[node].history == m.db.items[node].history
    assert "history" not in [k for it in loaded.to_dict()["items"]
                             if it["uid"] == uid(w, "Shelf") for k in it]  # none: not written


def test_detail_panel_shows_newest_first(win):
    w, m = win, win.model
    node = uid(w, "node")
    m.db.add_column(ColumnDef("cost", "Cost", ColumnType.NUMBER))
    m.columns_changed()
    w._select(m.index_for(node))
    w._do("a", lambda: m.set_value(node, "cost", 5))
    w._do("b", lambda: m.set_value(node, "cost", 7))
    tree = w.details.history
    assert tree.topLevelItemCount() == 2
    assert tree.topLevelItem(0).text(2) == "Cost: “5” → “7”"
    assert tree.topLevelItem(0).text(1) == "Dana"
    assert w.details.history_box.title() == "History (2)"
    w.undo_stack.undo()
    assert tree.topLevelItemCount() == 1   # follows undo at once
    w._select_many([node, uid(w, "Shelf")])
    assert not w.details.history_box.isVisibleTo(w.details)


def test_login_name_is_used_without_a_preference(win):
    w, m = win, win.model
    w.theme.apply_settings(w.theme.settings.copy(history_name=""))
    from assetmgr.ui.tree_model import _login_name
    node = uid(w, "node")
    w._do("v", lambda: m.set_value(node, "vendor", "Dell"))
    assert m.db.items[node].history[-1]["by"] == _login_name()


# ------------------------------------------------- history across items
import datetime as dt  # noqa: E402

from assetmgr.history import (  # noqa: E402
    HISTORY_HEADERS,
    collect,
    export_history_csv,
    export_history_xlsx,
    filter_rows,
    people,
)


def _history_db():
    db = Database()
    a = db.add_item(values={"description": "Server", "vendor": "HPE"})
    b = db.add_item(values={"description": "Switch"})
    a.history = [
        {"at": "2026-11-01T09:00:00", "by": "Dana", "what": "create"},
        {"at": "2026-12-10T10:00:00", "by": "Lee", "what": "edit", "field": "vendor",
         "old": "Dell", "new": "HPE"},
    ]
    b.history = [
        {"at": "2026-12-01T08:00:00", "by": "Dana", "what": "hide"},
        {"at": "2026-12-01T08:00:00", "by": "Dana", "what": "unhide"},
    ]
    return db, a.uid, b.uid


def test_collect_is_newest_first_and_keeps_order_within_a_second():
    db, a, b = _history_db()
    rows = collect(db)
    assert [(r.uid, r.entry["what"]) for r in rows] == [
        (a, "edit"), (b, "unhide"), (b, "hide"), (a, "create")]
    assert rows[0].item == "Server" and rows[0].change == "Vendor: “Dell” → “HPE”"
    assert [r.uid for r in collect(db, [b, "AM-99999"])] == [b, b]
    assert people(rows) == ["Dana", "Lee"]


def test_filter_by_person_dates_and_text():
    db, a, b = _history_db()
    rows = collect(db)
    assert len(filter_rows(rows, person="Dana")) == 3
    dec = filter_rows(rows, start=dt.date(2026, 12, 1), end=dt.date(2026, 12, 1))
    assert [r.entry["what"] for r in dec] == ["unhide", "hide"]   # end day included
    assert len(filter_rows(rows, start=dt.date(2026, 12, 2))) == 1
    assert [r.uid for r in filter_rows(rows, text="  switch ")] == [b, b]
    assert [r.entry["what"] for r in filter_rows(rows, text="dell")] == ["edit"]
    assert filter_rows(rows, person="Lee", text="hidden") == []


def test_export_history_csv_and_xlsx(tmp_path):
    import csv

    from openpyxl import load_workbook
    db, a, _b = _history_db()
    rows = collect(db)
    assert export_history_csv(db, rows, tmp_path / "h.csv") == 4
    with open(tmp_path / "h.csv", encoding="utf-8-sig", newline="") as f:
        got = list(csv.reader(f))
    assert got[0] == HISTORY_HEADERS
    assert got[1] == ["2026-12-10 10:00:00", "Lee", a, "Server", "Vendor: “Dell” → “HPE”",
                      "edit", "Vendor", "Dell", "HPE"]
    assert export_history_xlsx(db, rows, tmp_path / "h.xlsx") == 4
    ws = load_workbook(tmp_path / "h.xlsx").active
    assert [c.value for c in ws[1]] == HISTORY_HEADERS
    assert ws.cell(2, 1).value == dt.datetime(2026, 12, 10, 10, 0)
    assert ws.max_row == 5


def test_history_window_filters_follows_changes_and_exports(win, monkeypatch, tmp_path):
    w, m = win, win.model
    node, shelf = uid(w, "node"), uid(w, "Shelf")
    w._do("v", lambda: m.set_value(node, "vendor", "Dell"))
    w._do("v", lambda: m.set_value(shelf, "vendor", "HPE"))
    w.show_history()
    dlg = w._history_dialog
    assert dlg.list.topLevelItemCount() == 2
    assert dlg.list.topLevelItem(0).text(3) == "Shelf"
    assert [dlg.person.itemText(i) for i in range(dlg.person.count())] == ["Everyone", "Dana"]
    dlg.text.setText("node")
    assert dlg.list.topLevelItemCount() == 1 and dlg.summary.text() == "1 of 2 changes"
    dlg.clear_filters()
    w._select(m.index_for(shelf))
    dlg.selected_only.setChecked(True)
    assert [r.uid for r in dlg.shown_rows] == [shelf]
    dlg.clear_filters()
    # A new change shows after the dialog's short refresh delay.
    w._do("v", lambda: m.set_value(node, "vendor", "Lenovo"))
    dlg._timer.timeout.emit()
    assert dlg.list.topLevelItemCount() == 3
    w.undo_stack.undo()
    dlg._timer.timeout.emit()
    assert dlg.list.topLevelItemCount() == 2
    # Double-click shows the item; export writes the shown rows.
    dlg._show_item(dlg.list.topLevelItem(1), 0)
    assert w._current_uid() == node
    dlg.text.setText("shelf")
    out = tmp_path / "x.csv"
    monkeypatch.setattr(w, "_save_name", lambda *a, **k: str(out))
    dlg._export(dlg.shown_rows, "csv")
    assert out.read_text(encoding="utf-8-sig").count("\n") == 2   # header + 1 row
