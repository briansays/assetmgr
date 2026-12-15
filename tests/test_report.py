"""Print List: the report HTML, the dialog and the PDF."""

import datetime as dt
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QApplication

from assetmgr.model import ColumnDef, ColumnType, Database
from assetmgr.report import report_html

TODAY = dt.date(2026, 12, 15)


def _db():
    db = Database()
    db.add_column(ColumnDef("cost", "Cost", ColumnType.NUMBER))
    rack = db.add_item(values={"description": "Rack <A>", "cost": 1200}).uid
    node = db.add_item(rack, values={"description": "Node", "expiration": "2026-12-01",
                                     "notes": "line 1\nline 2"}).uid
    lic = db.add_item(values={"description": "License", "expiration": "2026-12-20"}).uid
    db.items[lic].hidden = True
    return db, rack, node, lic


def test_html_has_columns_rows_indent_and_colors():
    db, rack, node, lic = _db()
    entries = [(it.uid, d) for it, d in db.walk()]
    html = report_html(db, entries, ["description", "expiration", "cost", "notes"], "Lab",
                       ["Search: “x”"], today=TODAY, expired_color="#ff0000",
                       expiring_color="#ffff00", warning_days=30)
    assert "<h2" in html and ">Lab</h2>" in html
    assert "Printed 2026-12-15 · 3 items · Search: “x”" in html
    assert "<th align='left' width='" in html and ">Expiration</th>" in html
    assert "Rack &lt;A&gt;" in html                            # escaped
    assert "padding-left:17px" in html                         # Node is one level down
    assert "bgcolor='#ff0000' style='white-space:nowrap'>2026-12-01" in html  # expired
    assert "bgcolor='#ffff00' style='white-space:nowrap'>2026-12-20" in html  # soon
    assert "expires within 30 days" in html
    assert "line 1<br>line 2" in html
    assert "align='right' style='white-space:nowrap'>1200</td>" in html
    assert "<i>License</i>" in html                            # hidden item in italics
    assert "<thead>" in html                                   # repeats on each page


def test_html_with_no_items():
    db, *_ = _db()
    html = report_html(db, [], ["description"], "Empty", today=TODAY)
    assert "There are no items to print." in html and "0 items" in html
    assert "expired" not in html


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope,
                      str(tmp_path_factory.mktemp("rep-settings")))
    a = QApplication.instance() or QApplication([])
    a.setOrganizationName("AssetMgrTest")
    a.setApplicationName("AssetMgrTest")
    return a


def test_dialog_preview_and_pdf(app, tmp_path):
    from assetmgr.ui.report_dialog import ReportDialog, save_pdf
    db, rack, node, lic = _db()
    entries = [(it.uid, d) for it, d in db.walk()] * 40        # enough for several pages
    dlg = ReportDialog(db, lambda _s: entries, lambda _s: [], "Lab", False)
    assert dlg.pages > 1 and "120 items" in dlg.info.text()
    assert not dlg.btn_prev.isEnabled() and dlg.btn_next.isEnabled()
    dlg.btn_next.click()
    assert dlg.page == 1 and dlg.btn_prev.isEnabled()
    assert not dlg.scope.model().item(1).isEnabled()          # no selection
    for i in range(dlg.columns.count()):                       # no columns: nothing to print
        dlg.columns.item(i).setCheckState(dlg.columns.item(i).checkState().Unchecked)
    assert not dlg.btn_pdf.isEnabled() and not dlg.btn_print.isEnabled()
    dlg.columns.item(0).setCheckState(dlg.columns.item(0).checkState().Checked)
    assert dlg.keys() == ["description"] and dlg.btn_pdf.isEnabled()
    out = tmp_path / "list.pdf"
    save_pdf(out, dlg.document(), dlg.page_layout(), "Lab")
    assert out.read_bytes().startswith(b"%PDF")


def test_window_scopes_follow_the_table(app):
    from assetmgr.ui.main_window import MainWindow
    from assetmgr.ui.report_dialog import ALL, SELECTED, SHOWN
    db, rack, node, lic = _db()
    w = MainWindow()
    w.model.set_database(db)
    assert w._report_entries(SHOWN) == [(rack, 0), (node, 1)]  # hidden License not shown
    assert w._report_entries(ALL) == [(rack, 0), (node, 1), (lic, 0)]
    assert w._report_notes(ALL) == ["Includes hidden items"]
    w._select(w.model.index_for(node))
    assert w._report_entries(SELECTED) == [(node, 0)]          # depth starts at 0
    w.search.setText("node")
    assert w._report_entries(SHOWN) == [(rack, 0), (node, 1)]  # parents of a match stay
    assert w._report_notes(SHOWN) == ["Search: “node”"]
    w.search.clear()
    w.set_sort("description", Qt.SortOrder.DescendingOrder)
    assert w._report_notes(SHOWN) == ["Sorted by Description ↓"]
    assert w.a_report.shortcut().toString() == "Ctrl+Shift+P"
    w.setWindowModified(False)
    w.undo_stack.setClean()
    w.close()
