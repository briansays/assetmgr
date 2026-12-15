"""AssetMgr main window."""

from __future__ import annotations

from functools import partial
from pathlib import Path

from PySide6.QtCore import QItemSelectionModel, QModelIndex, QSettings, QSize, Qt
from PySide6.QtGui import QAction, QActionGroup, QUndoStack, QCloseEvent, QFontMetrics, QIcon, QKeySequence, QPalette
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QDockWidget,
    QFileDialog,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QToolBar,
    QToolButton,
    QWidget,
    QSizePolicy,
)

from .. import __version__
from ..exporters import export_csv, export_xlsx
from ..history import export_history_csv, export_history_xlsx
from ..loans import (
    LOAN_DUE,
    LOANED_ON,
    LOANED_TO,
    borrowers,
    is_on_loan,
    loan_values,
    missing_loan_columns,
)
from ..importers import ImportError_, apply_plan, read_table
from ..clipboard import cell_text, header_mapping, is_writable, parse_cell, parse_tsv, to_tsv
from ..model import (
    COLUMNS_SUFFIX,
    DB_SUFFIX,
    UID_KEY,
    Database,
    DatabaseError,
    make_backup,
    sorted_uids,
)
from .columns_dialog import ColumnsDialog
from .detail_panel import DetailPanel
from .duplicates_dialog import DuplicatesDialog
from .compare_dialog import CompareDialog
from .history_dialog import HistoryDialog
from .labels import LabelsDialog
from .lend_dialog import LendDialog
from .report_dialog import ALL as REPORT_ALL, SELECTED as REPORT_SELECTED, ReportDialog
from .totals_dialog import TotalsDialog
from .backups_dialog import BackupsDialog
from .import_dialog import ImportDialog
from . import theme
from .delegate import AssetDelegate
from .notifier import Notifier
from .preferences import PreferencesDialog
from .theme import ThemeManager, ThemeMode
from .tree_model import AssetFilterProxy, AssetTreeModel
from .tree_view import AssetTreeView, DropPosition
from .undo import run_undoable

_TOOLBAR_STYLES = {
    "icons": Qt.ToolButtonStyle.ToolButtonIconOnly,
    "text_beside": Qt.ToolButtonStyle.ToolButtonTextBesideIcon,
    "text_under": Qt.ToolButtonStyle.ToolButtonTextUnderIcon,
}

DB_FILTER = f"AssetMgr Database (*{DB_SUFFIX});;All Files (*)"
COLS_FILTER = f"AssetMgr Columns (*{COLUMNS_SUFFIX});;All Files (*)"


