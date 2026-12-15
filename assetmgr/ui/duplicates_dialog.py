"""Find items that share values (e.g. the same serial number) and remove extras."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSplitter,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..model import UID_KEY, find_duplicates
from .tree_model import AssetTreeModel

UID_ROLE = Qt.ItemDataRole.UserRole


class DuplicatesDialog(QDialog):
    """Modeless: it stays open while you work in the main window.

    ``select(uid)`` shows an item in the main window. ``remove(uids)`` removes
    items (after asking) and returns True if it did. ``merge(plan)`` merges each
    ``(keep, [others])`` of ``plan`` (after asking) and returns True if it did.
    """

    def __init__(self, model: AssetTreeModel, select: Callable[[str], None],
                 remove: Callable[[list[str]], bool],
                 merge: Callable[[list[tuple[str, list[str]]]], bool] | None = None,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Find Duplicates")
        self.model = model
        self._select = select
        self._remove = remove
        self._merge = merge
        self._checked: set[str] = set()

        self.columns = QListWidget()
        self.columns.itemChanged.connect(lambda _i: self._schedule())
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        hint = QLabel("Items are duplicates when they have the same value in all the "
                      "columns you select. Case and extra spaces do not count. Empty "
                      "values never match.")
        hint.setWordWrap(True)
        ll.addWidget(QLabel("<b>Compare these columns</b>"))
        ll.addWidget(self.columns)
        ll.addWidget(hint)

        self.results = QTreeWidget()
        self.results.setHeaderLabels(["Item", "UID", "Where", "Sub-items"])
        self.results.setAlternatingRowColors(True)
        self.results.itemChanged.connect(self._item_checked)
        self.results.itemDoubleClicked.connect(self._show_item)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.btn_all_but_first = QPushButton("Check All but the First")
        self.btn_all_but_first.setToolTip("In each group, keep the first item and check the others")
        self.btn_all_but_first.clicked.connect(self.check_all_but_first)
        self.btn_none = QPushButton("Uncheck All")
        self.btn_none.clicked.connect(self.uncheck_all)
        self.btn_remove = QPushButton("Remove Checked…")
        self.btn_remove.clicked.connect(self.remove_checked)
        self.btn_merge = QPushButton("Merge Checked…")
        self.btn_merge.setToolTip(
            "In each group, merge the checked items into the first item that is not "
            "checked: its empty fields get their values, and their attachments and "
            "sub-items move to it. Then remove the checked items.")
        self.btn_merge.clicked.connect(self.merge_checked)
        row = QHBoxLayout()
        for b in (self.btn_all_but_first, self.btn_none):
            row.addWidget(b)
        row.addStretch(1)
        row.addWidget(self.btn_merge)
        row.addWidget(self.btn_remove)
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.addWidget(self.summary)
        rl.addWidget(self.results)
        rl.addLayout(row)

        split = QSplitter()
        split.addWidget(left)
        split.addWidget(right)
        split.setStretchFactor(1, 3)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.close)
        lay = QVBoxLayout(self)
        lay.addWidget(split)
        lay.addWidget(buttons)
        self.resize(900, 520)

        # Refresh when the data changes; a timer joins many changes into one refresh.
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(150)
        self._timer.timeout.connect(self.refresh)
        for sig in (model.dataChanged, model.rowsInserted, model.rowsRemoved,
                    model.rowsMoved, model.modelReset):
            sig.connect(self._schedule)
        self._fill_columns()
        self.refresh()

    # ---------------------------------------------------------------- columns
    def _fill_columns(self) -> None:
        keep = set(self.keys()) or {"serial_number"}
        self.columns.blockSignals(True)
        self.columns.clear()
        for col in self.model.db.columns:
            if col.key == UID_KEY or col.multiline:
                continue
            it = QListWidgetItem(col.label)
            it.setData(UID_ROLE, col.key)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked if col.key in keep else Qt.CheckState.Unchecked)
            self.columns.addItem(it)
        self.columns.blockSignals(False)

    def keys(self) -> list[str]:
        return [self.columns.item(i).data(UID_ROLE) for i in range(self.columns.count())
                if self.columns.item(i).checkState() == Qt.CheckState.Checked]

    def set_keys(self, keys: list[str]) -> None:
        for i in range(self.columns.count()):
            it = self.columns.item(i)
            it.setCheckState(Qt.CheckState.Checked if it.data(UID_ROLE) in keys
                             else Qt.CheckState.Unchecked)
        self.refresh()

    # ---------------------------------------------------------------- results
    def _schedule(self, *_args) -> None:
        self._timer.start()

    def refresh(self) -> None:
        self._timer.stop()
        db = self.model.db
        if {self.columns.item(i).data(UID_ROLE) for i in range(self.columns.count())} != \
                {c.key for c in db.columns if c.key != UID_KEY and not c.multiline}:
            self._fill_columns()  # the columns changed
        keys = self.keys()
        self.groups = find_duplicates(db, keys)
        self._checked &= {u for g in self.groups for u in g}
        self.results.blockSignals(True)
        self.results.clear()
        labels = [db.column(k).label for k in keys]
        for group in self.groups:
            first = db.items[group[0]]
            shown = ", ".join(f"{label}: {db.column(k).format(db.get_value(first, k))}"
                              for label, k in zip(labels, keys))
            head = QTreeWidgetItem([f"{shown}  ({len(group)} items)"])
            f = head.font(0)
            f.setBold(True)
            head.setFont(0, f)
            head.setFirstColumnSpanned(True)
            head.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self.results.addTopLevelItem(head)
            for uid in group:
                item = db.items[uid]
                n = db.descendant_count(uid)
                row = QTreeWidgetItem([item.values.get("description") or "(no description)",
                                       uid, self._where(uid), str(n) if n else ""])
                row.setData(0, UID_ROLE, uid)
                row.setFlags(row.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                row.setCheckState(0, Qt.CheckState.Checked if uid in self._checked
                                  else Qt.CheckState.Unchecked)
                row.setToolTip(0, "Double-click to show this item in the main window")
                head.addChild(row)
            head.setExpanded(True)
            head.setFirstColumnSpanned(True)
        self.results.blockSignals(False)
        for c in range(4):
            self.results.resizeColumnToContents(c)
        if not keys:
            self.summary.setText("Select one or more columns to compare.")
        elif not self.groups:
            self.summary.setText("No duplicates found.")
        else:
            n = sum(len(g) for g in self.groups)
            self.summary.setText(f"{len(self.groups)} group{'s' if len(self.groups) != 1 else ''} "
                                 f"of duplicates, {n} items. Check the items to remove.")
        self._update_buttons()

    def _where(self, uid: str) -> str:
        db = self.model.db
        path, p = [], db.items[uid].parent
        while p is not None:
            path.append(db.items[p].values.get("description") or p)
            p = db.items[p].parent
        return " › ".join(reversed(path)) if path else "top level"

    def _rows(self):
        for i in range(self.results.topLevelItemCount()):
            head = self.results.topLevelItem(i)
            for j in range(head.childCount()):
                yield i, j, head.child(j)

    def _item_checked(self, row: QTreeWidgetItem, _col: int) -> None:
        uid = row.data(0, UID_ROLE)
        if not uid:
            return
        if row.checkState(0) == Qt.CheckState.Checked:
            self._checked.add(uid)
        else:
            self._checked.discard(uid)
        self._update_buttons()

    def _update_buttons(self) -> None:
        n = len(self._checked)
        self.btn_remove.setEnabled(n > 0)
        self.btn_remove.setText(f"Remove {n} Checked…" if n else "Remove Checked…")
        self.btn_merge.setText(f"Merge {n} Checked…" if n else "Merge Checked…")
        self.btn_merge.setEnabled(bool(self.merge_plan()) and self._merge is not None)
        self.btn_all_but_first.setEnabled(bool(self.groups))
        self.btn_none.setEnabled(n > 0)

    def _set_checks(self, want: Callable[[int], bool]) -> None:
        self.results.blockSignals(True)
        for _i, j, row in self._rows():
            on = want(j)
            row.setCheckState(0, Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
            uid = row.data(0, UID_ROLE)
            (self._checked.add if on else self._checked.discard)(uid)
        self.results.blockSignals(False)
        self._update_buttons()

    def check_all_but_first(self) -> None:
        self._set_checks(lambda j: j > 0)

    def uncheck_all(self) -> None:
        self._set_checks(lambda j: False)

    def _show_item(self, row: QTreeWidgetItem, _col: int) -> None:
        uid = row.data(0, UID_ROLE)
        if uid and uid in self.model.db.items:
            self._select(uid)

    def merge_plan(self) -> list[tuple[str, list[str]]]:
        """For each group with checked items: (first unchecked item, checked items).

        A group where every item is checked has nothing to merge into; it is left out.
        """
        plan = []
        for group in getattr(self, "groups", []):
            others = [u for u in group if u in self._checked]
            keep = next((u for u in group if u not in self._checked), None)
            if others and keep:
                plan.append((keep, others))
        return plan

    def merge_checked(self) -> None:
        plan = self.merge_plan()
        if plan and self._merge and self._merge(plan):
            self._checked.clear()
            self.refresh()

    def remove_checked(self) -> None:
        uids = [u for u in self._checked if u in self.model.db.items]
        if uids and self._remove(uids):
            self._checked.clear()
            self.refresh()
