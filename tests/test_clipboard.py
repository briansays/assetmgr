"""Copy and paste: the clipboard format (no Qt) and the table actions (headless Qt)."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from PySide6.QtCore import QItemSelectionModel, QSettings
from PySide6.QtWidgets import QApplication

from assetmgr.clipboard import cell_text, header_mapping, parse_cell, parse_tsv, to_tsv
from assetmgr.model import ColumnDef, ColumnType, Database, default_columns
from assetmgr.ui.main_window import MainWindow


# ----------------------------------------------------------- clipboard format
def test_tsv_round_trip_with_tabs_quotes_and_line_breaks():
    rows = [["a", "two\nlines", 'say "hi"', "tab\there", ""]]
    assert parse_tsv(to_tsv(rows)) == rows


def test_parse_plain_column_and_excel_style_text():
    assert parse_tsv("one\ntwo\n") == [["one"], ["two"]]
    assert parse_tsv("solo") == [["solo"]]
    assert parse_tsv("a\tb\r\nc\td\r\n") == [["a", "b"], ["c", "d"]]   # Excel on Windows
    assert parse_tsv('"multi\nline"\tx\n') == [["multi\nline", "x"]]  # quoted cell
    assert parse_tsv("") == []


def test_cell_text_keeps_every_digit_and_parse_reads_it_back():
    num = ColumnDef("n", "N", ColumnType.NUMBER)
    assert num.format(1234567.89) == "1.23457e+06"           # the display is shortened
    assert parse_cell(num, cell_text(num, 1234567.89)) == 1234567.89
    assert parse_cell(num, "1,200.50") == 1200.5             # spreadsheet thousands
    flag = ColumnDef("f", "F", ColumnType.BOOL)
    assert parse_cell(flag, cell_text(flag, True)) is True
    assert parse_cell(flag, cell_text(flag, False)) is False
    date = ColumnDef("d", "D", ColumnType.DATE)
    assert parse_cell(date, "2027-03-01") == "2027-03-01"
    with pytest.raises(ValueError):
        parse_cell(date, "next week")
    assert parse_cell(num, "") is None


def test_header_mapping():
    cols = default_columns()
    assert header_mapping(["Description", "vendor", "Color"], cols) == {0: "description", 1: "vendor"}
    assert header_mapping(["Dell", "R760"], cols) is None
    assert header_mapping(["Description", "x", "y", "z"], cols) is None  # 1 of 4: data


# --------------------------------------------------------------- table actions
@pytest.fixture(scope="module")
def app(tmp_path_factory):
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope,
                      str(tmp_path_factory.mktemp("clip-settings")))
    a = QApplication.instance() or QApplication([])
    a.setOrganizationName("AssetMgrTest")
    a.setApplicationName("AssetMgrTest")
    return a


@pytest.fixture
def win(app):
    db = Database()
    db.add_column(ColumnDef("cost", "Cost", ColumnType.NUMBER))
    rack = db.add_item(values={"description": "Rack"}).uid
    for name, vendor, cost in (("a", "Dell", 5), ("b", "HPE", 1234567.89), ("c", None, None)):
        db.add_item(rack, values={"description": name,
                                  **({"vendor": vendor} if vendor else {}),
                                  **({"cost": cost} if cost else {})})
    db.add_item(values={"description": "d"})
    w = MainWindow()
    w.model.set_database(db)
    w.view.expandAll()
    yield w
    w.setWindowModified(False)
    w.close()


def uid(w, name):
    return next(u for u, it in w.model.db.items.items() if it.values.get("description") == name)


def focus(w, name, key, also=()):
    """Select ``name`` (plus ``also``) and make ``key`` the current column."""
    w._select_many([uid(w, n) for n in (name, *also)])
    col = [w.model.column_def(i).key for i in range(w.model.columnCount())].index(key)
    ix = w.proxy.mapFromSource(w.model.index_for(uid(w, name))).siblingAtColumn(col)
    w.view.selectionModel().setCurrentIndex(ix, QItemSelectionModel.SelectionFlag.NoUpdate)


def clip():
    return QApplication.clipboard()


def vals(w, key, names):
    return [w.model.db.items[uid(w, n)].values.get(key) for n in names]


def test_copy_one_cell_and_a_column_of_selected_rows(win):
    focus(win, "a", "vendor")
    win.copy_cells()
    assert clip().text() == "Dell"
    focus(win, "a", "cost", also=["b", "c"])
    win.copy_cells()
    assert parse_tsv(clip().text()) == [["5"], ["1234567.89"], [""]]


def test_paste_one_value_into_all_selected_rows(win):
    clip().setText("Supermicro")
    focus(win, "a", "vendor", also=["b", "c"])
    win.paste_cells()
    assert vals(win, "vendor", "abc") == ["Supermicro"] * 3
    assert win.undo_stack.undoText() == "Paste (3 Cells)"
    win.undo_stack.undo()
    assert vals(win, "vendor", "abc") == ["Dell", "HPE", None]


def test_paste_a_block_fills_down_and_right(win):
    clip().setText("Lenovo\tSR650\nCisco\tC9300\n")
    focus(win, "b", "vendor")
    win.paste_cells()
    # Vendor and the next column the table shows (Part Number) for b and c.
    assert vals(win, "vendor", "bc") == ["Lenovo", "Cisco"]
    assert vals(win, "part_number", "bc") == ["SR650", "C9300"]
    assert vals(win, "vendor", "a") == ["Dell"]


def test_paste_skips_bad_values_and_reports_missing_rows(win):
    clip().setText("10\nlots\n30\n40\n50\n60\n")
    focus(win, "a", "cost")
    win.paste_cells()
    # Rows shown from a: a, b, c, d -> 10, (bad), 30, 40; two lines have no row.
    assert vals(win, "cost", ["a", "b", "c", "d"]) == [10, 1234567.89, 30, 40]
    msg = win.statusBar().currentMessage()
    assert "1 value did not fit" in msg and "2 lines had no row" in msg


def test_copy_rows_then_paste_over_rows_skips_the_header(win):
    focus(win, "a", "description")
    win.copy_rows()
    rows = parse_tsv(clip().text())
    assert rows[0][0] == "Description" and rows[1][0] == "a"
    d = uid(win, "d")
    focus(win, "d", "description")
    win.paste_cells()
    # Row a's data, header row left out: d now has a's description and vendor.
    assert win.model.db.items[d].values["description"] == "a"
    assert win.model.db.items[d].values["vendor"] == "Dell"
    assert "Description" not in [it.values.get("description") for it in win.model.db.items.values()]


def test_paste_as_new_items_with_and_without_header(win):
    focus(win, "a", "description")
    clip().setText("Vendor\tDescription\tCost\nArista\tswitch-1\t1,500\nJuniper\tfw-1\tlots\n")
    win.paste_new_items()
    db = win.model.db
    s1, f1 = uid(win, "switch-1"), uid(win, "fw-1")
    assert db.items[s1].values == {"vendor": "Arista", "description": "switch-1", "cost": 1500}
    assert db.items[f1].values == {"vendor": "Juniper", "description": "fw-1"}
    assert db.items[s1].parent == uid(win, "Rack")                    # after a, same level
    assert db.children(uid(win, "Rack"))[1:3] == [s1, f1]
    assert win.undo_stack.undoText() == "Paste 2 New Items"
    assert set(win._selected_uids()) == {s1, f1}
    win.undo_stack.undo()
    assert s1 not in db.items

    clip().setText("e\t\tLicense\n")     # no header: the columns as the table shows them
    win.paste_new_items()
    e = win.model.db.items[uid(win, "e")]
    assert e.values == {"description": "e", "item_type": "License"}


def test_shortcuts_belong_to_the_table(win):
    from PySide6.QtCore import Qt
    assert win.a_copy.shortcutContext() == Qt.ShortcutContext.WidgetWithChildrenShortcut
    assert win.a_copy in win.view.actions() and win.a_paste in win.view.actions()
