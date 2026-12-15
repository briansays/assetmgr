"""Qt item model exposing a :class:`Database` as a tree with columns."""

from __future__ import annotations

import copy
import getpass
import datetime as dt
from typing import Any, Callable

from PySide6.QtCore import (
    QAbstractItemModel,
    QModelIndex,
    QPersistentModelIndex,
    QSortFilterProxyModel,
    Qt,
    Signal,
)
from PySide6.QtGui import QBrush, QFont, QPalette
from PySide6.QtWidgets import QApplication

from ..model import (
    UID_KEY,
    Attachment,
    ColumnDef,
    ColumnType,
    Database,
    ExpiryStatus,
    sort_key,
)
from . import theme
from .tree_view import MIME_TYPE
from .undo import run_undoable

ColumnRole = Qt.ItemDataRole.UserRole + 1     # -> ColumnDef
UidRole = Qt.ItemDataRole.UserRole + 2        # -> str
ChildCountRole = Qt.ItemDataRole.UserRole + 3  # -> int (direct sub-items)
ExpiryRole = Qt.ItemDataRole.UserRole + 4     # -> ExpiryStatus | None
HiddenRole = Qt.ItemDataRole.UserRole + 5     # -> bool (item or an ancestor is hidden)
AttachmentCountRole = Qt.ItemDataRole.UserRole + 6  # -> int (column 0 only)

# Item type -> (Lucide icon, tint).  Mid-tone tints read on light and dark.
_TYPE_ICONS = {
    "Hardware": ("cpu", "#3b82f6"),
    "Software": ("app-window", "#8b5cf6"),
    "License": ("key-round", "#d97706"),
    "Network": ("network", "#10b981"),
    "Configuration": ("file-cog", "#64748b"),
    "Other": ("package", "#64748b"),
}

_Index = QModelIndex | QPersistentModelIndex


def _login_name() -> str:
    try:
        return getpass.getuser()
    except Exception:  # noqa: BLE001 - no login name in some environments
        return ""


