"""Side panel showing every field of the selected item, its notes and attachments.

With several items selected, the panel edits them together: a field shows the
shared value, or is empty with a "mixed values" hint, and a change applies to
every selected item as one undo step.  Attachments are per item, so the
attachment box is hidden then.

All edits go through the main window's undoable ``do(text, fn)``.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QDate, QFileSystemWatcher, QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QDoubleValidator, QFontDatabase
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateEdit,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QScrollArea,
    QStackedWidget,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..model import UID_KEY, Attachment, ColumnDef, ColumnType, ExpiryStatus, format_size
from . import theme
from .autocomplete import SuggestComboBox, SuggestLineEdit, suggestions_for
from .tree_model import AssetTreeModel

LARGE_ATTACHMENT = 10 * 1024 * 1024
_EMPTY_DATE = QDate(1900, 1, 1)
MIXED = "(mixed values)"
MIXED_HINT = "(mixed values: type to set all)"
_session_dir: Path | None = None


def _open_dir() -> Path:
    """A per-session folder for copies of attachments opened in other apps."""
    global _session_dir
    if _session_dir is None:
        _session_dir = Path(tempfile.mkdtemp(prefix="assetmgr-"))
    return _session_dir


class _NotesEdit(QPlainTextEdit):
    """Commits when focus leaves, or on Ctrl/Cmd+Enter."""

    committed = Signal()

    def focusOutEvent(self, e) -> None:
        super().focusOutEvent(e)
        self.committed.emit()

    def keyPressEvent(self, e) -> None:
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and \
                e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.committed.emit()
            return
        super().keyPressEvent(e)


def _short(col: ColumnDef | None, value: Any) -> str:
    if value is None or value == "":
        return "(empty)"
    text = col.format(value) if col else str(value)
    first = text.split("\n", 1)[0]
    if len(first) > 60:
        first = first[:57] + "…"
    elif first != text:
        first += " …"
    return f"“{first}”"


def describe_change(db, e: dict[str, Any]) -> str:
    """One history entry in words, e.g. 'Vendor: “HPE” → “Dell”'."""
    what = e.get("what")

    def name_of(uid: str | None) -> str:
        if uid is None:
            return "the top level"
        it = db.items.get(uid)
        return (it.values.get("description") or uid) if it else f"{uid} (deleted)"

    if what == "edit":
        col = db.column(e.get("field", ""))
        label = col.label if col else f"{e.get('field')} (removed column)"
        return f"{label}: {_short(col, e.get('old'))} → {_short(col, e.get('new'))}"
    if what == "create":
        src = e.get("source")
        return f"Created as a copy of {name_of(src)}" if src else "Created"
    if what == "move":
        if e.get("from_parent") == e.get("to_parent"):
            return "Moved to a new position in the same parent"
        return f"Moved from {name_of(e.get('from_parent'))} to {name_of(e.get('to_parent'))}"
    simple = {"hide": "Hidden", "unhide": "Unhidden"}
    if what in simple:
        return simple[what]
    name = f"“{e.get('name', '')}”"
    files = {"attach": f"Attached {name}", "link": f"Linked {name}",
             "detach": f"Removed attachment {name}", "update": f"Updated attachment {name}",
             "embed": f"Embedded a copy of {name}"}
    if what in files:
        return files[what]
    if what == "rename":
        return f"Renamed attachment “{e.get('old')}” to “{e.get('new')}”"
    return str(what)


class OpenedCopies(QObject):
    """Watches the temporary copies of embedded attachments opened in other apps.

    When the user saves a copy in the other app, ``saved(path)`` fires (once,
    after a short pause, because editors often write a file in several steps).

    QFileSystemWatcher gives a quick response, but on Windows it can miss a
    save that renames a new file over the copy.  So a timer also compares
    each copy's modification time, size and file ID once a second.  The
    receiver ignores a notice when the content did not change.
    """

    POLL_MS = 1000

    saved = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.copies: dict[str, tuple[str, str]] = {}  # path -> (item uid, sha256 of content)
        self._watcher = QFileSystemWatcher(self)
        self._watcher.fileChanged.connect(self._changed)
        self._pending: set[str] = set()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(400)
        self._timer.timeout.connect(self._flush)
        self._stats: dict[str, tuple | None] = {}
        self._poll = QTimer(self)
        self._poll.setInterval(self.POLL_MS)
        self._poll.timeout.connect(self._check_stats)

    @staticmethod
    def _stat(path: str) -> tuple | None:
        try:
            st = os.stat(path)
        except OSError:
            return None
        return (st.st_mtime_ns, st.st_size, st.st_ino)

    def watch(self, path: str, uid: str, sha: str) -> None:
        self.copies[path] = (uid, sha)
        self._stats[path] = self._stat(path)
        if path not in self._watcher.files():
            self._watcher.addPath(path)
        self._poll.start()

    def clear(self) -> None:
        if self._watcher.files():
            self._watcher.removePaths(self._watcher.files())
        self.copies.clear()
        self._stats.clear()
        self._pending.clear()
        self._poll.stop()

    def _check_stats(self) -> None:
        for path in list(self.copies):
            now = self._stat(path)
            if now is not None and now != self._stats.get(path):
                self._stats[path] = now
                self._changed(path)

    def _changed(self, path: str) -> None:
        # Many editors save by writing a new file and renaming it over the old
        # one, which ends the watch: watch the new file again.
        if path not in self._watcher.files() and Path(path).exists():
            self._watcher.addPath(path)
        if path in self.copies:
            self._stats[path] = self._stat(path)
            self._pending.add(path)
            self._timer.start()

    def _flush(self) -> None:
        for path in sorted(self._pending):
            if path not in self._watcher.files() and Path(path).exists():
                self._watcher.addPath(path)
            self.saved.emit(path)
        self._pending.clear()


class _AttachmentList(QListWidget):
    """List that accepts files dragged in from Finder / Explorer.

    Holding Alt (Option on macOS) while dropping links the files instead of
    embedding them.
    """

    filesDropped = Signal(list, bool)  # paths, link

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setDragDropMode(QListWidget.DragDropMode.DropOnly)

    def _files(self, e) -> list[str]:
        md = e.mimeData()
        if not md.hasUrls():
            return []
        return [u.toLocalFile() for u in md.urls() if u.isLocalFile() and Path(u.toLocalFile()).is_file()]

    def dragEnterEvent(self, e) -> None:
        if self._files(e):
            e.acceptProposedAction()
        else:
            e.ignore()

    def dragMoveEvent(self, e) -> None:
        self.dragEnterEvent(e)

    def dropEvent(self, e) -> None:
        files = self._files(e)
        if files:
            e.acceptProposedAction()
            link = bool(e.modifiers() & Qt.KeyboardModifier.AltModifier)
            self.filesDropped.emit(files, link)


class DetailPanel(QWidget):
    message = Signal(str)  # for the status bar

    def __init__(self, model: AssetTreeModel, do: Callable[[str, Callable[[], Any]], Any],
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.model = model
        self._do = do
        self.uid: str | None = None        # the item, when exactly one is shown
        self.uids: list[str] = []          # every item shown (one or more)
        self._fields: dict[str, QWidget] = {}
        # What each field showed when loaded. A field commits only if the user
        # changed it, so leaving a "mixed" field never overwrites values.
        self._shown: dict[str, Any] = {}
        self._loading = False

        # --- placeholder page
        self.placeholder = QLabel("Select an item to see its details.")
        self.placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.placeholder.setWordWrap(True)
        self.placeholder.setEnabled(False)

        # --- item page
        self.title = QLabel()
        f = self.title.font()
        f.setPointSizeF(f.pointSizeF() * 1.25)
        f.setBold(True)
        self.title.setFont(f)
        self.title.setWordWrap(True)
        self.title.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.subtitle = QLabel()
        self.subtitle.setWordWrap(True)
        self.subtitle.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.badges = QLabel()
        self.badges.setTextFormat(Qt.TextFormat.RichText)

        self.form_box = QGroupBox("Fields")
        self.form = QFormLayout(self.form_box)
        self.form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.notes_box = QWidget()
        self.notes_layout = QVBoxLayout(self.notes_box)
        self.notes_layout.setContentsMargins(0, 0, 0, 0)

        self.att_box = QGroupBox("Attachments")
        self.att_list = _AttachmentList()
        self.att_list.setMaximumHeight(130)
        self.att_list.filesDropped.connect(self.attach_files)
        self.att_list.currentRowChanged.connect(self._show_preview)
        self.att_list.itemDoubleClicked.connect(lambda _: self.open_attachment())
        alt = "Option" if sys.platform == "darwin" else "Alt"
        self.att_hint = QLabel(f"Drop files here or use Add. Hold {alt} while dropping "
                               "to link to the files instead of storing copies.")
        self.att_hint.setWordWrap(True)
        self.att_hint.setEnabled(False)
        self.btn_add = self._tool("paperclip", "Embed files: store copies in the database",
                                  self.add_attachments)
        add_menu = QMenu(self.btn_add)
        add_menu.addAction("Embed Files…", self.add_attachments).setToolTip(
            "Store copies of the files inside the database")
        add_menu.addAction("Link to Files…", lambda: self.add_attachments(link=True)).setToolTip(
            "Store only where the files are. The files stay where they are.")
        add_menu.setToolTipsVisible(True)
        self.btn_add.setMenu(add_menu)
        self.btn_add.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        self.btn_open = self._tool("external-link", "Open", self.open_attachment)
        self.btn_save = self._tool("download", "Save as…", self.save_attachment)
        self.btn_rename = self._tool("pencil", "Rename…", self.rename_attachment)
        self.btn_embed = self._tool("package", "Embed a copy: store the linked file's current "
                                    "content in the database", self.embed_attachment)
        self.btn_remove = self._tool("x", "Remove", self.remove_attachment)
        row = QHBoxLayout()
        for b in (self.btn_add, self.btn_open, self.btn_save, self.btn_rename, self.btn_embed,
                  self.btn_remove):
            row.addWidget(b)
        row.addStretch(1)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.preview.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.preview.setMinimumHeight(140)
        self.preview.setPlaceholderText("Select a text attachment to preview it.")
        al = QVBoxLayout(self.att_box)
        al.addLayout(row)
        al.addWidget(self.att_list)
        al.addWidget(self.att_hint)
        al.addWidget(self.preview)

        self.history_box = QGroupBox("History")
        self.history = QTreeWidget()
        self.history.setHeaderLabels(["When", "Who", "Change"])
        self.history.setRootIsDecorated(False)
        self.history.setAlternatingRowColors(True)
        self.history.setUniformRowHeights(True)
        self.history.setMinimumHeight(150)
        self.history.setWordWrap(False)
        hl = QVBoxLayout(self.history_box)
        hl.addWidget(self.history)

        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.addWidget(self.title)
        lay.addWidget(self.subtitle)
        lay.addWidget(self.badges)
        lay.addWidget(self.form_box)
        lay.addWidget(self.notes_box)
        lay.addWidget(self.att_box)
        lay.addWidget(self.history_box)
        lay.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(inner)

        self.stack = QStackedWidget()
        self.stack.addWidget(self.placeholder)
        self.stack.addWidget(scroll)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self.stack)
        self.setMinimumWidth(300)

        model.dataChanged.connect(self._model_changed)
        model.attachmentsChanged.connect(self._attachments_changed)
        model.modelReset.connect(self._rebuild_fields)
        model.rowsRemoved.connect(lambda *_: self._check_exists())
        model.databaseReplaced.connect(self._database_replaced)
        model.historyChanged.connect(
            lambda uid: self._load_history() if uid == self.uid else None)
        self.opened = OpenedCopies(self)
        self.opened.saved.connect(self._copy_saved)
        self._rebuild_fields()
        self.show_items([])

    def _tool(self, icon: str, tip: str, slot) -> QToolButton:
        b = QToolButton()
        b.setToolTip(tip)
        b.setProperty("lucide", icon)
        b.clicked.connect(slot)
        b.setIcon(theme.icon(icon))
        return b

    def refresh_icons(self) -> None:
        for b in self.findChildren(QToolButton):
            name = b.property("lucide")
            if name:
                b.setIcon(theme.icon(name))

    # ------------------------------------------------------------ selection
    @property
    def multi(self) -> bool:
        return len(self.uids) > 1

    def show_items(self, uids: list[str]) -> None:
        self.uids = [u for u in uids if u in self.model.db.items]
        self.uid = self.uids[0] if len(self.uids) == 1 else None
        if self.uids:
            self.stack.setCurrentIndex(1)
            self._load()
        else:
            self.placeholder.setText("Select an item to see its details.")
            self.stack.setCurrentIndex(0)

    def _check_exists(self) -> None:
        alive = [u for u in self.uids if u in self.model.db.items]
        if alive != self.uids:
            self.show_items(alive)

    def _model_changed(self, top_left, bottom_right, roles=()) -> None:
        if not self.uids:
            return
        u = self.model.uid_for(top_left)
        if not u:
            return
        if u in self.uids or (self.uid and self.model.db.is_ancestor(u, self.uid)):
            self._load(keep_focus=True)

    def _attachments_changed(self, uid: str) -> None:
        if uid == self.uid:
            self._load_attachments()

    # ---------------------------------------------------------------- fields
    def _rebuild_fields(self) -> None:
        while self.form.rowCount():
            self.form.removeRow(0)
        while self.notes_layout.count():
            w = self.notes_layout.takeAt(0).widget()
            if w:
                w.hide()           # deleteLater() waits for the event loop;
                w.setParent(None)  # detach now so it cannot linger on screen
                w.deleteLater()
        self._fields.clear()
        for col in self.model.db.columns:
            w = self._make_field(col)
            self._fields[col.key] = w
            label = col.label + ("" if col.visible else " (hidden column)")
            if col.multiline:
                title = QLabel(f"<b>{label}</b>")
                self.notes_layout.addWidget(title)
                self.notes_layout.addWidget(w)
            else:
                self.form.addRow(label + ":", w)
        if self.uids:
            self._load()

    def _make_field(self, col: ColumnDef) -> QWidget:
        key = col.key
        if key == UID_KEY:
            w = QLabel()
            w.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            return w
        if col.multiline:
            w = _NotesEdit()
            w.setMinimumHeight(110)
            w.setPlaceholderText("Ctrl+Enter or click away to save")
            w.committed.connect(lambda k=key, e=w: self._commit_if_changed(k, e.toPlainText()))
            return w
        if col.type is ColumnType.DATE:
            w = QDateEdit()
            w.setCalendarPopup(True)
            w.setDisplayFormat("yyyy-MM-dd")
            w.setMinimumDate(_EMPTY_DATE)
            w.setSpecialValueText(" ")
            w.editingFinished.connect(lambda k=key, e=w: self._commit_date(k, e))
            w.calendarWidget().clicked.connect(lambda _d, k=key, e=w: self._commit_date(k, e))
            w.dateChanged.connect(lambda _d, e=w: e.setSpecialValueText(" ")
                                  if e.specialValueText() != " " and not self._loading else None)
            return w
        if col.type is ColumnType.CHOICE:
            w = SuggestComboBox(lambda k=key: self._suggestions(k))
            w.refresh_suggestions()
            w.activated.connect(lambda _i, k=key, e=w: self._commit_if_changed(k, e.currentText()))
            w.lineEdit().editingFinished.connect(
                lambda k=key, e=w: self._commit_if_changed(k, e.currentText()))
            return w
        if col.type is ColumnType.BOOL:
            w = QCheckBox()
            # A mixed Yes/No field is partly checked; the first click makes it checked.
            w.clicked.connect(lambda _c, k=key, e=w: self._commit(
                k, e.checkState() != Qt.CheckState.Unchecked))
            return w
        if col.type is ColumnType.NUMBER:
            w = QLineEdit()
            w.setValidator(QDoubleValidator(w))
        else:
            w = SuggestLineEdit(lambda k=key: self._suggestions(k))
        w.editingFinished.connect(lambda k=key, e=w: self._commit_if_changed(k, e.text()))
        return w

    def _suggestions(self, key: str) -> list[str]:
        return suggestions_for(self.model.db, self.model.db.column(key))

    def _commit_date(self, key: str, editor: QDateEdit) -> None:
        d = editor.date()
        self._commit_if_changed(key, None if d == _EMPTY_DATE else d.toString("yyyy-MM-dd"))

    def _commit_if_changed(self, key: str, raw: Any) -> None:
        """Commit only what the user changed: tabbing through a field is not an edit."""
        if self._loading or raw == self._shown.get(key):
            return
        self._commit(key, raw)

    def _commit(self, key: str, raw: Any) -> None:
        if self._loading:
            return
        targets = [u for u in self.uids if u in self.model.db.items]
        col = self.model.db.column(key)
        if not targets or col is None:
            return
        try:
            value = col.coerce(raw)
        except (ValueError, TypeError):
            QMessageBox.warning(self, "Invalid value",
                                f"“{raw}” is not a valid {col.type.value} for {col.label}.")
            self._load()
            return
        items = self.model.db.items
        changed = [u for u in targets if items[u].values.get(key) != value]
        if not changed:
            self._load(keep_focus=True)  # e.g. a mixed checkbox: show the real state
            return
        text = f"Edit {col.label}"
        if len(targets) > 1:
            text += f" ({len(targets)} Items)"
        self._do(text, lambda: [self.model.set_value(u, key, value) for u in changed])

    def _load(self, keep_focus: bool = False) -> None:
        db = self.model.db
        items = [db.items[u] for u in self.uids if u in db.items]
        if not items:
            return
        self._loading = True
        try:
            if len(items) == 1:
                self._load_header(items[0])
            else:
                self._load_multi_header(items)
            focus = self.focusWidget() if keep_focus else None
            for key, w in self._fields.items():
                if focus is not None and (w is focus or w.isAncestorOf(focus)):
                    continue  # do not overwrite what the user is typing
                col = db.column(key)
                values = [db.get_value(it, key) for it in items]
                mixed = any(v != values[0] for v in values[1:])
                self._show_value(key, w, col, None if mixed else values[0], mixed, len(items))
        finally:
            self._loading = False
        self.att_box.setVisible(len(items) == 1)
        self.history_box.setVisible(len(items) == 1)
        if len(items) == 1:
            self._load_attachments()
            self._load_history()

    def _load_header(self, item) -> None:
        db = self.model.db
        desc = item.values.get("description") or "(no description)"
        self.title.setText(desc)
        path = []
        p = item.parent
        while p is not None:
            path.append(db.items[p].values.get("description") or p)
            p = db.items[p].parent
        sub = [item.uid]
        if item.values.get("item_type"):
            sub.append(str(item.values["item_type"]))
        sub.append("in " + " › ".join(reversed(path)) if path else "top level")
        n = db.child_count(item.uid)
        if n:
            sub.append(f"{n} sub-item{'s' if n != 1 else ''}")
        self.subtitle.setText("  ·  ".join(sub))
        badges = []
        if item.hidden:
            badges.append("Hidden")
        elif db.is_effectively_hidden(item.uid):
            badges.append("Hidden (inside a hidden item)")
        st = db.expiry_status(item)
        if st is ExpiryStatus.EXPIRED:
            badges.append("<span style='color:#dc2626'>Expired</span>")
        elif st is ExpiryStatus.SOON:
            badges.append("<span style='color:#d97706'>Expiring soon</span>")
        self.badges.setText("  ·  ".join(badges))
        self.badges.setVisible(bool(badges))

    def _load_multi_header(self, items) -> None:
        db = self.model.db
        n = len(items)
        self.title.setText(f"{n} items selected")
        self.subtitle.setText(f"A change here applies to all {n} items. "
                              f"Fields that differ show “{MIXED}”.")
        badges = []
        hidden = sum(1 for it in items if db.is_effectively_hidden(it.uid))
        expired = sum(1 for it in items if db.expiry_status(it) is ExpiryStatus.EXPIRED)
        soon = sum(1 for it in items if db.expiry_status(it) is ExpiryStatus.SOON)
        if hidden:
            badges.append(f"{hidden} hidden")
        if expired:
            badges.append(f"<span style='color:#dc2626'>{expired} expired</span>")
        if soon:
            badges.append(f"<span style='color:#d97706'>{soon} expiring soon</span>")
        self.badges.setText("  ·  ".join(badges))
        self.badges.setVisible(bool(badges))

    def _show_value(self, key: str, w: QWidget, col: ColumnDef | None, value: Any,
                    mixed: bool, count: int) -> None:
        """Put ``value`` (or the mixed-values state) into field ``w``."""
        if isinstance(w, QLabel):  # UID
            w.setText(f"({count} items)" if count > 1 else str(value))
            return
        if isinstance(w, QCheckBox):
            w.setTristate(mixed)
            w.setCheckState(Qt.CheckState.PartiallyChecked if mixed else
                            Qt.CheckState.Checked if value else Qt.CheckState.Unchecked)
            w.setToolTip(MIXED if mixed else "")
            return
        if isinstance(w, QDateEdit):
            d = QDate.fromString(value, "yyyy-MM-dd") if value else QDate()
            w.setSpecialValueText(MIXED if mixed else " ")  # shown at the empty date
            w.setDate(d if d.isValid() else _EMPTY_DATE)
            self._shown[key] = value if not mixed else None
            return
        text = "" if value is None or mixed else (col.format(value) if col else str(value))
        if isinstance(w, QPlainTextEdit):
            w.setPlaceholderText(MIXED_HINT if mixed else "Ctrl+Enter or click away to save")
            if w.toPlainText() != text:
                w.setPlainText(text)
        elif isinstance(w, QComboBox):
            w.setCurrentText(text)
            w.lineEdit().setPlaceholderText(MIXED_HINT if mixed else "")
        elif isinstance(w, QLineEdit):
            w.setText(text)
            w.setPlaceholderText(MIXED_HINT if mixed else "")
        self._shown[key] = text

    # --------------------------------------------------------------- history
    HISTORY_SHOWN = 500

    def _load_history(self) -> None:
        self.history.clear()
        item = self.model.db.items.get(self.uid) if self.uid else None
        if item is None:
            return
        entries = list(reversed(item.history))  # newest first
        for e in entries[:self.HISTORY_SHOWN]:
            when = str(e.get("at", "")).replace("T", " ")[:16]
            text = describe_change(self.model.db, e)
            row = QTreeWidgetItem([when, str(e.get("by", "")), text])
            row.setToolTip(2, text)
            row.setToolTip(0, str(e.get("at", "")))
            self.history.addTopLevelItem(row)
        n = len(entries)
        if n > self.HISTORY_SHOWN:
            self.history.addTopLevelItem(QTreeWidgetItem(
                ["", "", f"… {n - self.HISTORY_SHOWN} older changes not shown"]))
        self.history_box.setTitle(f"History ({n})" if n else "History")
        if not n:
            self.history.addTopLevelItem(QTreeWidgetItem(
                ["", "", "No changes recorded yet."]))
        for c in (0, 1):
            self.history.resizeColumnToContents(c)

    # ----------------------------------------------------------- attachments
    def _attachments(self) -> list[Attachment]:
        if self.uid is None or self.uid not in self.model.db.items:
            return []
        return self.model.db.items[self.uid].attachments

    def _load_attachments(self) -> None:
        row = self.att_list.currentRow()
        self.att_list.clear()
        for a in self._attachments():
            if not a.exists:
                it = QListWidgetItem(theme.icon("file-warning"), f"{a.name}    (missing)")
                it.setToolTip(f"{a.name}\nLinked file not found:\n{a.link}")
            elif a.is_link:
                it = QListWidgetItem(theme.icon("link"), f"{a.name}    {format_size(a.size)}")
                it.setToolTip(f"{a.name}\nLinked file: {a.link}\n{format_size(a.size)}, "
                              f"linked {a.added or 'unknown'}")
            else:
                it = QListWidgetItem(theme.icon("paperclip"), f"{a.name}    {format_size(a.size)}")
                it.setToolTip(f"{a.name}\nStored in the database\n{format_size(a.size)}, "
                              f"added {a.added or 'unknown'}\nSHA-256 {a.sha256[:16]}…")
            self.att_list.addItem(it)
        n = self.att_list.count()
        self.att_box.setTitle(f"Attachments ({n})" if n else "Attachments")
        self.att_hint.setVisible(n == 0)
        if n:
            self.att_list.setCurrentRow(max(0, min(row, n - 1)))
        self._show_preview(self.att_list.currentRow())

    def _selected_attachment(self) -> tuple[int, Attachment] | None:
        i = self.att_list.currentRow()
        atts = self._attachments()
        return (i, atts[i]) if 0 <= i < len(atts) else None

    def _show_preview(self, row: int) -> None:
        sel = self._selected_attachment()
        for b in (self.btn_open, self.btn_save, self.btn_rename, self.btn_remove):
            b.setEnabled(sel is not None)
        a = sel[1] if sel else None
        self.btn_embed.setVisible(a is not None and a.is_link)
        self.btn_embed.setEnabled(a is not None and a.is_link and a.exists)
        if a is not None:
            self.btn_open.setEnabled(a.exists)
            self.btn_save.setEnabled(a.exists)
            self.btn_open.setToolTip("Open the linked file" if a.is_link else
                                     "Open a copy. Changes you save there are stored "
                                     "back into the database.")
        if a is None:
            self.preview.clear()
            return
        if not a.exists:
            self.preview.setPlainText(f"(The linked file is missing:\n{a.link})")
            return
        text = a.text(limit=1_000_000)
        if text is None:
            self.preview.setPlainText(
                f"({format_size(a.size)}; not shown here: binary or too large to preview."
                " Use Open or Save As.)")
        else:
            self.preview.setPlainText(text)

    def add_attachments(self, link: bool = False) -> None:
        if self.uid is None:
            return
        files, _ = QFileDialog.getOpenFileNames(
            self, "Link to Files" if link else "Embed Files")
        if files:
            self.attach_files(files, link)

    def attach_files(self, files: list[str], link: bool = False) -> None:
        if self.uid is None:
            return
        if not link:
            big = [f for f in files if Path(f).stat().st_size > LARGE_ATTACHMENT]
            if big and QMessageBox.question(
                    self, "Large Files",
                    f"{len(big)} file(s) are over {format_size(LARGE_ATTACHMENT)}. Embedded "
                    "files are stored inside the database file, which will grow by that much. "
                    "Embed anyway? (To keep the database small, choose No, then use "
                    "Add → Link to Files.)"
            ) != QMessageBox.StandardButton.Yes:
                return
        try:
            atts = [Attachment.from_file(f, link=link) for f in files]
        except OSError as e:
            QMessageBox.critical(self, "Attach", f"Could not read file:\n{e}")
            return
        uid = self.uid
        n = len(atts)
        verb = "Link" if link else "Attach"
        self._do(f"{verb} {n} File{'s' if n != 1 else ''}",
                 lambda: [self.model.add_attachment(uid, a) for a in atts])
        self.att_list.setCurrentRow(self.att_list.count() - 1)

    def open_attachment(self) -> None:
        sel = self._selected_attachment()
        if sel is None:
            return
        a = sel[1]
        if a.is_link:
            if not a.exists:
                QMessageBox.warning(self, "Open Attachment", f"The linked file is missing:\n{a.link}")
                return
            QDesktopServices.openUrl(QUrl.fromLocalFile(a.link))
            return
        sha = a.sha256
        folder = _open_dir() / sha[:12]
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / Path(a.name).name
        target.write_bytes(a.data)
        self.opened.watch(str(target), self.uid, sha)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))

    def _copy_saved(self, path: str) -> None:
        """A copy opened with Open was saved in another app: store its new content."""
        uid, old_sha = self.opened.copies.get(path, (None, ""))
        item = self.model.db.items.get(uid) if uid else None
        try:
            data = Path(path).read_bytes()
        except OSError:
            return
        if item is None:
            return
        new = Attachment(name="", data=data)
        if new.sha256 == old_sha:
            return  # touched but not changed
        index = next((i for i, a in enumerate(item.attachments)
                      if not a.is_link and a.sha256 == old_sha), None)
        if index is None:
            self.message.emit(f"Not saved: the attachment for {Path(path).name} was removed "
                              "or changed in AssetMgr.")
            return
        old = item.attachments[index]
        new.name, new.added = old.name, old.added
        self._do(f"Update Attachment “{old.name}”",
                 lambda: self.model.replace_attachment(uid, index, new))
        self.opened.watch(path, uid, new.sha256)
        self.message.emit(f"Saved changes to “{old.name}” into the database. "
                          "Undo reverts them.")

    def _database_replaced(self) -> None:
        self.opened.clear()

    def save_attachment(self) -> None:
        sel = self._selected_attachment()
        if sel is None:
            return
        fn, _ = QFileDialog.getSaveFileName(self, "Save Attachment As",
                                            str(Path.home() / sel[1].name))
        if fn:
            try:
                Path(fn).write_bytes(sel[1].read())
            except OSError as e:
                QMessageBox.critical(self, "Save Attachment", str(e))

    def embed_attachment(self) -> None:
        """Replace a link with a copy of the file stored in the database."""
        sel = self._selected_attachment()
        if sel is None or not sel[1].is_link:
            return
        i, a = sel
        try:
            data = a.read()
        except OSError as e:
            QMessageBox.critical(self, "Embed Attachment", f"Could not read the file:\n{e}")
            return
        uid = self.uid
        new = Attachment(name=a.name, data=data, added=a.added)
        self._do(f"Embed “{a.name}”", lambda: self.model.replace_attachment(uid, i, new))

    def rename_attachment(self) -> None:
        sel = self._selected_attachment()
        if sel is None:
            return
        name, ok = QInputDialog.getText(self, "Rename Attachment", "Name:", text=sel[1].name)
        name = name.strip()
        if ok and name and name != sel[1].name:
            uid, i = self.uid, sel[0]
            self._do("Rename Attachment", lambda: self.model.rename_attachment(uid, i, name))

    def remove_attachment(self) -> None:
        sel = self._selected_attachment()
        if sel is None:
            return
        a = sel[1]
        extra = " The file itself stays where it is." if a.is_link else ""
        if QMessageBox.question(self, "Remove Attachment",
                                f"Remove “{a.name}” from this item?{extra}") \
                != QMessageBox.StandardButton.Yes:
            return
        uid, i = self.uid, sel[0]
        self._do("Remove Attachment", lambda: self.model.remove_attachment(uid, i))
