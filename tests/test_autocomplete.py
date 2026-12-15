"""Column autocomplete (headless Qt)."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from PySide6.QtCore import QSettings
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QStyleOptionViewItem

from assetmgr.model import ColumnDef, ColumnType, Database
from assetmgr.ui.autocomplete import SuggestComboBox, SuggestLineEdit, suggestions_for
from assetmgr.ui.delegate import AssetDelegate
from assetmgr.ui.main_window import MainWindow


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope,
                      str(tmp_path_factory.mktemp("ac-settings")))
    a = QApplication.instance() or QApplication([])
    a.setOrganizationName("AssetMgrTest")
    a.setApplicationName("AssetMgrTest")
    return a


def vendors_db():
    db = Database()
    for v in ["Intel", "Dell", "intel", "Dell", "Dell", "Micron", "INTEL", "Arista",
              "Seagate", None]:
        db.add_item(values={"vendor": v} if v else {})
    db.add_item(values={"notes": "multi\nline", "status": "Lab use"})
    return db


@pytest.fixture
def win(app):
    w = MainWindow()
    w.theme.apply_settings(w.theme.settings.copy(autocomplete=True, autocomplete_anywhere=False))
    w.model.set_database(vendors_db())
    yield w
    w.theme.apply_settings(w.theme.settings.copy(autocomplete=True, autocomplete_anywhere=False))
    w.setWindowModified(False)
    w.close()


def completions(widget, prefix):
    c = widget.completer()
    c.setCompletionPrefix(prefix)
    m = c.completionModel()
    return [m.index(i, 0).data() for i in range(m.rowCount())]


def test_common_values_order_and_case():
    db = vendors_db()
    # Intel x3 (any case, shown in its most common spelling), Dell x3, then by name.
    assert db.common_values("vendor") == ["Dell", "Intel", "Arista", "Micron", "Seagate"]
    assert db.common_values("notes") == []        # multi-line text is not suggested
    assert db.common_values("uid") == []
    assert db.common_values("nope") == []
    assert db.common_values("vendor", limit=2) == ["Dell", "Intel"]


def test_choice_columns_offer_predefined_then_used(app, win):
    db = win.model.db
    status = db.column("status")
    assert suggestions_for(db, status)[:len(status.choices)] == status.choices
    assert suggestions_for(db, status)[-1] == "Lab use"
    assert suggestions_for(db, db.column("expiration")) == []  # dates: no suggestions
    assert suggestions_for(db, db.column("notes")) == []


def _editor(w, key, row=0):
    col = [w.model.column_def(i).key for i in range(w.model.columnCount())].index(key)
    ix = w.proxy.index(row, col)
    return AssetDelegate(w.view).createEditor(w.view.viewport(), QStyleOptionViewItem(), ix), ix


def test_cell_editor_suggests_most_used_first(win):
    ed, _ = _editor(win, "vendor")
    assert isinstance(ed, SuggestLineEdit)
    assert completions(ed, "") == ["Dell", "Intel", "Arista", "Micron", "Seagate"]
    assert completions(ed, "in") == ["Intel"]           # case-insensitive
    assert completions(ed, "tel") == []                 # beginning only by default


def test_match_anywhere_preference(win):
    win.theme.apply_settings(win.theme.settings.copy(autocomplete_anywhere=True))
    ed, _ = _editor(win, "vendor")
    assert completions(ed, "tel") == ["Intel"]
    assert completions(ed, "a") == ["Arista", "Seagate"]


def test_autocomplete_off(win):
    win.theme.apply_settings(win.theme.settings.copy(autocomplete=False))
    ed, _ = _editor(win, "vendor")
    assert ed.completer() is None
    cb, _ = _editor(win, "status")
    assert isinstance(cb, SuggestComboBox)
    assert cb.completer() is None
    items = [cb.itemText(i) for i in range(cb.count())]
    assert items == [""] + win.model.db.column("status").choices  # choices still listed


def test_typing_completes_and_commits(win):
    ed, ix = _editor(win, "vendor", row=9)  # the item without a vendor
    ed.show()
    ed.setFocus()
    QTest.keyClicks(ed, "de")
    assert ed.completer().currentCompletion() == "Dell"
    ed.setText(ed.completer().currentCompletion())  # what choosing the suggestion does
    AssetDelegate(win.view).setModelData(ed, win.proxy, ix)
    uid = win.model.uid_for(win.proxy.mapToSource(ix))
    assert win.model.db.items[uid].values["vendor"] == "Dell"
    assert win.undo_stack.undoText() == "Edit Vendor"


def test_suggestions_refresh_on_focus(win):
    ed, _ = _editor(win, "location")
    assert ed.completer() is None  # nothing used yet
    uid = next(iter(win.model.db.items))
    win._do("Edit Location", lambda: win.model.set_value(uid, "location", "Bldg 2 / Room 114"))
    ed.refresh_suggestions()  # runs on every focus-in
    assert completions(ed, "bl") == ["Bldg 2 / Room 114"]


def test_detail_panel_fields_suggest(win):
    db = win.model.db
    db.add_column(ColumnDef("site", "Site", ColumnType.TEXT))
    win.model.columns_changed()
    uid = next(iter(db.items))
    win._select(win.model.index_for(uid))
    field = win.details._fields["vendor"]
    assert isinstance(field, SuggestLineEdit)
    field.refresh_suggestions()
    assert completions(field, "m") == ["Micron"]
    status = win.details._fields["status"]
    assert isinstance(status, SuggestComboBox)
    status.refresh_suggestions()
    assert "Lab use" in [status.itemText(i) for i in range(status.count())]


def test_preferences_round_trip(win):
    from assetmgr.ui.preferences import PreferencesDialog
    from assetmgr.ui.settings import AppSettings

    dlg = PreferencesDialog(win.theme.settings, win)
    dlg.applied.connect(win.theme.apply_settings)
    dlg.anywhere_check.setChecked(True)
    dlg.autocomplete_check.setChecked(False)
    assert not dlg.anywhere_check.isEnabled()
    dlg.accept()
    s = AppSettings.load()
    assert s.autocomplete is False and s.autocomplete_anywhere is True


def test_repeated_focus_and_toggling_keep_working(win):
    """Regression: refreshing replaced the completer, which Qt had already deleted."""
    ed, _ = _editor(win, "vendor")
    for _ in range(3):
        ed.refresh_suggestions()
    assert completions(ed, "d") == ["Dell"]
    win.theme.apply_settings(win.theme.settings.copy(autocomplete=False))
    ed.refresh_suggestions()
    assert ed.completer() is None
    win.theme.apply_settings(win.theme.settings.copy(autocomplete=True))
    ed.refresh_suggestions()
    assert completions(ed, "d") == ["Dell"]
    cb, _ = _editor(win, "status")
    for _ in range(3):
        cb.refresh_suggestions()
    assert cb.completer() is not None