class AssetTreeModel(QAbstractItemModel):
    """Tree model over a Database.  Only visible columns are exposed."""

    modified = Signal()          # a change made outside undo/redo
    historyApplied = Signal(list)  # after undo/redo: UIDs of the affected items
    databaseReplaced = Signal()
    attachmentsChanged = Signal(str)  # uid
    historyChanged = Signal(str)  # uid

    def __init__(self, db: Database, parent=None) -> None:
        super().__init__(parent)
        self._db = db
        self._cols: list[ColumnDef] = db.visible_columns()
        # QModelIndex internal ids must be ints; map them to UIDs.
        self._uid_to_id: dict[str, int] = {}
        self._id_to_uid: dict[int, str] = {}
        self._next_id = 0
        self.undo_stack = None  # set by the owner; cell edits are pushed onto it
        self.author = ""  # name in the change history; "" = the login name
        self._log: list | None = None
        self._replaying = False

    # --------------------------------------------------------------- helpers
    @property
    def db(self) -> Database:
        return self._db

    def set_database(self, db: Database) -> None:
        self.beginResetModel()
        self._db = db
        self._cols = db.visible_columns()
        self._uid_to_id.clear()
        self._id_to_uid.clear()
        self.endResetModel()
        self.databaseReplaced.emit()

    def columns_changed(self) -> None:
        """Call after editing ``db.columns``."""
        self.beginResetModel()
        self._cols = self._db.visible_columns()
        self.endResetModel()

    def column_def(self, column: int) -> ColumnDef:
        return self._cols[column]

    def _id(self, uid: str) -> int:
        i = self._uid_to_id.get(uid)
        if i is None:
            # Never reuse an id: after removals the map shrinks, and a size-based
            # id would collide with a live row and corrupt the tree.
            self._next_id += 1
            i = self._next_id
            self._uid_to_id[uid] = i
            self._id_to_uid[i] = uid
        return i

    def uid_for(self, index: _Index) -> str | None:
        if not index.isValid():
            return None
        return self._id_to_uid.get(index.internalId())

    def index_for(self, uid: str | None, column: int = 0) -> QModelIndex:
        if uid is None or uid not in self._db.items:
            return QModelIndex()
        return self.createIndex(self._db.row_of(uid), column, self._id(uid))

    # ------------------------------------------------------ model interface
    def index(self, row: int, column: int, parent: _Index = QModelIndex()) -> QModelIndex:
        if column < 0 or column >= len(self._cols):
            return QModelIndex()
        siblings = self._db.children(self.uid_for(parent))
        if row < 0 or row >= len(siblings):
            return QModelIndex()
        return self.createIndex(row, column, self._id(siblings[row]))

    def parent(self, index: _Index = QModelIndex()) -> QModelIndex:  # type: ignore[override]
        uid = self.uid_for(index)
        if uid is None or uid not in self._db.items:
            return QModelIndex()
        return self.index_for(self._db.items[uid].parent)

    def rowCount(self, parent: _Index = QModelIndex()) -> int:
        if parent.isValid() and parent.column() != 0:
            return 0
        return self._db.child_count(self.uid_for(parent))

    def columnCount(self, parent: _Index = QModelIndex()) -> int:
        return len(self._cols)

    # Drag and drop: the view handles the drop itself (see tree_view.py); the
    # model only advertises what it accepts so Qt draws the drop indicator.
    def mimeTypes(self) -> list[str]:
        return [MIME_TYPE]

    def supportedDropActions(self):
        return Qt.DropAction.MoveAction

    def supportedDragActions(self):
        return Qt.DropAction.MoveAction

    def dropMimeData(self, data, action, row, column, parent) -> bool:
        return False

    def headerData(self, section: int, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and 0 <= section < len(self._cols):
            if role == Qt.ItemDataRole.DisplayRole:
                return self._cols[section].label
            if role == ColumnRole:
                return self._cols[section]
        return None

    def flags(self, index: _Index):
        if not index.isValid():
            return Qt.ItemFlag.ItemIsDropEnabled  # drop on empty space = top level
        f = (Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
             | Qt.ItemFlag.ItemIsDragEnabled | Qt.ItemFlag.ItemIsDropEnabled)
        col = self._cols[index.column()]
        if col.key != UID_KEY:
            if col.type is ColumnType.BOOL:
                f |= Qt.ItemFlag.ItemIsUserCheckable
            else:
                f |= Qt.ItemFlag.ItemIsEditable
        return f

    def data(self, index: _Index, role: int = Qt.ItemDataRole.DisplayRole):
        uid = self.uid_for(index)
        if uid is None:
            return None
        item = self._db.items.get(uid)
        if item is None:
            return None
        col = self._cols[index.column()]
        value = self._db.get_value(item, col.key)

        if role == Qt.ItemDataRole.DisplayRole:
            if col.type is ColumnType.BOOL:
                return None
            text = col.format(value)
            if col.multiline and "\n" in text:  # one line in the table
                first = next((ln for ln in text.splitlines() if ln.strip()), "")
                return first + " …"
            return text
        if role == Qt.ItemDataRole.EditRole:
            return value
        if role == Qt.ItemDataRole.CheckStateRole and col.type is ColumnType.BOOL:
            return Qt.CheckState.Checked if value else Qt.CheckState.Unchecked
        if role == Qt.ItemDataRole.ToolTipRole:
            tips = []
            if item.hidden:
                tips.append("Hidden")
            elif self._db.is_effectively_hidden(uid):
                tips.append("Hidden (inside a hidden item)")
            if index.column() == 0:
                n = self._db.descendant_count(uid)
                if n:
                    tips.append(f"{uid}: {self._db.child_count(uid)} direct sub-items, {n} in total")
                if item.attachments:
                    tips.append("Attachments: " + ", ".join(a.name for a in item.attachments))
            elif col.multiline and value and "\n" in str(value):
                tips.append(str(value) if len(str(value)) < 2000 else str(value)[:2000] + " …")
            return "\n".join(tips) or None
        if role == Qt.ItemDataRole.FontRole:
            if self._db.is_effectively_hidden(uid):
                f = QFont(QApplication.font())
                f.setItalic(True)
                return f
            return None
        if role == AttachmentCountRole:
            return len(item.attachments) if index.column() == 0 else 0
        if role == HiddenRole:
            return self._db.is_effectively_hidden(uid)
        if role in (Qt.ItemDataRole.BackgroundRole, Qt.ItemDataRole.ForegroundRole):
            st = self._db.expiry_status(item) if col.track_expiry and value else None
            if st is not None:
                bg, fg = theme.expiry_colors(st is ExpiryStatus.EXPIRED)
                return QBrush(bg if role == Qt.ItemDataRole.BackgroundRole else fg)
            if role == Qt.ItemDataRole.ForegroundRole and self._db.is_effectively_hidden(uid):
                return QApplication.palette().brush(QPalette.ColorRole.PlaceholderText)
            return None
        if role == Qt.ItemDataRole.DecorationRole and index.column() == 0:
            return self._type_icon(item.values.get("item_type"))
        if role == Qt.ItemDataRole.TextAlignmentRole and col.type is ColumnType.NUMBER:
            return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if role == ColumnRole:
            return col
        if role == UidRole:
            return uid
        if role == ChildCountRole:
            return self._db.child_count(uid) if index.column() == 0 else 0
        if role == ExpiryRole:
            return self._db.expiry_status(item)
        return None

    def _type_icon(self, type_name: Any):
        spec = _TYPE_ICONS.get(type_name)
        return theme.icon(*spec) if spec else None

    # ================================================================ editing
    # Public edit methods below record what they do (see undo.py) when called
    # inside ``record()``.  The private primitives (_insert, _remove, _move,
    # _set_value, _set_hidden_flag, _set_columns_state) change the database and
    # notify views; ``replay()`` uses them to undo and redo.

    def setData(self, index: _Index, value: Any, role: int = Qt.ItemDataRole.EditRole) -> bool:
        uid = self.uid_for(index)
        if uid is None:
            return False
        col = self._cols[index.column()]
        if col.key == UID_KEY:
            return False
        if role == Qt.ItemDataRole.CheckStateRole and col.type is ColumnType.BOOL:
            value = Qt.CheckState(value) == Qt.CheckState.Checked
        elif role != Qt.ItemDataRole.EditRole:
            return False
        if isinstance(value, dt.date):
            value = value.isoformat()
        try:
            new = col.coerce(value)
        except (ValueError, TypeError):
            return False
        if self._db.items[uid].values.get(col.key) == new:
            return True
        if self.undo_stack is not None and not self._busy():
            run_undoable(self.undo_stack, self, f"Edit {col.label}",
                         lambda: self.set_value(uid, col.key, new))
        else:
            self.set_value(uid, col.key, new)
        return True

    def set_value(self, uid: str, key: str, value: Any, note: bool = True) -> None:
        """Set a field. ``note=False`` leaves out the history entry, for a
        caller that adds its own (for example a loan)."""
        old = self._db.items[uid].values.get(key)
        self._set_value(uid, key, value)
        new = self._db.items[uid].values.get(key)
        if new != old:
            self._record(("value", uid, key, old, new))
            if note:
                self._note(uid, "edit", field=key, old=old, new=new)

    def note(self, uid: str, what: str, **details: Any) -> None:
        """Add a change-history entry (part of the current undo step)."""
        self._note(uid, what, **details)

    def add_item(self, parent_uid: str | None, row: int | None = None,
                 values: dict[str, Any] | None = None, uid: str | None = None) -> QModelIndex:
        n = self._db.child_count(parent_uid)
        row = n if row is None else max(0, min(row, n))
        self.beginInsertRows(self.index_for(parent_uid), row, row)
        item = self._db.add_item(parent_uid, row, values, uid=uid)
        self.endInsertRows()
        self._refresh_parent(parent_uid)
        self._record(("insert", self._subtree_records(item.uid), parent_uid, row))
        self._note(item.uid, "create")
        return self.index_for(item.uid)

    def remove_item(self, uid: str) -> None:
        parent_uid = self._db.items[uid].parent
        row = self._db.row_of(uid)
        records = self._subtree_records(uid)
        self._remove(uid)
        self._record(("remove", records, parent_uid, row))

    def duplicate_item(self, uid: str) -> QModelIndex:
        parent_uid = self._db.items[uid].parent
        row = self._db.row_of(uid) + 1
        self.beginInsertRows(self.index_for(parent_uid), row, row)
        new = self._db.duplicate_item(uid)
        self.endInsertRows()
        self._refresh_parent(parent_uid)
        self._record(("insert", self._subtree_records(new.uid), parent_uid, row))
        self._note(new.uid, "create", source=uid)
        return self.index_for(new.uid)

    def move_item(self, uid: str, new_parent: str | None, new_row: int) -> bool:
        """Move so the item ends at ``new_row`` under ``new_parent``."""
        old_parent = self._db.items[uid].parent
        old_row = self._db.row_of(uid)
        if not self._move(uid, new_parent, new_row):
            return False
        self._record(("move", uid, old_parent, old_row, new_parent, self._db.row_of(uid)))
        self._note(uid, "move", from_parent=old_parent, to_parent=new_parent)
        return True

    def merge_item(self, keep: str, other: str) -> dict[str, Any]:
        """Merge ``other`` into ``keep``, then remove ``other``.

        Empty fields of ``keep`` get the values of ``other``; where both have a
        value, ``keep``'s value stays and the history entry records the other
        one. Attachments (except exact copies) and sub-items move to ``keep``.
        Run it inside one undo step. Returns counts for a status message.
        """
        db = self._db
        src = db.items[other]
        # If ``other`` contains ``keep``, move ``keep`` out first: removing
        # ``other`` would remove it too.
        if db.is_ancestor(other, keep):
            self.move_item(keep, src.parent, db.row_of(other))
        filled, kept = [], {}
        for col in db.columns:
            if col.key == UID_KEY:
                continue
            mine, theirs = db.items[keep].values.get(col.key), src.values.get(col.key)
            if theirs in (None, ""):
                continue
            if mine in (None, ""):
                self.set_value(keep, col.key, theirs)
                filled.append(col.key)
            elif mine != theirs and col.key != "description":  # source_name has it
                kept[col.key] = theirs
        have = {(a.name, a.sha256) for a in db.items[keep].attachments}
        moved_atts = 0
        for att in src.attachments:
            if (att.name, att.sha256) not in have:
                self.add_attachment(keep, copy.deepcopy(att))
                have.add((att.name, att.sha256))
                moved_atts += 1
        children = list(db.children(other))
        for c in children:
            self.move_item(c, keep, db.child_count(keep))
        self._note(keep, "merge", source=other,
                   source_name=src.values.get("description") or "",
                   filled=filled, kept=kept)
        self.remove_item(other)
        return {"filled": len(filled), "conflicts": len(kept),
                "attachments": moved_atts, "children": len(children)}

    def set_hidden(self, uids: list[str], hidden: bool) -> int:
        """Hide or unhide items; returns how many changed."""
        n = 0
        for uid in uids:
            if self._db.items[uid].hidden != hidden:
                self._set_hidden_flag(uid, hidden)
                self._record(("hidden", uid, not hidden, hidden))
                self._note(uid, "hide" if hidden else "unhide")
                n += 1
        return n

    def add_attachment(self, uid: str, att: Attachment) -> int:
        index = len(self._db.items[uid].attachments)
        self._attach(uid, index, att)
        self._record(("attach", uid, index, copy.deepcopy(att)))
        self._note(uid, "link" if att.is_link else "attach", name=att.name)
        return index

    def remove_attachment(self, uid: str, index: int) -> None:
        att = self._db.items[uid].attachments[index]
        self._detach(uid, index)
        self._record(("detach", uid, index, copy.deepcopy(att)))
        self._note(uid, "detach", name=att.name)

    def replace_attachment(self, uid: str, index: int, att: Attachment) -> None:
        """Swap attachment ``index`` for ``att`` (new content, or embed a linked file)."""
        old = self._db.items[uid].attachments[index]
        self._detach(uid, index)
        self._record(("detach", uid, index, copy.deepcopy(old)))
        self._attach(uid, index, att)
        self._record(("attach", uid, index, copy.deepcopy(att)))
        self._note(uid, "embed" if old.is_link and not att.is_link else "update", name=att.name)

    def rename_attachment(self, uid: str, index: int, name: str) -> None:
        old = self._db.items[uid].attachments[index].name
        if name and name != old:
            self._rename_attachment(uid, index, name)
            self._record(("rename_attachment", uid, index, old, name))
            self._note(uid, "rename", old=old, new=name)

    def change_columns(self, fn: Callable[[], Any]) -> Any:
        """Run ``fn`` (which edits ``db.columns``), then refresh; undoable."""
        before = self._columns_state()
        result = fn()
        after = self._columns_state()
        self.columns_changed()
        if before != after:
            self._record(("columns", before, after))
        return result

    # ------------------------------------------------------ record / replay
    def record(self, fn: Callable[[], Any]) -> tuple[list, Any, BaseException | None]:
        """Run ``fn`` and return ``(ops, result, error)`` for an undo command."""
        if self._log is not None:  # already recording: join the outer command
            return [], fn(), None
        self._log = []
        result = error = None
        try:
            result = fn()
        except Exception as e:  # noqa: BLE001 - handed back to the caller
            error = e
        finally:
            ops, self._log = self._log, None
        return ops, result, error

    def replay(self, ops: list, forward: bool) -> None:
        touched: list[str] = []
        self._replaying = True
        try:
            for op in (ops if forward else reversed(ops)):
                kind = op[0]
                if kind in ("insert", "remove"):
                    _, records, parent, row = op
                    if (kind == "insert") == forward:
                        self._insert(records, parent, row)
                        touched.append(records[0]["uid"])
                    else:
                        self._remove(records[0]["uid"])
                        if parent is not None:
                            touched.append(parent)
                elif kind == "move":
                    _, uid, old_parent, old_row, new_parent, new_row = op
                    if forward:
                        self._move(uid, new_parent, new_row)
                    else:
                        self._move(uid, old_parent, old_row)
                    touched.append(uid)
                elif kind == "value":
                    _, uid, key, old, new = op
                    self._set_value(uid, key, new if forward else old)
                    touched.append(uid)
                elif kind == "hidden":
                    _, uid, old, new = op
                    self._set_hidden_flag(uid, new if forward else old)
                    touched.append(uid)
                elif kind == "columns":
                    self._set_columns_state(op[2] if forward else op[1])
                elif kind in ("attach", "detach"):
                    _, uid, index, att = op
                    if (kind == "attach") == forward:
                        self._attach(uid, index, copy.deepcopy(att))
                    else:
                        self._detach(uid, index)
                    touched.append(uid)
                elif kind == "rename_attachment":
                    _, uid, index, old, new = op
                    self._rename_attachment(uid, index, new if forward else old)
                    touched.append(uid)
                elif kind == "note":
                    _, uid, entry = op
                    if forward:
                        self._append_history(uid, copy.deepcopy(entry))
                    else:
                        self._pop_history(uid, entry)
        finally:
            self._replaying = False
        self.historyApplied.emit([u for u in dict.fromkeys(touched) if u in self._db.items])

    def _busy(self) -> bool:
        return self._log is not None or self._replaying

    def _record(self, op: tuple) -> None:
        if self._log is not None:
            self._log.append(op)
        elif not self._replaying:
            self.modified.emit()  # a change outside undo/redo

    # ------------------------------------------------------- change history
    def _note(self, uid: str, what: str, **details: Any) -> None:
        """Add a change-history entry to ``uid``; it is part of the undo step.

        Kinds: edit (field, old, new), create (source: the original of a
        copy), move (from_parent, to_parent), hide, unhide, attach, link,
        detach, update, embed (name), rename (old, new).
        """
        entry = {"at": dt.datetime.now().replace(microsecond=0).isoformat(),
                 "by": self.author or _login_name(), "what": what, **details}
        self._append_history(uid, entry)
        self._record(("note", uid, copy.deepcopy(entry)))

    def _append_history(self, uid: str, entry: dict[str, Any]) -> None:
        self._db.items[uid].history.append(entry)
        self.historyChanged.emit(uid)

    def _pop_history(self, uid: str, entry: dict[str, Any]) -> None:
        history = self._db.items[uid].history
        if history and history[-1] == entry:
            history.pop()
            self.historyChanged.emit(uid)

    # ---------------------------------------------------------- primitives
    def _subtree_records(self, uid: str) -> list[dict[str, Any]]:
        items = [self._db.items[uid]] + [it for it, _ in self._db.walk(uid)]
        return [{"uid": it.uid, "parent": it.parent, "values": copy.deepcopy(it.values),
                 "hidden": it.hidden, "attachments": copy.deepcopy(it.attachments),
                 "history": copy.deepcopy(it.history)}
                for it in items]

    def _insert(self, records: list[dict[str, Any]], parent: str | None, row: int) -> None:
        self.beginInsertRows(self.index_for(parent), row, row)
        for i, r in enumerate(records):
            item = self._db.add_item(parent if i == 0 else r["parent"],
                                     row if i == 0 else None, uid=r["uid"])
            item.values = copy.deepcopy(r["values"])
            item.hidden = r["hidden"]
            item.attachments = copy.deepcopy(r.get("attachments", []))
            item.history = copy.deepcopy(r.get("history", []))
        self.endInsertRows()
        self._refresh_parent(parent)

    def _remove(self, uid: str) -> None:
        parent_uid = self._db.items[uid].parent
        row = self._db.row_of(uid)
        self.beginRemoveRows(self.index_for(parent_uid), row, row)
        removed = self._db.remove_item(uid)
        self.endRemoveRows()
        for u in removed:
            i = self._uid_to_id.pop(u, None)
            if i is not None:
                self._id_to_uid.pop(i, None)
        self._refresh_parent(parent_uid)

    def _move(self, uid: str, new_parent: str | None, new_row: int) -> bool:
        db = self._db
        if new_parent is not None and db.is_ancestor(uid, new_parent):
            return False
        old_parent = db.items[uid].parent
        old_row = db.row_of(uid)
        n_dest = db.child_count(new_parent) - (1 if new_parent == old_parent else 0)
        new_row = max(0, min(new_row, n_dest))
        if new_parent == old_parent and new_row == old_row:
            return False
        dest = new_row + 1 if (new_parent == old_parent and new_row > old_row) else new_row
        if not self.beginMoveRows(self.index_for(old_parent), old_row, old_row,
                                  self.index_for(new_parent), dest):
            return False
        db.move_item(uid, new_parent, new_row)
        self.endMoveRows()
        self._refresh_parent(old_parent)
        if new_parent != old_parent:
            self._refresh_parent(new_parent)
        return True

    def _set_value(self, uid: str, key: str, value: Any) -> None:
        self._db.set_value(self._db.items[uid], key, value)
        # Changing a tracked date or the type affects the whole row's look.
        self.dataChanged.emit(self.index_for(uid), self.index_for(uid, len(self._cols) - 1))

    def _attach(self, uid: str, index: int, att: Attachment) -> None:
        self._db.add_attachment(uid, att, index)
        self._row_changed(uid)
        self.attachmentsChanged.emit(uid)

    def _detach(self, uid: str, index: int) -> None:
        self._db.remove_attachment(uid, index)
        self._row_changed(uid)
        self.attachmentsChanged.emit(uid)

    def _rename_attachment(self, uid: str, index: int, name: str) -> None:
        self._db.items[uid].attachments[index].name = name
        self._row_changed(uid)
        self.attachmentsChanged.emit(uid)

    def _row_changed(self, uid: str) -> None:
        self.dataChanged.emit(self.index_for(uid), self.index_for(uid, len(self._cols) - 1))

    def _set_hidden_flag(self, uid: str, hidden: bool) -> None:
        self._db.items[uid].hidden = hidden
        last = len(self._cols) - 1
        stack = [uid]  # the item and all its sub-items change look/visibility
        while stack:
            u = stack.pop()
            self.dataChanged.emit(self.index_for(u), self.index_for(u, last))
            stack.extend(self._db.children(u))

    def _columns_state(self) -> tuple[list[ColumnDef], dict[str, dict[str, Any]]]:
        return (copy.deepcopy(self._db.columns),
                {uid: copy.deepcopy(it.values) for uid, it in self._db.items.items()})

    def _set_columns_state(self, state) -> None:
        columns, values = state
        self._db.columns = copy.deepcopy(columns)
        for uid, v in values.items():
            if uid in self._db.items:
                self._db.items[uid].values = copy.deepcopy(v)
        self.columns_changed()

    def _refresh_parent(self, parent_uid: str | None) -> None:
        """Repaint a parent row so its sub-item annotation stays current."""
        if parent_uid is not None:
            ix = self.index_for(parent_uid)
            self.dataChanged.emit(ix, ix, [Qt.ItemDataRole.DisplayRole, ChildCountRole])


class AssetFilterProxy(QSortFilterProxyModel):
    """Text search across all columns, plus an "expiring only" switch.

    Recursive filtering keeps the ancestors of matching items visible.
    """

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setRecursiveFilteringEnabled(True)
        self.setFilterCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self._text = ""
        self._expiring_only = False
        self._show_hidden = False

    def set_text(self, text: str) -> None:
        self._text = text.strip().lower()
        self.invalidate()

    def set_show_hidden(self, on: bool) -> None:
        self._show_hidden = on
        self.invalidate()

    def show_hidden(self) -> bool:
        return self._show_hidden

    def set_expiring_only(self, on: bool) -> None:
        self._expiring_only = on
        self.invalidate()

    def is_filtering(self) -> bool:
        return bool(self._text) or self._expiring_only

    def lessThan(self, left: _Index, right: _Index) -> bool:
        """Type-aware comparison; empty cells sort last in either direction."""
        src = self.sourceModel()
        if not isinstance(src, AssetTreeModel):
            return super().lessThan(left, right)
        col = src.column_def(left.column())
        lu, ru = src.uid_for(left), src.uid_for(right)
        a = src.db.get_value(src.db.items[lu], col.key)
        b = src.db.get_value(src.db.items[ru], col.key)
        if a is None or b is None:
            if a is None and b is None:
                return left.row() < right.row()
            # Qt flips the comparison for descending order; flip back for empties.
            if self.sortOrder() == Qt.SortOrder.DescendingOrder:
                return a is None
            return b is None
        ka, kb = sort_key(col, a), sort_key(col, b)
        if ka == kb:
            # Keep the saved order for ties in both directions.
            before = left.row() < right.row()
            return before if self.sortOrder() == Qt.SortOrder.AscendingOrder else not before
        return ka < kb

    def filterAcceptsRow(self, source_row: int, source_parent: _Index) -> bool:
        src = self.sourceModel()
        if not isinstance(src, AssetTreeModel):
            return True
        ix = src.index(source_row, 0, source_parent)
        uid = src.uid_for(ix)
        if uid is None:
            return False
        item = src.db.items[uid]
        # Check ancestors too: with recursive filtering a visible child would
        # otherwise pull its hidden parent back into view.
        if not self._show_hidden and src.db.is_effectively_hidden(uid):
            return False
        if self._expiring_only and src.db.expiry_status(item) is None:
            return False
        if not self._text:
            return True
        haystack = [uid.lower()]
        for col in src.db.columns:
            v = item.values.get(col.key)
            if v is not None:
                haystack.append(col.format(v).lower())
        return any(self._text in h for h in haystack)
