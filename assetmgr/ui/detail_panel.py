"""Side panel showing every field of the selected item, its notes and attachments.

All edits go through the main window's undoable ``do(text, fn)``.
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QDate, Qt, QUrl, Signal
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
    QMessageBox,
    QPlainTextEdit,
    QScrollArea,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..model import UID_KEY, Attachment, ColumnDef, ColumnType, ExpiryStatus, format_size
from . import theme
from .autocomplete import SuggestComboBox, SuggestLineEdit, suggestions_for
from .tree_model import AssetTreeModel

LARGE_ATTACHMENT = 10 * 1024 * 1024
_EMPTY_DATE = QDate(1900, 1, 1)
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


class _AttachmentList(QListWidget):
    """List that accepts files dragged in from Finder / Explorer."""

    filesDropped = Signal(list)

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
            self.filesDropped.emit(files)


class DetailPanel(QWidget):
    def __init__(self, model: AssetTreeModel, do: Callable[[str, Callable[[], Any]], Any],
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.model = model
        self._do = do
        self.uid: str | None = None
        self._fields: dict[str, QWidget] = {}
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
        self.att_hint = QLabel("Drop files here or use Add.")
        self.att_hint.setEnabled(False)
        self.btn_add = self._tool("paperclip", "Add files…", self.add_attachments)
        self.btn_open = self._tool("external-link", "Open a copy in its default app",
                                   self.open_attachment)
        self.btn_save = self._tool("download", "Save as…", self.save_attachment)
        self.btn_rename = self._tool("pencil", "Rename…", self.rename_attachment)
        self.btn_remove = self._tool("x", "Remove", self.remove_attachment)
        row = QHBoxLayout()
        for b in (self.btn_add, self.btn_open, self.btn_save, self.btn_rename, self.btn_remove):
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

        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.addWidget(self.title)
        lay.addWidget(self.subtitle)
        lay.addWidget(self.badges)
        lay.addWidget(self.form_box)
        lay.addWidget(self.notes_box)
        lay.addWidget(self.att_box)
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
    def show_items(self, uids: list[str]) -> None:
        if len(uids) == 1 and uids[0] in self.model.db.items:
            self.uid = uids[0]
            self.stack.setCurrentIndex(1)
            self._load()
        else:
            self.uid = None
            self.placeholder.setText(
                f"{len(uids)} items selected." if uids else "Select an item to see its details.")
            self.stack.setCurrentIndex(0)

    def _check_exists(self) -> None:
        if self.uid is not None and self.uid not in self.model.db.items:
            self.show_items([])

    def _model_changed(self, top_left, bottom_right, roles=()) -> None:
        if self.uid is None:
            return
        u = self.model.uid_for(top_left)
        if u == self.uid or (u and self.model.db.is_ancestor(u, self.uid)):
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
        if self.uid is not None:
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
            w.committed.connect(lambda k=key, e=w: self._commit(k, e.toPlainText()))
            return w
        if col.type is ColumnType.DATE:
            w = QDateEdit()
            w.setCalendarPopup(True)
            w.setDisplayFormat("yyyy-MM-dd")
            w.setMinimumDate(_EMPTY_DATE)
            w.setSpecialValueText(" ")
            w.editingFinished.connect(lambda k=key, e=w: self._commit_date(k, e))
            w.calendarWidget().clicked.connect(lambda _d, k=key, e=w: self._commit_date(k, e))
            return w
        if col.type is ColumnType.CHOICE:
            w = SuggestComboBox(lambda k=key: self._suggestions(k))
            w.refresh_suggestions()
            w.activated.connect(lambda _i, k=key, e=w: self._commit(k, e.currentText()))
            w.lineEdit().editingFinished.connect(lambda k=key, e=w: self._commit(k, e.currentText()))
            return w
        if col.type is ColumnType.BOOL:
            w = QCheckBox()
            w.clicked.connect(lambda checked, k=key: self._commit(k, checked))
            return w
        if col.type is ColumnType.NUMBER:
            w = QLineEdit()
            w.setValidator(QDoubleValidator(w))
        else:
            w = SuggestLineEdit(lambda k=key: self._suggestions(k))
        w.editingFinished.connect(lambda k=key, e=w: self._commit(k, e.text()))
        return w

    def _suggestions(self, key: str) -> list[str]:
        return suggestions_for(self.model.db, self.model.db.column(key))

    def _commit_date(self, key: str, editor: QDateEdit) -> None:
        d = editor.date()
        self._commit(key, None if d == _EMPTY_DATE else d.toString("yyyy-MM-dd"))

    def _commit(self, key: str, raw: Any) -> None:
        if self._loading or self.uid is None or self.uid not in self.model.db.items:
            return
        col = self.model.db.column(key)
        if col is None:
            return
        try:
            value = col.coerce(raw)
        except (ValueError, TypeError):
            QMessageBox.warning(self, "Invalid value",
                                f"“{raw}” is not a valid {col.type.value} for {col.label}.")
            self._load()
            return
        uid = self.uid
        if self.model.db.items[uid].values.get(key) == value:
            return
        self._do(f"Edit {col.label}", lambda: self.model.set_value(uid, key, value))

    def _load(self, keep_focus: bool = False) -> None:
        db = self.model.db
        item = db.items.get(self.uid) if self.uid else None
        if item is None:
            return
        self._loading = True
        try:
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

            focus = self.focusWidget() if keep_focus else None
            for key, w in self._fields.items():
                if focus is not None and (w is focus or w.isAncestorOf(focus)):
                    continue  # do not overwrite what the user is typing
                col = db.column(key)
                value = db.get_value(item, key)
                if isinstance(w, QLabel):
                    w.setText(str(value))
                elif isinstance(w, QPlainTextEdit):
                    if w.toPlainText() != (value or ""):
                        w.setPlainText("" if value is None else str(value))
                elif isinstance(w, QDateEdit):
                    d = QDate.fromString(value, "yyyy-MM-dd") if value else QDate()
                    w.setDate(d if d.isValid() else _EMPTY_DATE)
                elif isinstance(w, QComboBox):
                    w.setCurrentText("" if value is None else str(value))
                elif isinstance(w, QCheckBox):
                    w.setChecked(bool(value))
                elif isinstance(w, QLineEdit):
                    w.setText(col.format(value) if col else "")
        finally:
            self._loading = False
        self._load_attachments()

    # ----------------------------------------------------------- attachments
    def _attachments(self) -> list[Attachment]:
        if self.uid is None or self.uid not in self.model.db.items:
            return []
        return self.model.db.items[self.uid].attachments

    def _load_attachments(self) -> None:
        row = self.att_list.currentRow()
        self.att_list.clear()
        for a in self._attachments():
            it = QListWidgetItem(theme.icon("paperclip"), f"{a.name}    {format_size(a.size)}")
            it.setToolTip(f"{a.name}\n{format_size(a.size)}, added {a.added or 'unknown'}\n"
                          f"SHA-256 {a.sha256[:16]}…")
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
        if sel is None:
            self.preview.clear()
            return
        text = sel[1].text(limit=1_000_000)
        if text is None:
            self.preview.setPlainText(
                f"({format_size(sel[1].size)}; not shown here: binary or too large to preview."
                " Use Open or Save As.)")
        else:
            self.preview.setPlainText(text)

    def add_attachments(self) -> None:
        if self.uid is None:
            return
        files, _ = QFileDialog.getOpenFileNames(self, "Attach Files")
        if files:
            self.attach_files(files)

    def attach_files(self, files: list[str]) -> None:
        if self.uid is None:
            return
        big = [f for f in files if Path(f).stat().st_size > LARGE_ATTACHMENT]
        if big and QMessageBox.question(
                self, "Large Files",
                f"{len(big)} file(s) are over {format_size(LARGE_ATTACHMENT)}. Attachments are "
                "stored inside the database file, which will grow by that much. Attach anyway?"
        ) != QMessageBox.StandardButton.Yes:
            return
        try:
            atts = [Attachment.from_file(f) for f in files]
        except OSError as e:
            QMessageBox.critical(self, "Attach", f"Could not read file:\n{e}")
            return
        uid = self.uid
        n = len(atts)
        self._do(f"Attach {n} File{'s' if n != 1 else ''}",
                 lambda: [self.model.add_attachment(uid, a) for a in atts])
        self.att_list.setCurrentRow(self.att_list.count() - 1)

    def open_attachment(self) -> None:
        sel = self._selected_attachment()
        if sel is None:
            return
        folder = _open_dir() / sel[1].sha256[:12]
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / Path(sel[1].name).name
        target.write_bytes(sel[1].data)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))

    def save_attachment(self) -> None:
        sel = self._selected_attachment()
        if sel is None:
            return
        fn, _ = QFileDialog.getSaveFileName(self, "Save Attachment As",
                                            str(Path.home() / sel[1].name))
        if fn:
            try:
                Path(fn).write_bytes(sel[1].data)
            except OSError as e:
                QMessageBox.critical(self, "Save Attachment", str(e))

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
        if QMessageBox.question(self, "Remove Attachment",
                                f"Remove “{sel[1].name}” from this item?") \
                != QMessageBox.StandardButton.Yes:
            return
        uid, i = self.uid, sel[0]
        self._do("Remove Attachment", lambda: self.model.remove_attachment(uid, i))