class MainWindow(QMainWindow):
    def __init__(self, path: str | None = None) -> None:
        super().__init__()
        self.settings = QSettings()
        self.path: Path | None = None
        self.theme = ThemeManager(QApplication.instance(), self)

        self.model = AssetTreeModel(Database(), self)
        self.undo_stack = QUndoStack(self)
        self.undo_stack.setUndoLimit(500)
        self.model.undo_stack = self.undo_stack  # cell edits push onto it
        # The window is "modified" when the undo stack is away from its saved
        # point, or after a change undo does not track (e.g. a column resize).
        self._untracked_changes = False
        self.model.modified.connect(self._untracked_change)
        self.model.historyApplied.connect(self._history_applied)
        self.model.databaseReplaced.connect(self._database_replaced)
        self.undo_stack.cleanChanged.connect(self._refresh_modified)
        self.undo_stack.indexChanged.connect(self._refresh_modified)
        self._expanded_known: set[str] = set()  # to re-expand rows after undo/redo
        self.proxy = AssetFilterProxy(self)
        self.proxy.setSourceModel(self.model)

        self.view = AssetTreeView()
        self.view.uid_for_index = lambda ix: self.model.uid_for(self.proxy.mapToSource(ix))
        self.view.drag_uids = self._top_selected
        self.view.can_drop = self.can_drop
        self.view.itemsDropped.connect(self.drop_items)
        self.view.setModel(self.proxy)
        self.view.expanded.connect(lambda ix: self._track_expansion(ix, True))
        self.view.collapsed.connect(lambda ix: self._track_expansion(ix, False))
        self.delegate = AssetDelegate(self.view)
        self.delegate.rows_affected = self._rows_affected
        self.delegate.multi_edit = self._multi_cell_edit
        self.view.setItemDelegate(self.delegate)
        self.view.setAlternatingRowColors(True)
        self.view.setUniformRowHeights(True)
        self.view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.view.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked
                                  | QAbstractItemView.EditTrigger.EditKeyPressed
                                  | QAbstractItemView.EditTrigger.AnyKeyPressed)
        self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.view.customContextMenuRequested.connect(self._item_menu)
        header = self.view.header()
        header.setSectionsMovable(False)  # column order is managed in the Columns dialog
        header.setStretchLastSection(True)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        header.customContextMenuRequested.connect(self._header_menu)
        header.sectionResized.connect(self._section_resized)
        header.setSectionsClickable(True)
        header.sectionClicked.connect(self._header_clicked)
        self._sort: tuple[str, Qt.SortOrder] | None = None  # (column key, order) or unsorted
        self._bulk = False  # skip per-row status updates during big changes
        self.setCentralWidget(self.view)

        self.details = DetailPanel(self.model, self._do, self)
        self.details.message.connect(lambda m: self.statusBar().showMessage(m, 8000))
        self.details_dock = QDockWidget("Details", self)
        self.details_dock.setObjectName("details_dock")
        self.details_dock.setWidget(self.details)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.details_dock)
        self.resizeDocks([self.details_dock], [380], Qt.Orientation.Horizontal)

        self.notifier = Notifier(lambda: self.model.db, lambda: self.path,
                                 lambda m: self.statusBar().showMessage(m, 15000), self)
        self.notifier.show_items.connect(self.show_alerted_items)
        self.notifier.open_preferences.connect(self.show_preferences)

        self._build_actions()
        self._build_menus_and_toolbar()
        self.status_label = QLabel()
        self.statusBar().addPermanentWidget(self.status_label)
        self.theme.changed.connect(self._theme_changed)
        self._theme_changed()
        self.view.selectionModel().selectionChanged.connect(self._update_actions)
        self.view.selectionModel().selectionChanged.connect(
            lambda *_: self.details.show_items(self._selected_uids()))
        self.model.rowsInserted.connect(self._update_status)
        self.model.rowsRemoved.connect(self._update_status)
        self.model.dataChanged.connect(self._update_status)
        self.model.modelReset.connect(self._update_status)

        show_hidden = str(self.settings.value("view/show_hidden", False)).lower() in ("true", "1")
        self.a_show_hidden.setChecked(show_hidden)
        self.proxy.set_show_hidden(show_hidden)

        self.resize(1280, 760)
        geo = self.settings.value("geometry")
        if geo is not None:
            self.restoreGeometry(geo)
        state = self.settings.value("window_state")
        if state is not None:
            self.restoreState(state)

        if path:
            self._load(Path(path))
        else:
            self._apply_column_widths()
            self._set_path(None)
        self._update_actions()
        self._update_status()

    # ================================================================ actions
    def _act(self, text: str, slot, shortcut=None, tip: str | None = None,
             icon: str | None = None, icon_text: str | None = None) -> QAction:
        a = QAction(text, self)
        if shortcut is not None:
            a.setShortcut(QKeySequence(shortcut))
            a.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        if tip:
            a.setStatusTip(tip)
            a.setToolTip(tip)
        if icon:
            self._action_icons.append((a, icon))
        if icon_text:
            a.setIconText(icon_text)  # shorter label for the toolbar
        a.triggered.connect(slot)
        return a

    def _table_shortcut(self, a: QAction) -> QAction:
        """Make ``a``'s shortcut work only while the table has focus."""
        a.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.view.addAction(a)
        return a

    def _build_actions(self) -> None:
        K = QKeySequence.StandardKey
        self._action_icons: list[tuple[QAction, str]] = []
        # File
        self.a_new = self._act("&New Database", self.new_database, K.New, icon="file-plus")
        self.a_open = self._act("&Open…", self.open_database, K.Open,
                                "Open an asset database", icon="folder-open", icon_text="Open")
        self.a_save = self._act("&Save", self.save, K.Save, "Save the database", icon="save")
        self.a_save_as = self._act("Save &As…", self.save_as, K.SaveAs)
        self.a_restore = self._act("&Restore Backup…", self.restore_backup,
                                   tip="Go back to an earlier saved version of this database")
        self.a_compare_saved = self._act(
            "&Saved File", self.compare_with_saved,
            tip="Show the changes in this window that are not saved yet")
        self.a_compare_backup = self._act(
            "&Backup…", self.compare_with_backup,
            tip="Show what changed since a backup of this database")
        self.a_compare_file = self._act(
            "&Other Database…", self.compare_with_file,
            tip="Show the differences between this window and another database file")
        self.a_export_csv = self._act("Export to &CSV…", self.export_csv, icon="file-down")
        self.a_export_xlsx = self._act("Export to &Excel…", self.export_xlsx,
                                       icon="file-spreadsheet")
        self.a_import = self._act("&Import from CSV/Excel…", self.import_data, "Ctrl+Shift+O",
                                  "Add items from a CSV or Excel file", icon="import")
        self.a_import_cols = self._act("&Import Column Definitions…", self.import_columns,
                                       icon="file-input")
        self.a_export_cols = self._act("E&xport Column Definitions…", self.export_columns,
                                       icon="file-output")
        self.a_quit = self._act("&Quit", self.close, K.Quit, icon="log-out")

        # Undo / redo (their text follows the command, e.g. "Undo Delete")
        self.a_undo = self.undo_stack.createUndoAction(self, "&Undo")
        self.a_undo.setShortcuts(QKeySequence.keyBindings(K.Undo))
        self.a_redo = self.undo_stack.createRedoAction(self, "&Redo")
        redo_keys = QKeySequence.keyBindings(K.Redo)
        if QKeySequence("Ctrl+Shift+Z") not in redo_keys:
            redo_keys.append(QKeySequence("Ctrl+Shift+Z"))  # ⇧⌘Z on macOS
        self.a_redo.setShortcuts(redo_keys)
        for a, name, short in ((self.a_undo, "undo-2", "Undo"), (self.a_redo, "redo-2", "Redo")):
            a.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
            a.setIconText(short)  # keep the toolbar label short
            self._action_icons.append((a, name))

        # Sorting and details
        self.a_sort_apply = self._act("Apply &Sort Order", self.apply_sort_order, None,
                                      "Save the current sort as the items' order (undoable)",
                                      icon="arrow-down-wide-narrow")
        self.a_sort_clear = self._act("Clear Sor&t", self.clear_sort, None,
                                      "Go back to the saved order", icon="arrow-down-up")
        self.a_details = self.details_dock.toggleViewAction()
        self.a_details.setText("Show &Details Panel")
        self.a_details.setIconText("Details")
        self.a_details.setShortcut(QKeySequence("Ctrl+I"))
        self.a_details.setStatusTip("Show all fields, notes and attachments of the selected item")
        self._action_icons.append((self.a_details, "panel-right"))

        # Asset
        self.a_add = self._act("Add &Item", self.add_item, "Ctrl+Return",
                               "Add a new item after the selected one", icon="plus")
        self.a_add_sub = self._act("Add &Sub-item", self.add_sub_item, "Ctrl+Shift+Return",
                                   "Add a new item inside the selected one",
                                   icon="corner-down-right")
        self.a_dup = self._act("&Duplicate", self.duplicate_item, "Ctrl+D",
                               "Copy the selected item and its sub-items", icon="copy")
        self.a_delete = self._act("&Delete", self.delete_items, None,
                                  "Delete the selected items", icon="trash-2")
        self.a_delete.setShortcuts([QKeySequence(K.Delete), QKeySequence("Ctrl+Backspace")])
        self.a_up = self._act("Move &Up", lambda: self.move_sibling(-1), "Ctrl+Up",
                              icon="arrow-up")
        self.a_down = self._act("Move Do&wn", lambda: self.move_sibling(1), "Ctrl+Down",
                                icon="arrow-down")
        self.a_indent = self._act("&Indent (make sub-item)", self.indent, "Ctrl+]",
                                  "Make the item a sub-item of the one above",
                                  icon="list-indent-increase", icon_text="Indent")
        self.a_outdent = self._act("&Outdent", self.outdent, "Ctrl+[",
                                   "Move the item up one level", icon="list-indent-decrease")
        self.a_expand = self._act("&Expand All", self.expand_all, "Ctrl+Shift+E",
                                  "Expand every item", icon="unfold-vertical")
        self.a_collapse = self._act("&Collapse All", self.collapse_all, "Ctrl+Shift+C",
                                    "Collapse every item", icon="fold-vertical")
        self.a_totals = self._act("&Totals…", self.show_totals, "Ctrl+Shift+T",
                                  "Count items and add up costs, by location, status or "
                                  "another column")
        self.a_lend = self._act("&Lend…", self.lend_items, "Ctrl+L",
                                "Record who has the selected items and when they are due back")
        self.a_return = self._act("&Return", self.return_items, "Ctrl+Shift+L",
                                  "Record that the selected items came back")
        self.a_labels = self._act("Print &Labels…", self.print_labels, "Ctrl+P",
                                  "Print labels with a QR code for the selected items",
                                  icon="qr-code")
        self.a_report = self._act("Print L&ist…", self.print_report, "Ctrl+Shift+P",
                                  "Print a list of items, or save it as a PDF report",
                                  icon="file-text")
        self.a_history = self._act("Change &History…", self.show_history, "Ctrl+Shift+Y",
                                   "Show, filter and export the changes to all items")
        self.a_dups = self._act("Find &Duplicates…", self.find_duplicates, "Ctrl+Shift+F",
                                "Find items with the same serial number or other values")
        self.a_columns = self._act("&Manage Columns…", self.manage_columns, "Ctrl+Shift+M",
                                   "Add, edit, reorder or hide columns", icon="columns-3-cog",
                                   icon_text="Columns")
        self.a_find = self._act("&Find…", lambda: (self.search.setFocus(), self.search.selectAll()),
                                K.Find, "Search all columns", icon="search")
        self.a_expiring = self._act("Show &Expiring Only", self._filter_changed, "Ctrl+Shift+X",
                                    "Show only expired or soon-expiring items",
                                    icon="calendar-clock", icon_text="Expiring")
        self.a_expiring.setCheckable(True)

        # Hiding
        # Copy and paste work on the table only (see _table_shortcut), so the
        # search box and the detail panel keep their own copy and paste.
        self.a_copy = self._table_shortcut(self._act(
            "&Copy", self.copy_cells, K.Copy,
            "Copy the current cell, or the cells of this column in all selected rows"))
        self.a_copy_rows = self._table_shortcut(self._act(
            "Copy &Rows", self.copy_rows, "Ctrl+Alt+C",
            "Copy the selected rows with a header row, for a spreadsheet"))
        self.a_paste = self._table_shortcut(self._act(
            "&Paste", self.paste_cells, K.Paste,
            "Paste into the current cell, or into all selected rows"))
        self.a_paste_new = self._table_shortcut(self._act(
            "Paste as &New Items", self.paste_new_items, "Ctrl+Shift+V",
            "Add one new item for each pasted line"))
        self.a_hide = self._act("&Hide", self.hide_selected, "Ctrl+Shift+H",
                                "Hide the selected items (and their sub-items)", icon="eye-off")
        self.a_unhide = self._act("U&nhide", self.unhide_selected, "Ctrl+Shift+U",
                                  "Unhide the selected items", icon="eye")
        self.a_unhide_all = self._act("Unhide &All", self.unhide_all, None,
                                      "Make every hidden item visible again")
        self.a_show_hidden = self._act("Show Hidden &Items", self._show_hidden_toggled,
                                       "Ctrl+Shift+I",
                                       "Show hidden items (dimmed) so they can be unhidden",
                                       icon="eye", icon_text="Hidden")
        self.a_show_hidden.setCheckable(True)

        # Appearance
        self.theme_group = QActionGroup(self)
        self.theme_actions: dict[ThemeMode, QAction] = {}
        for mode, label, ic in ((ThemeMode.SYSTEM, "&System", "monitor"),
                                (ThemeMode.LIGHT, "&Light", "sun"),
                                (ThemeMode.DARK, "&Dark", "moon")):
            a = self._act(label, lambda _=False, m=mode: self.theme.set_mode(m), icon=ic)
            a.setCheckable(True)
            a.setChecked(self.theme.mode is mode)
            self.theme_group.addAction(a)
            self.theme_actions[mode] = a
        self.a_toggle_theme = self._act("&Toggle Light/Dark", self.toggle_theme, "Ctrl+Shift+D")
        self.a_prefs = self._act("&Preferences…", self.show_preferences, "Ctrl+,",
                                 "Font, colors, theme and other settings", icon="settings")
        self.a_prefs.setMenuRole(QAction.MenuRole.NoRole)  # keep it in File, not the macOS app menu

        # Help
        self.a_about = self._act("&About AssetMgr", self.about, icon="info")

    def _build_menus_and_toolbar(self) -> None:
        mb = self.menuBar()
        mb.setNativeMenuBar(False)  # keep the menu bar inside the window on macOS too

        def fill(menu: QMenu, actions) -> None:
            for a in actions:
                if a is None:
                    menu.addSeparator()
                elif isinstance(a, QMenu):
                    menu.addMenu(a)
                else:
                    menu.addAction(a)

        self.compare_menu = QMenu("Com&pare With", self)
        fill(self.compare_menu, [self.a_compare_saved, self.a_compare_backup,
                                 self.a_compare_file])
        self.appearance_menu = QMenu("&Appearance", self)
        fill(self.appearance_menu, [*self.theme_actions.values(), None, self.a_toggle_theme])

        # Keep the menus as attributes. With PySide6 6.8, QAction.menu() can
        # return a stale wrapper, so look menus up here rather than through it.
        self.file_menu = mb.addMenu("&File")
        self.asset_menu = mb.addMenu("&Asset")
        self.help_menu = mb.addMenu("&Help")
        fill(self.file_menu, [
            self.a_new, self.a_open, None, self.a_save, self.a_save_as, self.a_restore,
            self.compare_menu, None,
            self.a_export_csv, self.a_export_xlsx, None,
            self.a_import, None,
            self.a_report, self.a_labels, None,
            self.a_import_cols, self.a_export_cols, None,
            self.appearance_menu, self.a_prefs, None, self.a_quit])
        fill(self.asset_menu, [
            self.a_undo, self.a_redo, None,
            self.a_add, self.a_add_sub, self.a_dup, self.a_delete, None,
            self.a_copy, self.a_copy_rows, self.a_paste, self.a_paste_new, None,
            self.a_hide, self.a_unhide, self.a_unhide_all, self.a_show_hidden, None,
            self.a_lend, self.a_return, None,
            self.a_up, self.a_down, self.a_indent, self.a_outdent, None,
            self.a_expand, self.a_collapse, None,
            self.a_find, self.a_expiring, self.a_dups, self.a_history, self.a_totals, None,
            self.a_sort_apply, self.a_sort_clear, None,
            self.a_details, self.a_columns])
        fill(self.help_menu, [self.a_about])

        tb = QToolBar("Main")
        tb.setObjectName("main_toolbar")
        tb.setMovable(False)
        self.toolbar = tb
        for a in (self.a_open, self.a_save, None, self.a_undo, self.a_redo, None, self.a_add, self.a_add_sub, self.a_dup,
                  self.a_delete, self.a_hide, None, self.a_indent, self.a_outdent, None,
                  self.a_expand, self.a_collapse, self.a_columns, self.a_details):
            tb.addSeparator() if a is None else tb.addAction(a)
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        tb.addWidget(spacer)
        tb.addAction(self.a_show_hidden)
        tb.addAction(self.a_expiring)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search all columns…")
        self.search.setClearButtonEnabled(True)
        self.search.setFixedWidth(240)
        self.search.textChanged.connect(self._filter_changed)
        self.search.returnPressed.connect(self._search_entered)
        self._search_icon = self.search.addAction(QIcon(), QLineEdit.ActionPosition.LeadingPosition)
        tb.addWidget(self.search)
        self.theme_button = QToolButton()
        self.theme_button_menu = QMenu(self)
        fill(self.theme_button_menu, [*self.theme_actions.values(), None,
                                      self.a_toggle_theme, None, self.a_prefs])
        self.theme_button.setMenu(self.theme_button_menu)
        self.theme_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.theme_button.setToolTip("Appearance: System, Light or Dark")
        tb.addWidget(self.theme_button)
        self.addToolBar(tb)

    def toggle_theme(self) -> None:
        self.theme.set_mode(ThemeMode.LIGHT if self.theme.dark else ThemeMode.DARK)

    def _theme_changed(self) -> None:
        self.theme_actions[self.theme.mode].setChecked(True)
        for a, name in self._action_icons:
            a.setIcon(theme.icon(name))
        self._search_icon.setIcon(theme.icon("search", self.palette().color(
            QPalette.ColorRole.PlaceholderText)))
        self.theme_button.setIcon(theme.icon(
            {ThemeMode.SYSTEM: "monitor", ThemeMode.LIGHT: "sun",
             ThemeMode.DARK: "moon"}[self.theme.mode]))
        prefs = self.theme.settings
        self.model.author = prefs.history_name
        self.view.setAlternatingRowColors(prefs.alternating_rows)
        if abs(self._font_scale() - getattr(self, "_column_scale", 0)) > 1e-3:
            self._apply_column_widths()
        self.toolbar.setToolButtonStyle(_TOOLBAR_STYLES[prefs.toolbar_style])
        # Scale toolbar icons with the interface font.
        px = max(16, round(QFontMetrics(QApplication.font()).height() * 1.1))
        self.toolbar.setIconSize(QSize(px, px))
        days = prefs.expiry_warning_days
        self.notifier.configure(prefs.notify, days)
        self.a_expiring.setToolTip(
            f"Show only items that have expired or expire within {days} days")
        self.a_expiring.setStatusTip(self.a_expiring.toolTip())
        if self.a_expiring.isChecked():
            self.proxy.set_expiring_only(True)  # the warning window may have changed
        self._update_status()
        self.details.refresh_icons()
        self.view.viewport().update()  # expiry colors depend on the theme

    def show_preferences(self) -> None:
        dlg = PreferencesDialog(self.theme.settings, self)
        dlg.applied.connect(self.theme.apply_settings)
        dlg.exec()

    # ============================================================ selection
    def _current_uid(self) -> str | None:
        ix = self.view.currentIndex()
        if not ix.isValid():
            return None
        return self.model.uid_for(self.proxy.mapToSource(ix))

    def _selected_uids(self) -> list[str]:
        rows = self.view.selectionModel().selectedRows(0)
        uids = [self.model.uid_for(self.proxy.mapToSource(r)) for r in rows]
        return [u for u in uids if u]

    # =============================================================== totals
    def show_totals(self) -> None:
        def shown() -> list[str]:
            return [u for u in self.model.db.items
                    if self.proxy.mapFromSource(self.model.index_for(u)).isValid()]
        TotalsDialog(self.model, shown, self).exec()

    # ================================================================ loans
    def lend_items(self) -> None:
        uids = self._selected_in_view_order()
        if not uids:
            return
        db = self.model.db
        on_loan = sum(is_on_loan(db.items[u]) for u in uids)
        dlg = LendDialog(len(uids), borrowers(db), on_loan, self)
        if not dlg.exec():
            return
        to, due, note = dlg.values()
        values = loan_values(to, due)
        missing = missing_loan_columns(db)

        def run():
            if missing:
                self.model.change_columns(lambda: [db.add_column(c) for c in missing])
            for u in uids:
                for key, v in values.items():
                    self.model.set_value(u, key, v, note=False)
                details = {"to": to, "due": values[LOAN_DUE]}
                if note:
                    details["note"] = note
                self.model.note(u, "lend", **details)

        n = len(uids)
        self._do(f"Lend {n} Item{'s' if n != 1 else ''}", run)
        if missing:
            self._apply_column_widths()
            self._apply_sort()
            self._restore_expanded(self._expanded_known)
        self._select_many(uids)
        due_text = f", due {values[LOAN_DUE]}" if due else ""
        self.statusBar().showMessage(f"Lent {n} item{'s' if n != 1 else ''} to {to}{due_text}.",
                                     6000)

    def return_items(self) -> None:
        db = self.model.db
        uids = [u for u in self._selected_in_view_order() if is_on_loan(db.items[u])]
        if not uids:
            return

        def run():
            for u in uids:
                who = db.items[u].values.get(LOANED_TO)
                for key in (LOANED_TO, LOANED_ON, LOAN_DUE):
                    if db.column(key):
                        self.model.set_value(u, key, None, note=False)
                self.model.note(u, "return", by_person=who)

        n = len(uids)
        self._do(f"Return {n} Item{'s' if n != 1 else ''}", run)
        self._update_actions()
        self.statusBar().showMessage(f"Returned {n} item{'s' if n != 1 else ''}.", 5000)

    # =============================================================== labels
    def print_labels(self) -> None:
        uids = self._selected_in_view_order()
        if not uids:
            return
        dlg = LabelsDialog(self.model.db, uids, self, self._last_dir())
        if dlg.exec() and getattr(dlg, "saved_path", None):
            self._remember_dir(dlg.saved_path)
            self.statusBar().showMessage(f"Saved {len(uids)} labels to {dlg.saved_path}", 6000)

    # =============================================================== report
    def _shown_entries(self) -> list[tuple[str, int]]:
        """``(uid, depth)`` of every row the table shows, in the table's order,
        also the rows inside collapsed parents."""
        out: list[tuple[str, int]] = []

        def walk(parent: QModelIndex, depth: int) -> None:
            for r in range(self.proxy.rowCount(parent)):
                ix = self.proxy.index(r, 0, parent)
                uid = self.model.uid_for(self.proxy.mapToSource(ix))
                if uid:
                    out.append((uid, depth))
                walk(ix, depth + 1)
        walk(QModelIndex(), 0)
        return out

    def _report_entries(self, scope: str) -> list[tuple[str, int]]:
        if scope == REPORT_ALL:
            return [(it.uid, d) for it, d in self.model.db.walk()]
        entries = self._shown_entries()
        if scope == REPORT_SELECTED:
            sel = set(self._selected_uids())
            entries = [(u, d) for u, d in entries if u in sel]
            top = min((d for _u, d in entries), default=0)
            entries = [(u, d - top) for u, d in entries]
        return entries

    def _report_notes(self, scope: str) -> list[str]:
        notes = []
        if scope == REPORT_ALL:
            if any(it.hidden for it in self.model.db.items.values()):
                notes.append("Includes hidden items")
            return notes
        if scope == REPORT_SELECTED:
            notes.append("Selected items")
        else:
            if self.search.text().strip():
                notes.append(f"Search: “{self.search.text().strip()}”")
            if self.a_expiring.isChecked():
                notes.append("Only expired and expiring items")
        if self._sort is not None:
            col = self.model.db.column(self._sort[0])
            arrow = "↑" if self._sort[1] == Qt.SortOrder.AscendingOrder else "↓"
            notes.append(f"Sorted by {col.label if col else '?'} {arrow}")
        return notes

    def print_report(self) -> None:
        prefs = self.theme.settings
        dlg = ReportDialog(
            self.model.db, self._report_entries, self._report_notes,
            self.path.stem if self.path else "Items", bool(self._selected_uids()), self,
            self._last_dir(), prefs.expired_color, prefs.expiring_color,
            prefs.expiry_warning_days)
        if dlg.exec() and dlg.saved_path:
            self._remember_dir(dlg.saved_path)
            self.statusBar().showMessage(f"Saved the list to {dlg.saved_path}", 6000)

    # ======================================================== change history
    def show_history(self) -> None:
        dlg = getattr(self, "_history_dialog", None)
        if dlg is None:
            dlg = self._history_dialog = HistoryDialog(
                self.model, lambda uid: self._select(self.model.index_for(uid)),
                self._selected_uids, self.export_history, self)
        dlg.refresh()
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def export_history(self, rows, kind: str) -> None:
        csv_kind = kind == "csv"
        title = "Export History to CSV" if csv_kind else "Export History to Excel"
        suffix = ".csv" if csv_kind else ".xlsx"
        stem = f"{self.path.stem if self.path else 'assets'}-history"
        fn = self._save_name(title, suffix, "CSV (*.csv)" if csv_kind
                             else "Excel Workbook (*.xlsx)", stem)
        if not fn:
            return
        fn_export = export_history_csv if csv_kind else export_history_xlsx
        try:
            n = fn_export(self.model.db, rows, fn)
        except (OSError, ValueError) as e:
            QMessageBox.critical(self, title, f"Export failed:\n{e}")
            return
        self.statusBar().showMessage(f"Exported {n} changes to {fn}", 5000)

    # ============================================================ duplicates
    def find_duplicates(self) -> None:
        dlg = getattr(self, "_dups_dialog", None)
        if dlg is None:
            dlg = self._dups_dialog = DuplicatesDialog(
                self.model, lambda uid: self._select(self.model.index_for(uid)),
                self.remove_duplicates, self.merge_duplicates, self)
        dlg.refresh()
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def remove_duplicates(self, uids: list[str]) -> bool:
        """Remove ``uids`` (and their sub-items) as one undo step, after asking."""
        db = self.model.db
        top = [u for u in uids if not any(o != u and db.is_ancestor(o, u) for o in uids)]
        subs = sum(db.descendant_count(u) for u in top)
        msg = f"Remove {len(top)} duplicate item{'s' if len(top) != 1 else ''}"
        if subs:
            msg += f" and {subs} sub-item{'s' if subs != 1 else ''} inside them"
        parent = getattr(self, "_dups_dialog", None) or self
        if QMessageBox.question(parent, "Remove Duplicates", msg + "? You can undo this.") \
                != QMessageBox.StandardButton.Yes:
            return False
        n = len(top)
        self._do(f"Remove {n} Duplicate{'s' if n != 1 else ''}",
                 lambda: [self.model.remove_item(u) for u in top])
        self.statusBar().showMessage(
            f"Removed {n + subs} item{'s' if n + subs != 1 else ''}. Undo brings them back.", 6000)
        return True

    def merge_duplicates(self, plan: list[tuple[str, list[str]]]) -> bool:
        """Merge each ``(keep, others)`` as one undo step, after asking."""
        db = self.model.db
        n = sum(len(o) for _k, o in plan)
        keeps = [f"{k} {db.items[k].values.get('description') or ''}".strip() for k, _o in plan]
        shown = ", ".join(keeps[:3]) + (f" and {len(keeps) - 3} more" if len(keeps) > 3 else "")
        msg = (f"Merge {n} item{'s' if n != 1 else ''} into {len(plan)} "
               f"item{'s' if len(plan) != 1 else ''} ({shown})?\n\n"
               "Empty fields get the merged items' values. Where both items have a value, "
               "the kept item's value stays. Attachments and sub-items move to the kept "
               "item. Then the merged items are removed. You can undo this.")
        parent = getattr(self, "_dups_dialog", None) or self
        if QMessageBox.question(parent, "Merge Duplicates", msg) != QMessageBox.StandardButton.Yes:
            return False
        totals = {"filled": 0, "conflicts": 0, "attachments": 0, "children": 0}

        def run():
            for keep, others in plan:
                for other in others:
                    if other in db.items and keep in db.items:
                        for k, v in self.model.merge_item(keep, other).items():
                            totals[k] += v

        self._do(f"Merge {n} Duplicate{'s' if n != 1 else ''}", run)
        self._select(self.model.index_for(plan[0][0]))
        parts = [f"Merged {n} item{'s' if n != 1 else ''}"]
        if totals["filled"]:
            parts.append(f"filled {totals['filled']} empty field"
                         f"{'s' if totals['filled'] != 1 else ''}")
        if totals["attachments"] or totals["children"]:
            parts.append(f"moved {totals['attachments']} attachments and "
                         f"{totals['children']} sub-items")
        if totals["conflicts"]:
            parts.append(f"kept {totals['conflicts']} different value"
                         f"{'s' if totals['conflicts'] != 1 else ''} (see the history)")
        self.statusBar().showMessage(", ".join(parts) + ".", 8000)
        return True

    # ========================================================= copy and paste
    def _rows_in_view(self) -> list[QModelIndex]:
        """Every row the tree shows, top to bottom (column 0, proxy indexes)."""
        rows, ix = [], self.proxy.index(0, 0)
        while ix.isValid():
            rows.append(ix)
            ix = self.view.indexBelow(ix)
        return rows

    def _visible_columns(self) -> list[int]:
        """Logical column numbers in the order the header shows them."""
        h = self.view.header()
        return [h.logicalIndex(v) for v in range(h.count())
                if not h.isSectionHidden(h.logicalIndex(v))]

    def _selected_in_view_order(self) -> list[str]:
        selected = set(self._selected_uids())
        uids = [self.model.uid_for(self.proxy.mapToSource(r)) for r in self._rows_in_view()]
        return [u for u in uids if u in selected]

    def copy_cells(self) -> None:
        cur = self.view.currentIndex()
        uid = self._current_uid()
        if uid is None:
            return
        col = self.model.column_def(self.proxy.mapToSource(cur).column())
        uids = self._selected_in_view_order()
        if uid not in uids:
            uids = [uid]
        db = self.model.db
        text = to_tsv([[cell_text(col, db.get_value(db.items[u], col.key))] for u in uids])
        if len(uids) == 1:
            text = text.rstrip("\n")  # one cell: no line break after it
        QApplication.clipboard().setText(text)
        self.statusBar().showMessage(
            f"Copied {col.label}" + (f" from {len(uids)} rows" if len(uids) > 1 else ""), 4000)

    def copy_rows(self) -> None:
        uids = self._selected_in_view_order()
        if not uids:
            return
        cols = [self.model.column_def(c) for c in self._visible_columns()]
        db = self.model.db
        rows = [[c.label for c in cols]]
        rows += [[cell_text(c, db.get_value(db.items[u], c.key)) for c in cols] for u in uids]
        QApplication.clipboard().setText(to_tsv(rows))
        self.statusBar().showMessage(
            f"Copied {len(uids)} row{'s' if len(uids) != 1 else ''} with a header row", 4000)

    def paste_cells(self) -> None:
        grid = parse_tsv(QApplication.clipboard().text())
        cur = self.view.currentIndex()
        uid = self._current_uid()
        if not grid or uid is None:
            return
        db = self.model.db
        visible = self._visible_columns()
        start = self.proxy.mapToSource(cur).column()
        cols = [self.model.column_def(c) for c in visible[visible.index(start):]] \
            if start in visible else [self.model.column_def(start)]
        # A header row copied with Copy Rows names the columns: skip it.
        if len(grid) > 1 and [c.strip().casefold() for c in grid[0][:len(cols)]] == \
                [c.label.casefold() for c in cols[:len(grid[0])]]:
            grid = grid[1:]
        if len(grid) == 1 and len(grid[0]) == 1:
            # One value: fill the current column of every selected row.
            targets = self._selected_in_view_order()
            if uid not in targets:
                targets = [uid]
            grid = [[grid[0][0]]] * len(targets)
        else:
            # A block of cells: fill down from the current row, as shown.
            rows = [self.model.uid_for(self.proxy.mapToSource(r)) for r in self._rows_in_view()]
            targets = rows[rows.index(uid):][:len(grid)]
        changes, bad = [], 0
        for u, cells in zip(targets, grid):
            for col, text in zip(cols, cells):
                if not is_writable(col):
                    continue
                try:
                    value = parse_cell(col, text)
                except (ValueError, TypeError):
                    bad += 1
                    continue
                if db.items[u].values.get(col.key) != value:
                    changes.append((u, col.key, value))
        missing = len(grid) - len(targets)
        if changes:
            n = len(changes)
            self._do(f"Paste ({n} Cell{'s' if n != 1 else ''})",
                     lambda: [self.model.set_value(u, k, v) for u, k, v in changes])
        notes = [f"Pasted {len(changes)} cell{'s' if len(changes) != 1 else ''}."]
        if bad:
            notes.append(f"{bad} value{'s' if bad != 1 else ''} did not fit the column and "
                         f"{'were' if bad != 1 else 'was'} left out.")
        if missing > 0:
            notes.append(f"{missing} line{'s' if missing != 1 else ''} had no row below to go "
                         "into. Use Paste as New Items to add rows.")
        self.statusBar().showMessage(" ".join(notes), 8000)

    def paste_new_items(self) -> None:
        grid = parse_tsv(QApplication.clipboard().text())
        if not grid:
            return
        db = self.model.db
        mapping = header_mapping(grid[0], db.columns)
        if mapping is not None:
            grid = grid[1:]
        else:  # no header: the cells go into the columns as the table shows them
            mapping = {i: self.model.column_def(c).key
                       for i, c in enumerate(self._visible_columns())}
        if not grid:
            return
        records, bad = [], 0
        for cells in grid:
            values = {}
            for i, text in enumerate(cells):
                col = db.column(mapping.get(i, ""))
                if not is_writable(col):
                    continue
                try:
                    value = parse_cell(col, text)
                except (ValueError, TypeError):
                    bad += 1
                    continue
                if value is not None:
                    values[col.key] = value
            records.append(values)
        # New items go after the current item, at the same level.
        cur = self._current_uid()
        parent = db.items[cur].parent if cur else None
        row = db.row_of(cur) + 1 if cur else None
        n = len(records)

        def add() -> list[str]:
            made = []
            for i, values in enumerate(records):
                ix = self.model.add_item(parent, None if row is None else row + i, values)
                made.append(self.model.uid_for(ix))
            return made

        made = self._do(f"Paste {n} New Item{'s' if n != 1 else ''}", add)
        if made:
            self._select_many(made)
        msg = f"Added {n} item{'s' if n != 1 else ''}."
        if bad:
            msg += f" {bad} value{'s' if bad != 1 else ''} did not fit the column and " \
                   f"{'were' if bad != 1 else 'was'} left out."
        self.statusBar().showMessage(msg, 8000)

    # ===================================================== multi-row editing
    def _multi_edit_targets(self, proxy_index: QModelIndex) -> list[str]:
        """The rows an edit of ``proxy_index`` applies to: all selected rows when
        the edited row is one of several selected, otherwise none."""
        uid = self.model.uid_for(self.proxy.mapToSource(proxy_index))
        uids = self._selected_uids()
        return uids if len(uids) > 1 and uid in uids else []

    def _rows_affected(self, proxy_index: QModelIndex) -> int:
        return len(self._multi_edit_targets(proxy_index)) or 1

    def _multi_cell_edit(self, proxy_index: QModelIndex, raw) -> bool:
        """Apply a finished cell edit to every selected row (one undo step).

        Returns False to let the view make a normal one-cell edit.
        """
        targets = self._multi_edit_targets(proxy_index)
        src = self.proxy.mapToSource(proxy_index)
        col = self.model.column_def(src.column())
        if not targets or col is None or col.key == UID_KEY:
            return False
        try:
            value = col.coerce(raw)
        except (ValueError, TypeError):
            return False  # the one-cell path reports the bad value
        db = self.model.db
        uid = self.model.uid_for(src)
        if db.items[uid].values.get(col.key) == value:
            # Unchanged: do not copy this row's value over the others.
            return True
        changed = [u for u in targets if db.items[u].values.get(col.key) != value]
        self._do(f"Edit {col.label} ({len(targets)} Items)",
                 lambda: [self.model.set_value(u, col.key, value) for u in changed])
        self.statusBar().showMessage(
            f"Set {col.label} on {len(targets)} selected rows. Undo reverts all of them.", 5000)
        return True

    def _select(self, source_index: QModelIndex, edit: bool = False) -> None:
        pix = self.proxy.mapFromSource(source_index)
        if not pix.isValid():
            return
        parent = pix.parent()
        while parent.isValid():
            self.view.expand(parent)
            parent = parent.parent()
        self.view.selectionModel().setCurrentIndex(
            pix, QItemSelectionModel.SelectionFlag.ClearAndSelect
            | QItemSelectionModel.SelectionFlag.Rows)
        self.view.scrollTo(pix)
        if edit:
            self.view.edit(pix)

    def _update_actions(self, *_) -> None:
        uid = self._current_uid()
        sel = bool(self._selected_uids())
        db = self.model.db
        for a in (self.a_add_sub, self.a_dup, self.a_up, self.a_down,
                  self.a_indent, self.a_outdent):
            a.setEnabled(uid is not None)
        self.a_delete.setEnabled(sel)
        self.a_labels.setEnabled(sel)
        self.a_lend.setEnabled(sel)
        self.a_return.setEnabled(any(is_on_loan(db.items[u]) for u in self._selected_uids()
                                     if u in db.items))
        self.a_copy.setEnabled(uid is not None)
        self.a_copy_rows.setEnabled(sel)
        self.a_paste.setEnabled(uid is not None)
        selected = self._selected_uids()
        db_ = self.model.db
        self.a_hide.setEnabled(any(not db_.items[u].hidden for u in selected))
        self.a_unhide.setEnabled(any(db_.is_effectively_hidden(u) for u in selected))
        self.a_unhide_all.setEnabled(any(it.hidden for it in db_.items.values()))
        if uid is not None:
            row = db.row_of(uid)
            parent = db.items[uid].parent
            # While sorted, the shown order is not the saved order: no manual moves.
            self.a_up.setEnabled(row > 0 and self._sort is None)
            self.a_down.setEnabled(row < db.child_count(parent) - 1 and self._sort is None)
            self.a_indent.setEnabled(self._row_above(uid) is not None)
            self.a_outdent.setEnabled(parent is not None)
        self.a_sort_apply.setEnabled(self._sort is not None)
        self.a_sort_clear.setEnabled(self._sort is not None)
        has_file = self.path is not None
        self.a_compare_saved.setEnabled(has_file)
        self.a_compare_backup.setEnabled(has_file)

    def _update_status(self, *_) -> None:
        if self._bulk:
            return
        db = self.model.db
        expired, soon = db.expiry_summary()
        parts = [f"{len(db.items)} items"]
        if expired:
            parts.append(f"{expired} expired")
        if soon:
            days = self.theme.settings.expiry_warning_days
            parts.append(f"{soon} expiring within {days} days")
        hidden = sum(db.is_effectively_hidden(u) for u in db.items)
        if hidden:
            parts.append(f"{hidden} hidden" + ("" if self.proxy.show_hidden() else " (not shown)"))
        if self._sort is not None:
            col = self.model.db.column(self._sort[0])
            arrow = "↑" if self._sort[1] == Qt.SortOrder.AscendingOrder else "↓"
            parts.append(f"sorted by {col.label if col else '?'} {arrow}")
        self.status_label.setText("   ·   ".join(parts))
        self._update_actions()
        self.notifier.data_changed()

    # ======================================================== item editing
    def _prepare_for_insert(self) -> None:
        # A new, empty item would be hidden by an active filter.
        if self.proxy.is_filtering():
            self.search.clear()
            self.a_expiring.setChecked(False)

    def add_item(self) -> None:
        uid = self._current_uid()
        self._prepare_for_insert()
        if uid is None:
            ix = self._do("Add Item", lambda: self.model.add_item(None))
        else:
            item = self.model.db.items[uid]
            row = self.model.db.row_of(uid) + 1
            ix = self._do("Add Item", lambda: self.model.add_item(item.parent, row))
        self._select(ix, edit=True)

    def add_sub_item(self) -> None:
        uid = self._current_uid()
        if uid is None:
            return
        self._prepare_for_insert()
        ix = self._do("Add Sub-item", lambda: self.model.add_item(uid))
        self._select(ix, edit=True)

    def duplicate_item(self) -> None:
        uid = self._current_uid()
        if uid is None:
            return
        expanded = self._expanded_uids()
        ix = self._do("Duplicate", lambda: self.model.duplicate_item(uid))
        self._restore_expanded(expanded)
        self._select(ix)

    def delete_items(self) -> None:
        uids = self._selected_uids()
        if not uids:
            return
        db = self.model.db
        # Skip items whose ancestor is also selected; they go with the ancestor.
        top = [u for u in uids if not any(o != u and db.is_ancestor(o, u) for o in uids)]
        subs = sum(db.descendant_count(u) for u in top)
        if len(top) == 1:
            label = db.items[top[0]].values.get("description") or top[0]
            msg = f"Delete “{label}”"
        else:
            msg = f"Delete {len(top)} items"
        if subs:
            msg += f" and {subs} sub-item{'s' if subs != 1 else ''}"
        if QMessageBox.question(self, "Delete", msg + "?") != QMessageBox.StandardButton.Yes:
            return
        n = len(top) + subs
        self._do(f"Delete {n} Item{'s' if n != 1 else ''}",
                 lambda: [self.model.remove_item(u) for u in top])

    def move_sibling(self, delta: int) -> None:
        uid = self._current_uid()
        if uid is None:
            return
        db = self.model.db
        parent, row = db.items[uid].parent, db.row_of(uid) + delta
        if self._do("Move Up" if delta < 0 else "Move Down",
                    lambda: self.model.move_item(uid, parent, row)):
            self._select(self.model.index_for(uid))

    def _row_above(self, uid: str) -> str | None:
        """The sibling shown directly above ``uid`` (respects sorting and filtering)."""
        pix = self.proxy.mapFromSource(self.model.index_for(uid))
        if not pix.isValid() or pix.row() == 0:
            return None
        return self.model.uid_for(self.proxy.mapToSource(pix.sibling(pix.row() - 1, 0)))

    def indent(self) -> None:
        uid = self._current_uid()
        if uid is None:
            return
        db = self.model.db
        row = db.row_of(uid)
        if row == 0:
            return
        new_parent = self._row_above(uid)
        if new_parent is None:
            return
        if self._do("Indent", lambda: self.model.move_item(
                uid, new_parent, db.child_count(new_parent))):
            self._select(self.model.index_for(uid))

    def outdent(self) -> None:
        uid = self._current_uid()
        if uid is None:
            return
        db = self.model.db
        parent = db.items[uid].parent
        if parent is None:
            return
        grand = db.items[parent].parent
        if self._do("Outdent", lambda: self.model.move_item(uid, grand, db.row_of(parent) + 1)):
            self._select(self.model.index_for(uid))

    def _item_menu(self, pos) -> None:
        m = QMenu(self)
        for a in (self.a_undo, self.a_redo, None,
                  self.a_add, self.a_add_sub, self.a_dup, self.a_delete, None,
                  self.a_copy, self.a_copy_rows, self.a_paste, self.a_paste_new, None,
                  self.a_hide, self.a_unhide, None,
                  self.a_lend, self.a_return, self.a_labels, None,
                  self.a_up, self.a_down, self.a_indent, self.a_outdent):
            if a is None:
                m.addSeparator()
            elif a.isEnabled() or a not in (self.a_hide, self.a_unhide):
                m.addAction(a)  # only offer Hide / Unhide when they apply
        m.exec(self.view.viewport().mapToGlobal(pos))

    # ============================================================ undo/redo
    def _do(self, text: str, fn):
        """Run ``fn`` as one undoable step named ``text``; returns its result."""
        self._bulk = True
        try:
            return run_undoable(self.undo_stack, self.model, text, fn)
        finally:
            self._bulk = False
            self._update_status()

    def _history_applied(self, uids: list[str]) -> None:
        """After undo/redo: restore layout and select what changed."""
        self._apply_column_widths()  # a column change may have been undone
        self._apply_sort()
        self._restore_expanded(self._expanded_known)
        for uid in uids:  # make sure the affected rows can be seen
            parent = self.model.db.items[uid].parent
            while parent is not None:
                pix = self.proxy.mapFromSource(self.model.index_for(parent))
                if pix.isValid():
                    self.view.expand(pix)
                parent = self.model.db.items[parent].parent
        if uids:
            self._select_many(uids)
        self._update_status()

    def _database_replaced(self) -> None:
        self.undo_stack.clear()
        self._expanded_known.clear()

    def _track_expansion(self, proxy_index: QModelIndex, expanded: bool) -> None:
        uid = self.model.uid_for(self.proxy.mapToSource(proxy_index))
        if uid is None:
            return
        if expanded:
            self._expanded_known.add(uid)
        else:
            self._expanded_known.discard(uid)

    def expand_all(self) -> None:
        self.view.expandAll()
        self._expanded_known = {u for u in self.model.db.items if self.model.db.child_count(u)}

    def collapse_all(self) -> None:
        self.view.collapseAll()
        self._expanded_known.clear()

    # ========================================================= drag and drop
    def can_drop(self, uids: list[str], target: str | None, pos: DropPosition) -> bool:
        """A drop is allowed unless it would put an item inside itself."""
        db = self.model.db
        if not uids or any(u not in db.items for u in uids):
            return False
        if target is None:
            return True
        if target not in db.items:
            return False
        # Covers dropping on itself and on any of its own sub-items.
        return not any(db.is_ancestor(u, target) for u in uids)

    def drop_items(self, uids: list[str], target: str | None, pos: DropPosition) -> bool:
        """Move ``uids`` (kept in their current order) relative to ``target``."""
        pos = DropPosition(pos)
        uids = self._top_level_of(uids)
        if not self.can_drop(uids, target, pos):
            return False
        db = self.model.db
        if self._sort is not None:
            # Sorted view: position comes from the sort, so a drop only picks the parent.
            if pos is DropPosition.FIRST_CHILD:
                pos = DropPosition.INSIDE
            elif pos in (DropPosition.BEFORE, DropPosition.AFTER):
                pos, target = DropPosition.INSIDE, db.items[target].parent
                if target is None:
                    pos = DropPosition.END
        if pos is DropPosition.END:
            parent, mode = None, "append"
        elif pos is DropPosition.INSIDE:
            parent, mode = target, "append"
        elif pos is DropPosition.FIRST_CHILD:
            parent, mode = target, "after"
        else:
            parent = db.items[target].parent
            mode = "before" if pos is DropPosition.BEFORE else "after"
        anchor = target if pos is DropPosition.AFTER else None

        expanded = self._expanded_uids()

        def run() -> bool:
            nonlocal anchor
            moved = False
            for uid in uids:
                siblings = [c for c in db.children(parent) if c != uid]
                if mode == "append":
                    row = len(siblings)
                elif mode == "before":
                    row = siblings.index(target)
                else:  # after the anchor; first position when there is none yet
                    row = 0 if anchor is None else siblings.index(anchor) + 1
                    anchor = uid
                moved |= self.model.move_item(uid, parent, row)
            return moved

        n = len(uids)
        moved = self._do(f"Move {n} Item{'s' if n != 1 else ''}", run)

        self._restore_expanded(expanded)
        if parent is not None:
            pix = self.proxy.mapFromSource(self.model.index_for(parent))
            if pix.isValid():
                self.view.expand(pix)
        self._select_many(uids)
        if moved:
            self.statusBar().showMessage(
                f"Moved {n} item{'s' if n != 1 else ''}", 3000)
        return moved

    def _select_many(self, uids: list[str]) -> None:
        sm = self.view.selectionModel()
        sm.clearSelection()
        first = True
        for uid in uids:
            pix = self.proxy.mapFromSource(self.model.index_for(uid))
            if not pix.isValid():
                continue
            flags = QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows
            if first:
                sm.setCurrentIndex(pix, flags)
                self.view.scrollTo(pix)
                first = False
            else:
                sm.select(pix, flags)

    # ================================================================ hiding
    def _top_selected(self) -> list[str]:
        """Selected UIDs in tree order, leaving out items whose ancestor is also selected."""
        return self._top_level_of(self._selected_uids())

    def _top_level_of(self, uids: list[str]) -> list[str]:
        db = self.model.db
        uids = [u for u in uids if u in db.items]
        top = {u for u in uids if not any(o != u and db.is_ancestor(o, u) for o in uids)}
        return [it.uid for it, _ in db.walk() if it.uid in top]

    def hide_selected(self) -> None:
        uids = [u for u in self._top_selected() if not self.model.db.items[u].hidden]
        if not uids:
            return
        n = self._do("Hide", lambda: self.model.set_hidden(uids, True))
        msg = f"Hid {n} item{'s' if n != 1 else ''}"
        if not self.proxy.show_hidden():
            msg += " (Asset → Show Hidden Items to see them)"
        self.statusBar().showMessage(msg, 5000)
        self._update_status()

    def unhide_selected(self) -> None:
        db = self.model.db
        targets: list[str] = []
        for uid in self._selected_uids():
            # Unhide the item and any hidden ancestor, so it really becomes visible.
            u: str | None = uid
            while u is not None:
                if db.items[u].hidden and u not in targets:
                    targets.append(u)
                u = db.items[u].parent
        if targets:
            n = self._do("Unhide", lambda: self.model.set_hidden(targets, False))
            self.statusBar().showMessage(f"Unhid {n} item{'s' if n != 1 else ''}", 5000)
            self._update_status()

    def unhide_all(self) -> None:
        hidden = self.model.db.hidden_uids()
        n = self._do("Unhide All", lambda: self.model.set_hidden(hidden, False))
        if n:
            self.statusBar().showMessage(f"Unhid {n} item{'s' if n != 1 else ''}", 5000)
        self._update_status()

    def _show_hidden_toggled(self, *_) -> None:
        expanded = self._expanded_uids()
        current = self._current_uid()
        on = self.a_show_hidden.isChecked()
        self.proxy.set_show_hidden(on)
        self.settings.setValue("view/show_hidden", on)
        self._restore_expanded(expanded)
        if current:
            self._select(self.model.index_for(current))
        self._update_status()

    def _filter_changed(self, *_) -> None:
        self.proxy.set_text(self.search.text())
        self.proxy.set_expiring_only(self.a_expiring.isChecked())
        if self.proxy.is_filtering():
            self.view.expandAll()

    def _search_entered(self) -> None:
        """A UID typed (or scanned from a label's QR code) and Enter: go to that item.

        The search box is cleared and keeps the focus, so the next scan works too.
        """
        text = self.search.text().strip().casefold()
        uid = next((u for u in self.model.db.items if u.casefold() == text), None)
        if uid is None:
            return
        self.search.clear()
        note = ""
        if self.model.db.is_effectively_hidden(uid) and not self.a_show_hidden.isChecked():
            self.a_show_hidden.setChecked(True)
            self._show_hidden_toggled()
            note = " It is hidden, so hidden items are now shown."
        self._select(self.model.index_for(uid))
        label = self.model.db.items[uid].values.get("description") or uid
        self.statusBar().showMessage(f"Found {uid}: {label}.{note}", 6000)

    # ============================================================== columns
    def _expanded_uids(self) -> set[str]:
        out = set()
        for uid in self.model.db.items:
            if self.model.db.child_count(uid):
                pix = self.proxy.mapFromSource(self.model.index_for(uid))
                if pix.isValid() and self.view.isExpanded(pix):
                    out.add(uid)
        return out

    def _restore_expanded(self, uids: set[str]) -> None:
        for uid in uids:
            if uid in self.model.db.items:
                pix = self.proxy.mapFromSource(self.model.index_for(uid))
                if pix.isValid():
                    self.view.expand(pix)

    @staticmethod
    def _font_scale() -> float:
        """Interface font height relative to the system default font."""
        base = QFontMetrics(theme.system_font()).height()
        return QFontMetrics(QApplication.font()).height() / base if base else 1.0

    def _apply_column_widths(self) -> None:
        # Widths are saved at the default font size and scaled to the current one,
        # so changing the font neither clips text nor modifies the database.
        self._column_scale = self._font_scale()
        header = self.view.header()
        header.blockSignals(True)
        for i in range(self.model.columnCount()):
            header.resizeSection(i, round(self.model.column_def(i).width * self._column_scale))
        header.blockSignals(False)

    def _section_resized(self, logical: int, _old: int, new: int) -> None:
        if 0 <= logical < self.model.columnCount():
            col = self.model.column_def(logical)
            width = round(new / self._column_scale)
            if col.width != width:
                col.width = width
                self._untracked_change()

    def _change_columns(self, text: str, fn):
        """Run a column change as one undoable step; returns ``fn``'s result."""
        current = self._current_uid()
        result = self._do(text, lambda: self.model.change_columns(fn))
        self._apply_column_widths()
        self._apply_sort()
        self._restore_expanded(self._expanded_known)
        if current:
            self._select(self.model.index_for(current))
        return result

    def manage_columns(self) -> None:
        dlg = ColumnsDialog(self.model.db.columns, self)
        if not dlg.exec():
            return
        try:
            Database.check_columns(dlg.columns)
        except DatabaseError as e:
            QMessageBox.warning(self, "Columns", str(e))
            return
        self._change_columns("Change Columns", lambda: self.model.db.set_columns(dlg.columns))

    def _header_menu(self, pos) -> None:
        section = self.view.header().logicalIndexAt(pos)
        m = QMenu(self)
        if section >= 0:
            col = self.model.column_def(section)
            m.addAction(f"Sort by “{col.label}” Ascending").triggered.connect(
                lambda: self.set_sort(col.key, Qt.SortOrder.AscendingOrder))
            m.addAction(f"Sort by “{col.label}” Descending").triggered.connect(
                lambda: self.set_sort(col.key, Qt.SortOrder.DescendingOrder))
            if self._sort is not None:
                m.addAction(self.a_sort_clear)
                m.addAction(self.a_sort_apply)
            m.addSeparator()
        if section >= 0 and self.model.columnCount() > 1:
            col = self.model.column_def(section)
            hide = m.addAction(f"Hide “{col.label}”")
            hide.triggered.connect(lambda: self._hide_column(col.key))
        hidden = [c for c in self.model.db.columns if not c.visible]
        if hidden:
            sub = m.addMenu("Show Column")
            for c in hidden:
                sub.addAction(c.label).triggered.connect(
                    lambda _=False, k=c.key: self._show_column(k))
        m.addSeparator()
        m.addAction(self.a_columns)
        m.exec(self.view.header().mapToGlobal(pos))

    # ============================================================== sorting
    def _header_clicked(self, section: int) -> None:
        """Click cycles: ascending → descending → saved order."""
        if not 0 <= section < self.model.columnCount():
            return
        key = self.model.column_def(section).key
        if self._sort is None or self._sort[0] != key:
            self.set_sort(key, Qt.SortOrder.AscendingOrder)
        elif self._sort[1] == Qt.SortOrder.AscendingOrder:
            self.set_sort(key, Qt.SortOrder.DescendingOrder)
        else:
            self.clear_sort()

    def set_sort(self, key: str, order: Qt.SortOrder) -> None:
        self._sort = (key, order)
        self._apply_sort()

    def clear_sort(self) -> None:
        self._sort = None
        self._apply_sort()

    def _apply_sort(self) -> None:
        header = self.view.header()
        if self._sort is not None:
            key, order = self._sort
            col = next((i for i in range(self.model.columnCount())
                        if self.model.column_def(i).key == key), None)
            if col is None:  # column was removed or hidden
                self._sort = None
            else:
                current = self._current_uid()
                self.proxy.sort(col, order)
                header.setSortIndicatorShown(True)
                header.setSortIndicator(col, order)
                if current:
                    self.view.scrollTo(self.proxy.mapFromSource(self.model.index_for(current)))
        if self._sort is None:
            self.proxy.sort(-1)  # back to the saved order
            header.setSortIndicatorShown(False)
        self._update_status()

    def apply_sort_order(self) -> None:
        """Reorder every item's sub-items (and the top level) to match the sort."""
        if self._sort is None:
            return
        key, order = self._sort
        desc = order == Qt.SortOrder.DescendingOrder
        db = self.model.db
        label = db.column(key).label if db.column(key) else key

        def run() -> bool:
            moved = False
            for parent in [None] + [u for u in list(db.items) if db.child_count(u) > 1]:
                want = sorted_uids(db, list(db.children(parent)), key, desc)
                for i, u in enumerate(want):
                    if db.children(parent)[i] != u:
                        moved |= self.model.move_item(u, parent, i)
            return moved

        expanded = self._expanded_uids()
        moved = self._do(f"Sort by {label}", run)
        self.clear_sort()
        self._restore_expanded(expanded)
        self.statusBar().showMessage(
            f"Items are now saved in {label} order" if moved else "Already in that order", 4000)

    def _hide_column(self, key: str) -> None:
        col = self.model.db.column(key)
        self._change_columns(f"Hide Column {col.label}", lambda: setattr(col, "visible", False))

    def _show_column(self, key: str) -> None:
        col = self.model.db.column(key)
        self._change_columns(f"Show Column {col.label}", lambda: setattr(col, "visible", True))

    def import_data(self) -> None:
        fn, _ = QFileDialog.getOpenFileName(
            self, "Import from CSV or Excel", self._last_dir(),
            "Spreadsheets (*.csv *.tsv *.txt *.xlsx *.xlsm);;All Files (*)")
        if not fn:
            return
        self._remember_dir(fn)
        try:
            table = read_table(fn)
        except (OSError, ValueError, ImportError_) as e:
            QMessageBox.critical(self, "Import", f"Could not read {Path(fn).name}:\n{e}")
            return
        db = self.model.db
        sel = self._current_uid()
        label = (db.items[sel].values.get("description") or sel) if sel else None
        dlg = ImportDialog(db, fn, table, label, self)
        if not dlg.exec():
            return
        plan = dlg.plan()
        root = sel if dlg.under_selected.isChecked() else None
        self._prepare_for_insert()
        n = len(plan.rows)
        created = self._do(
            f"Import {n} Item{'s' if n != 1 else ''}",
            lambda: apply_plan(
                plan,
                lambda cols: self.model.change_columns(
                    lambda: [db.add_column(c) for c in cols]),
                lambda parent, values, uid: self.model.uid_for(
                    self.model.add_item(parent, None, values, uid=uid)),
                root))
        self._apply_column_widths()
        self._apply_sort()
        if root is not None:
            self.view.expand(self.proxy.mapFromSource(self.model.index_for(root)))
        self._select_many([u for u in created if db.items[u].parent == root])
        msg = f"Imported {len(created)} items from {Path(fn).name}"
        if plan.warnings:
            msg += f" with {len(plan.warnings) + plan.skipped_warnings} warnings (see the import preview)"
        self.statusBar().showMessage(msg, 8000)

    def import_columns(self) -> None:
        fn, _ = QFileDialog.getOpenFileName(self, "Import Column Definitions",
                                            self._last_dir(), COLS_FILTER)
        if not fn:
            return
        try:
            imported = Database.read_column_file(fn)
        except (OSError, ValueError, KeyError, DatabaseError) as e:
            QMessageBox.critical(self, "Import Columns", f"Could not import columns:\n{e}")
            return
        self._remember_dir(fn)
        added, updated = self._change_columns(
            "Import Columns", lambda: self.model.db.merge_columns(imported))
        self.statusBar().showMessage(f"Columns imported: {added} added, {updated} updated", 5000)

    def export_columns(self) -> None:
        fn = self._save_name("Export Column Definitions", COLUMNS_SUFFIX, COLS_FILTER, "columns")
        if not fn:
            return
        try:
            self.model.db.export_columns(fn)
        except OSError as e:
            QMessageBox.critical(self, "Export Columns", str(e))
            return
        self.statusBar().showMessage(f"Column definitions exported to {fn}", 5000)

    # ================================================================ files
    def _last_dir(self) -> str:
        if self.path:
            return str(self.path.parent)
        return str(self.settings.value("last_dir", str(Path.home())))

    def _remember_dir(self, fn: str) -> None:
        self.settings.setValue("last_dir", str(Path(fn).parent))

    def _save_name(self, title: str, suffix: str, filt: str, default_stem: str | None = None) -> str:
        stem = default_stem or (self.path.stem if self.path else "assets")
        fn, _ = QFileDialog.getSaveFileName(self, title,
                                            str(Path(self._last_dir()) / f"{stem}{suffix}"), filt)
        if fn and not Path(fn).suffix:
            fn += suffix
        if fn:
            self._remember_dir(fn)
        return fn

    def _set_path(self, path: Path | None) -> None:
        self.path = path
        name = path.name if path else "Untitled"
        self.setWindowTitle(f"{name}[*] — AssetMgr")
        self.setWindowFilePath(str(path) if path else "")
        self.undo_stack.setClean()
        self._untracked_changes = False
        self._refresh_modified()
        self._update_actions()  # the Compare commands need a file

    def _untracked_change(self) -> None:
        self._untracked_changes = True
        self._refresh_modified()

    def _refresh_modified(self, *_) -> None:
        self.setWindowModified(self._untracked_changes or not self.undo_stack.isClean())

    def _confirm_discard(self) -> bool:
        if not self.isWindowModified():
            return True
        r = QMessageBox.question(
            self, "Unsaved Changes", "Save changes to the current database?",
            QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel)
        if r == QMessageBox.StandardButton.Save:
            return self.save()
        return r == QMessageBox.StandardButton.Discard

    def new_database(self) -> None:
        if not self._confirm_discard():
            return
        self.model.set_database(Database())
        self._apply_column_widths()
        self._set_path(None)

    def open_database(self) -> None:
        if not self._confirm_discard():
            return
        fn, _ = QFileDialog.getOpenFileName(self, "Open Database", self._last_dir(), DB_FILTER)
        if fn:
            self._remember_dir(fn)
            self._load(Path(fn))

    def open_path(self, path: str) -> None:
        """Open a database file given by the OS (double-click, drag onto the app icon)."""
        if self.path is not None and Path(path).resolve() == self.path.resolve():
            self.raise_()
            return
        if self._confirm_discard():
            self._load(Path(path))

    def _load(self, path: Path) -> bool:
        try:
            db = Database.load(path)
        except (OSError, ValueError, KeyError, DatabaseError) as e:
            QMessageBox.critical(self, "Open", f"Could not open {path}:\n{e}")
            return False
        self.model.set_database(db)
        self._apply_column_widths()
        self.view.expandToDepth(0)
        self._set_path(path)
        self.settings.setValue("last_file", str(path))
        self.notifier.check()
        return True

    def save(self) -> bool:
        if self.path is None:
            return self.save_as()
        return self._write(self.path)

    def save_as(self) -> bool:
        fn = self._save_name("Save Database As", DB_SUFFIX, DB_FILTER)
        return bool(fn) and self._write(Path(fn))

    def _write(self, path: Path) -> bool:
        try:
            make_backup(path, self.theme.settings.backups_keep)
        except OSError as e:
            if QMessageBox.warning(
                    self, "Save", f"Could not make a backup of {path}:\n{e}\n\n"
                    "Save without a backup?",
                    QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Cancel) \
                    != QMessageBox.StandardButton.Save:
                return False
        try:
            self.model.db.save(path)
        except OSError as e:
            QMessageBox.critical(self, "Save", f"Could not save {path}:\n{e}")
            return False
        self._set_path(path)
        self.settings.setValue("last_file", str(path))
        self.statusBar().showMessage(f"Saved {path}", 4000)
        return True

    def restore_backup(self) -> None:
        if self.path is None:
            QMessageBox.information(self, "Restore Backup",
                                    "This database has no file yet, so it has no backups.")
            return
        dlg = BackupsDialog(self.path, self.theme.settings.backups_keep, self)
        if not dlg.exec() or dlg.chosen is None:
            return
        if dlg.action == "compare":
            self._compare_with_path(dlg.chosen, f"backup from {dlg.chosen_label}")
            return
        try:
            db = Database.load(dlg.chosen)
        except (OSError, ValueError, KeyError, DatabaseError) as e:
            QMessageBox.critical(self, "Restore Backup", f"Could not open {dlg.chosen}:\n{e}")
            return
        self.model.set_database(db)
        self._apply_column_widths()
        self.view.expandToDepth(0)
        self._untracked_change()
        self.statusBar().showMessage(
            f"Restored the backup from {dlg.chosen_label}. Save to keep it; "
            "the save makes a backup of the current file first.", 10000)

    # ============================================================== compare
    def compare_with_saved(self) -> None:
        if self.path is not None:
            self._compare_with_path(self.path, f"{self.path.name} (saved file)")

    def compare_with_backup(self) -> None:
        if self.path is None:
            return
        dlg = BackupsDialog(self.path, self.theme.settings.backups_keep, self,
                            compare_only=True)
        if dlg.exec() and dlg.chosen is not None:
            self._compare_with_path(dlg.chosen, f"backup from {dlg.chosen_label}")

    def compare_with_file(self) -> None:
        fn, _ = QFileDialog.getOpenFileName(self, "Compare With", self._last_dir(), DB_FILTER)
        if fn:
            self._remember_dir(fn)
            self._compare_with_path(Path(fn), fn)

    def _compare_with_path(self, path: Path, label: str) -> CompareDialog | None:
        try:
            other = Database.load(path)
        except (OSError, ValueError, KeyError, DatabaseError) as e:
            QMessageBox.critical(self, "Compare", f"Could not open {path}:\n{e}")
            return None
        dlg = getattr(self, "_compare_dialog", None)
        if dlg is None:
            dlg = self._compare_dialog = CompareDialog(
                self.model, other, label, lambda uid: self._select(self.model.index_for(uid)),
                self)
        else:
            dlg.set_other(other, label)
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()
        return dlg

    def _export(self, title: str, suffix: str, filt: str, fn_export) -> None:
        fn = self._save_name(title, suffix, filt)
        if not fn:
            return
        try:
            n = fn_export(self.model.db, fn)
        except (OSError, ValueError) as e:
            QMessageBox.critical(self, title, f"Export failed:\n{e}")
            return
        self.statusBar().showMessage(f"Exported {n} items to {fn}", 5000)

    def export_csv(self) -> None:
        self._export("Export to CSV", ".csv", "CSV (*.csv)", export_csv)

    def export_xlsx(self) -> None:
        prefs = self.theme.settings
        self._export("Export to Excel", ".xlsx", "Excel Workbook (*.xlsx)",
                     partial(export_xlsx, expired_color=prefs.expired_color,
                             expiring_color=prefs.expiring_color))

    def about(self) -> None:
        QMessageBox.about(
            self, "About AssetMgr",
            f"<b>AssetMgr {__version__}</b><p>Hardware and software configuration item "
            "manager.</p><p>Databases are single JSON files (<code>.amdb</code>); column "
            "definitions can be shared as <code>.amcols</code> files.</p>"
            "<p>Icons: <a href='https://lucide.dev'>Lucide</a> (ISC license).</p>")

    def show_alerted_items(self) -> None:
        """From a notification: show the window with only the items that need attention."""
        if self.isMinimized():
            self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()
        self.search.clear()
        self.a_expiring.setChecked(True)
        self._filter_changed()  # setChecked does not send "triggered"

    def closeEvent(self, e: QCloseEvent) -> None:
        if self._confirm_discard():
            self.notifier.shutdown()
            self.settings.setValue("geometry", self.saveGeometry())
            self.settings.setValue("window_state", self.saveState())
            e.accept()
        else:
            e.ignore()
