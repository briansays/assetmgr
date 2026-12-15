"""Totals by group."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from assetmgr.model import ColumnDef, ColumnType, Database
from assetmgr.totals import ALL, NO_SUB_ITEMS, TOP_LEVEL, compute_totals, items_in_scope


def _db():
    db = Database()
    db.add_column(ColumnDef("cost", "Cost", ColumnType.NUMBER))
    db.add_column(ColumnDef("qty", "Qty", ColumnType.NUMBER))
    rack = db.add_item(values={"description": "Rack", "location": "Lab", "cost": 1000}).uid
    db.add_item(rack, values={"description": "Node", "location": "lab ", "cost": 250.5,
                              "qty": 2})
    db.add_item(values={"description": "Spare", "location": "Store", "cost": 99})
    db.add_item(values={"description": "Cable"})
    return db


def test_scopes():
    db = _db()
    names = lambda uids: [db.items[u].values["description"] for u in uids]  # noqa: E731
    assert names(items_in_scope(db, ALL)) == ["Rack", "Node", "Spare", "Cable"]
    assert names(items_in_scope(db, TOP_LEVEL)) == ["Rack", "Spare", "Cable"]
    assert names(items_in_scope(db, NO_SUB_ITEMS)) == ["Node", "Spare", "Cable"]
    some = items_in_scope(db, ALL)[1:3]
    assert names(items_in_scope(db, ALL, only=some)) == ["Node", "Spare"]


def test_groups_and_sums():
    db = _db()
    rows, total = compute_totals(db, items_in_scope(db), "location", ["cost", "qty"])
    assert [(r.group, r.count, r.sums["cost"]) for r in rows] == [
        ("Lab", 2, 1250.5), ("Store", 1, 99), ("(empty)", 1, 0)]   # case and spaces join
    assert rows[0].sums["qty"] == 2
    assert (total.count, total.sums["cost"]) == (4, 1349.5)
    rows, total = compute_totals(db, items_in_scope(db, NO_SUB_ITEMS), None, ["cost"])
    assert [(r.group, r.count, r.sums["cost"]) for r in rows] == [("All items", 3, 349.5)]


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope,
                      str(tmp_path_factory.mktemp("tot-settings")))
    a = QApplication.instance() or QApplication([])
    a.setOrganizationName("AssetMgrTest")
    a.setApplicationName("AssetMgrTest")
    return a


def test_dialog(app):
    from assetmgr.ui.main_window import MainWindow
    from assetmgr.ui.totals_dialog import TotalsDialog
    w = MainWindow()
    w.model.set_database(_db())
    w.search.setText("node")                 # the table shows Node (and its parent)
    d = TotalsDialog(w.model, lambda: [u for u in w.model.db.items
                                       if w.proxy.mapFromSource(
                                           w.model.index_for(u)).isValid()])
    assert d.group.currentData() == "location"
    assert d.headers == ["Location", "Items", "Cost", "Qty"]
    assert d.table.topLevelItemCount() == 3
    assert d.table.topLevelItem(0).text(2) == "1,250.5"
    assert d.total.text() == "Total: 4 items, Cost 1,349.5, Qty 2"
    d.shown_only.setChecked(True)
    assert d.grand.count == 2
    d.scope.setCurrentIndex(d.scope.findData(NO_SUB_ITEMS))
    assert d.grand.count == 1
    d.sums.item(1).setCheckState(d.sums.item(1).checkState().Unchecked)
    d.table.sortByColumn(2, d.table.header().sortIndicatorOrder().DescendingOrder)
    assert d.table_rows() == [["Location", "Items", "Cost"], ["lab", "1", "250.5"],
                              ["Total", "1", "250.5"]]
    d.copy()
    assert QApplication.clipboard().text().startswith("Location\tItems\tCost\n")
    w.setWindowModified(False)
    w.close()
