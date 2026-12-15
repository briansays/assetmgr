"""Headless GUI tests (Qt offscreen platform)."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QSettings, Qt
from PySide6.QtTest import QAbstractItemModelTester
from PySide6.QtWidgets import QApplication, QToolBar, QWidgetAction

from assetmgr.model import Database
from assetmgr.ui.main_window import MainWindow
from assetmgr.ui.tree_model import AssetTreeModel, ChildCountRole


@pytest.fixture(scope="session")
def app(tmp_path_factory):
    # Keep tests away from the user's real settings.
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope,
                      str(tmp_path_factory.mktemp("settings")))
    a = QApplication.instance() or QApplication([])
    a.setOrganizationName("AssetMgrTest")
    a.setApplicationName("AssetMgrTest")
    return a


def build(db):
    s = db.add_item(values={"description": "Server"})
    db.add_item(s.uid, values={"description": "CPU"})
    db.add_item(s.uid, values={"description": "RAM"})
    db.add_item(values={"description": "Switch"})
    return s


def test_model_consistency_through_edits(app):
    db = Database()
    model = AssetTreeModel(db)
    QAbstractItemModelTester(model, QAbstractItemModelTester.FailureReportingMode.Fatal)
    s = build(db)
    model.set_database(db)
    assert model.rowCount() == 2
    sidx = model.index_for(s.uid)
    assert model.rowCount(sidx) == 2
    assert sidx.data(ChildCountRole) == 2

    new = model.add_item(s.uid)
    assert model.rowCount(sidx) == 3
    uid = model.uid_for(new)
    assert model.move_item(uid, None, 0)
    assert db.children(None)[0] == uid
    assert model.move_item(uid, None, 2)  # move down past both siblings
    assert db.children(None)[-1] == uid
    assert not model.move_item(s.uid, db.children(s.uid)[0], 0)  # into own child
    model.duplicate_item(s.uid)
    model.remove_item(s.uid)
    assert len(db.items) == 5  # Switch, moved item, duplicated Server + 2 subs

    ix = model.index(0, 0)
    assert model.setData(ix, "Renamed")
    assert ix.data() == "Renamed"
    exp_col = [model.column_def(i).key for i in range(model.columnCount())].index("expiration")
    assert not model.setData(model.index(0, exp_col), "not a date")


def test_main_window_operations(app, tmp_path):
    db = Database()
    build(db)
    path = tmp_path / "a.amdb"
    db.save(path)

    w = MainWindow(str(path))
    assert not w.isWindowModified()
    assert w.model.rowCount() == 2

    # select CPU and outdent it to top level, then indent back
    cpu_uid = db.children(db.children(None)[0])[0]
    w._select(w.model.index_for(cpu_uid))
    w.outdent()
    assert w.model.db.items[cpu_uid].parent is None
    w.indent()
    assert w.model.db.items[cpu_uid].parent is not None
    assert w.isWindowModified()

    w.search.setText("ram")
    assert w.proxy.rowCount() == 1  # only Server (ancestor of RAM) at top level
    w.search.clear()
    assert w.proxy.rowCount() == 2

    w.add_item()
    assert len(w.model.db.items) == 5
    w._hide_column("notes")
    assert "Notes" not in [w.model.column_def(i).label for i in range(w.model.columnCount())]

    assert w.save()
    assert not w.isWindowModified()
    assert len(Database.load(path).items) == 5
    w.setWindowModified(False)
    w.close()


def test_menus_and_theme(app):
    from assetmgr.ui.theme import ThemeMode, is_dark

    w = MainWindow()
    titles = [a.text().replace("&", "") for a in w.menuBar().actions()]
    assert titles == ["File", "Asset", "Help"]
    asset_menu = w.asset_menu
    assert w.menuBar().actions()[1] is asset_menu.menuAction()
    in_menu = set(asset_menu.actions())
    toolbar = w.findChild(QToolBar)
    for a in toolbar.actions():
        if a.text() and a not in (w.a_open, w.a_save) and not a.isSeparator() \
                and not isinstance(a, QWidgetAction):
            assert a in in_menu, a.text()
    assert all(not a.icon().isNull() for a, _ in w._action_icons)

    w.theme.set_mode(ThemeMode.DARK)
    assert is_dark() and w.theme_actions[ThemeMode.DARK].isChecked()
    w.toggle_theme()
    assert not is_dark() and w.theme.mode is ThemeMode.LIGHT
    assert QSettings().value("theme") == "light"
    w.close()


def test_preferences_apply_and_persist(app):
    from PySide6.QtGui import QPalette

    from assetmgr import model
    from assetmgr.ui.preferences import PreferencesDialog
    from assetmgr.ui.settings import AppSettings
    from assetmgr.ui.theme import system_font

    w = MainWindow()
    dlg = PreferencesDialog(w.theme.settings, w)
    dlg.applied.connect(w.theme.apply_settings)
    dlg.size_spin.setValue(17)
    dlg.system_font_check.setChecked(False)
    dlg.accent.set_color("#c026d3")
    dlg.alt_rows.setChecked(False)
    dlg.toolbar_combo.setCurrentIndex(dlg.toolbar_combo.findData("icons"))
    dlg.warning_spin.setValue(60)
    dlg.reopen_check.setChecked(False)
    dlg.accept()

    assert QApplication.font().pointSize() == 17
    assert QApplication.palette().color(QPalette.ColorRole.Highlight).name() == "#c026d3"
    assert not w.view.alternatingRowColors()
    assert w.toolbar.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly
    assert model.EXPIRY_WARNING_DAYS == 60

    saved = AppSettings.load()
    assert saved.font_size == 17 and saved.accent_color == "#c026d3"
    assert saved.reopen_last_file is False and saved.alternating_rows is False

    # Restore Defaults puts everything back, including the system font.
    dlg2 = PreferencesDialog(w.theme.settings, w)
    dlg2.applied.connect(w.theme.apply_settings)
    dlg2.buttons.button(dlg2.buttons.StandardButton.RestoreDefaults).click()
    dlg2.accept()
    assert AppSettings.load() == AppSettings()
    assert QApplication.font().pointSize() == system_font().pointSize()
    assert model.EXPIRY_WARNING_DAYS == 30
    w.close()


def test_settings_validation():
    from assetmgr.ui.settings import AppSettings

    s = AppSettings(theme="neon", font_size=500, expiry_warning_days=0,
                    toolbar_style="huge").validated()
    assert s.theme == "system" and s.font_size == 32
    assert s.expiry_warning_days == 1 and s.toolbar_style == "text_beside"


def test_column_widths_scale_with_font(app):
    w = MainWindow()
    base = w.model.column_def(0).width
    w.theme.apply_settings(w.theme.settings.copy(font_size=24))
    assert w.view.header().sectionSize(0) > base
    assert w.model.column_def(0).width == base  # stored width unchanged
    assert not w.isWindowModified()
    w.theme.apply_settings(w.theme.settings.copy(font_size=0))
    assert abs(w.view.header().sectionSize(0) - base) <= 1
    w.close()


def test_hide_unhide_and_toggle(app, tmp_path):
    from PySide6.QtCore import QItemSelection, QItemSelectionModel

    db = Database()
    server = build(db)
    cpu, ram = db.children(server.uid)
    switch = db.children(None)[1]
    w = MainWindow()
    w.a_show_hidden.setChecked(False)
    w._show_hidden_toggled()
    w.model.set_database(db)
    w.view.expandAll()

    # multi-select CPU and Switch, hide both
    sel = QItemSelection()
    for u in (cpu, switch):
        pix = w.proxy.mapFromSource(w.model.index_for(u))
        sel.select(pix, pix)
    w.view.selectionModel().select(
        sel, QItemSelectionModel.SelectionFlag.ClearAndSelect
        | QItemSelectionModel.SelectionFlag.Rows)
    assert w.a_hide.isEnabled()
    w.hide_selected()
    assert db.items[cpu].hidden and db.items[switch].hidden
    assert w.proxy.rowCount() == 1
    assert w.proxy.rowCount(w.proxy.mapFromSource(w.model.index_for(server.uid))) == 1
    assert w.isWindowModified()
    assert "2 hidden (not shown)" in w.status_label.text()

    # hiding a parent hides its sub-items, even if a search matches a sub-item
    w._select(w.model.index_for(server.uid))
    w.hide_selected()
    assert w.proxy.rowCount() == 0
    w.search.setText("ram")
    assert w.proxy.rowCount() == 0
    w.search.clear()

    # show hidden items: they come back, dimmed and italic
    w.a_show_hidden.trigger()
    assert w.a_show_hidden.isChecked() and w.proxy.rowCount() == 2
    ram_ix = w.model.index_for(ram)
    assert ram_ix.data(Qt.ItemDataRole.FontRole).italic()
    assert QSettings().value("view/show_hidden") in (True, "true")

    # unhiding a sub-item also unhides its hidden ancestor
    w._select(ram_ix)
    assert w.a_unhide.isEnabled()
    w.unhide_selected()
    assert not db.items[server.uid].hidden and db.items[cpu].hidden

    w.unhide_all()
    assert not any(it.hidden for it in db.items.values())
    assert not w.a_unhide_all.isEnabled()
    w.a_show_hidden.trigger()  # back off
    w.setWindowModified(False)
    w.close()


def test_add_columns_via_dialog(app):
    """Regression: new columns got a str type and the dialog crashed."""
    from assetmgr.model import ColumnDef, ColumnType
    from assetmgr.ui.columns_dialog import ColumnEditDialog, ColumnsDialog

    dlg = ColumnsDialog(Database().columns)
    n = len(dlg.columns)
    for label, ctype in (("Cost", ColumnType.NUMBER), ("Warranty End", ColumnType.DATE),
                         ("Rack Unit", ColumnType.CHOICE), ("Notes 2", ColumnType.TEXT)):
        col = ColumnDef(key="", label="")
        ed = ColumnEditDialog(col, {c.key for c in dlg.columns}, True)
        ed.label_edit.setText(label)
        ed.type_combo.setCurrentIndex(ed.type_combo.findData(ctype.value))
        assert ed.choices_edit.isEnabled() == (ctype is ColumnType.CHOICE)
        assert ed.expiry_check.isEnabled() == (ctype is ColumnType.DATE)
        if ctype is ColumnType.CHOICE:
            ed.choices_edit.setText("U1, U2")
        if ctype is ColumnType.DATE:
            ed.expiry_check.setChecked(True)
        ed.accept()
        dlg.columns.append(col)
        dlg._rebuild(len(dlg.columns) - 1)  # crashed here before the fix
        assert col.type is ctype
    assert dlg.list.count() == n + 4

    db = Database()
    db.set_columns(dlg.columns)
    assert db.column("rack_unit").choices == ["U1", "U2"]
    assert db.column("warranty_end").track_expiry
    item = db.add_item(values={"cost": "1200.50", "warranty_end": "2027-03-01"})
    assert item.values == {"cost": 1200.5, "warranty_end": "2027-03-01"}
    Database.from_dict(db.to_dict())  # saves and reloads cleanly


def _dnd_window():
    from assetmgr.ui.tree_view import DropPosition

    db = Database()
    a = db.add_item(values={"description": "A"}).uid
    a1 = db.add_item(a, values={"description": "A1"}).uid
    a2 = db.add_item(a, values={"description": "A2"}).uid
    b = db.add_item(values={"description": "B"}).uid
    c = db.add_item(values={"description": "C"}).uid
    w = MainWindow()
    w.model.set_database(db)
    w.view.expandAll()
    return w, db, DropPosition, (a, a1, a2, b, c)


def test_drop_reorders_and_nests(app):
    w, db, P, (a, a1, a2, b, c) = _dnd_window()
    names = lambda parent: [db.items[u].values["description"] for u in db.children(parent)]

    assert w.drop_items([c], a, P.BEFORE)            # reorder at top level
    assert names(None) == ["C", "A", "B"]
    assert w.drop_items([c], b, P.AFTER)
    assert names(None) == ["A", "B", "C"]

    assert w.drop_items([b], a, P.INSIDE)            # nest as last child
    assert names(a) == ["A1", "A2", "B"]
    assert w.view.isExpanded(w.proxy.mapFromSource(w.model.index_for(a)))

    assert w.drop_items([c], a, P.FIRST_CHILD)       # below an expanded parent
    assert names(a) == ["C", "A1", "A2", "B"]

    assert w.drop_items([a1], None, P.END)           # out to the top level
    assert names(None) == ["A", "A1"]
    assert db.items[a1].parent is None

    assert w.drop_items([a2], a1, P.INSIDE)          # into a former sibling
    assert names(a1) == ["A2"]
    assert w.isWindowModified()


def test_drop_multiple_keeps_order_and_selection(app):
    w, db, P, (a, a1, a2, b, c) = _dnd_window()
    # given out of order, and with a child of a selected parent (it moves with it)
    assert w.drop_items([c, a2, a], b, P.INSIDE)
    assert db.children(b) == [a, c]
    assert db.children(a) == [a1, a2]
    assert set(w._selected_uids()) == {a, c}

    assert w.drop_items([a, c], b, P.AFTER)          # several, after one target
    assert db.children(None) == [b, a, c]


def test_drop_into_self_is_refused(app):
    w, db, P, (a, a1, a2, b, c) = _dnd_window()
    before = db.to_dict()
    assert not w.can_drop([a], a, P.INSIDE)
    assert not w.can_drop([a], a1, P.INSIDE)        # into own sub-item
    assert not w.can_drop([a], a2, P.AFTER)         # next to own sub-item
    assert not w.drop_items([a, b], a1, P.BEFORE)
    assert db.to_dict() == before
    assert w.can_drop([a1], b, P.INSIDE)


def test_view_drag_plumbing(app):
    """The model advertises drag/drop so Qt shows the drop indicator."""
    from assetmgr.ui.tree_view import MIME_TYPE

    w, db, P, (a, a1, a2, b, c) = _dnd_window()
    pix = w.proxy.mapFromSource(w.model.index_for(a))
    assert pix.flags() & Qt.ItemFlag.ItemIsDragEnabled
    assert pix.flags() & Qt.ItemFlag.ItemIsDropEnabled
    assert MIME_TYPE in w.proxy.mimeTypes()
    w._select(w.model.index_for(b))
    assert w.view.drag_uids() == [b]
    assert w.view.uid_for_index(pix) == a


def test_real_drop_events_map_to_positions(app):
    """Send Qt drag-move/drop events at row positions and check the result."""
    import json

    from PySide6.QtCore import QByteArray, QMimeData, QPointF
    from PySide6.QtGui import QDragMoveEvent, QDropEvent

    from assetmgr.ui.tree_view import MIME_TYPE

    w, db, P, (a, a1, a2, b, c) = _dnd_window()
    w.resize(900, 500)
    w.show()
    app.processEvents()
    view = w.view

    def drop(uids, target_uid, fraction):
        rect = view.visualRect(w.proxy.mapFromSource(w.model.index_for(target_uid)))
        pt = QPointF(rect.left() + 40, rect.top() + rect.height() * fraction)
        mime = QMimeData()
        mime.setData(MIME_TYPE, QByteArray(json.dumps(uids).encode()))
        args = (pt, Qt.DropAction.MoveAction, mime,
                Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        try:
            mv = QDragMoveEvent(*args)
        except TypeError:  # PySide6 < 6.9 accepts only a QPoint
            args = (pt.toPoint(),) + args[1:]
            mv = QDragMoveEvent(*args)
        mv.source = lambda: view  # synthetic events have no drag source
        view.dragMoveEvent(mv)
        accepted = mv.isAccepted()
        ev = QDropEvent(QPointF(pt), Qt.DropAction.MoveAction, mime,
                        Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        ev.source = lambda: view
        view.dropEvent(ev)
        app.processEvents()
        return accepted

    assert drop([c], b, 0.5)                 # middle of B -> nested inside B
    assert db.items[c].parent == b
    assert drop([c], a, 0.05)                # top edge of A -> before A
    assert db.children(None)[0] == c
    assert drop([b], a2, 0.95)               # bottom edge of A2 -> after A2
    assert db.children(a) == [a1, a2, b]
    assert not drop([a], a1, 0.5)            # into its own child: refused
    assert db.items[a].parent is None
    w.setWindowModified(False)
    w.close()


def test_internal_ids_never_collide_after_removals(app):
    """Regression: ids were len(map)+1, so after a removal a new row could get
    the id of a live row, making Qt loop forever in parent()."""
    db = Database()
    model = AssetTreeModel(db)
    a = model.uid_for(model.add_item(None))
    b = model.uid_for(model.add_item(None))
    kids = [model.uid_for(model.add_item(b)) for _ in range(3)]
    model.remove_item(a)                      # shrinks the id map
    new = model.uid_for(model.add_item(kids[0]))
    ids = {u: model.index_for(u).internalId() for u in db.items}
    assert len(set(ids.values())) == len(ids)
    assert model.uid_for(model.index_for(new)) == new
    assert model.uid_for(model.index_for(new).parent()) == kids[0]
