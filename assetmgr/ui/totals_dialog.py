"""Totals: counts and sums of items, grouped by a column."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..clipboard import to_tsv
from ..model import UID_KEY, ColumnType
from ..totals import ALL, NO_SUB_ITEMS, TOP_LEVEL, compute_totals, items_in_scope
from .tree_model import AssetTreeModel

KEY_ROLE = Qt.ItemDataRole.UserRole
SORT_ROLE = Qt.ItemDataRole.UserRole + 1


class _Row(QTreeWidgetItem):
    """Sorts numbers as numbers, and keeps the empty group last."""

    def __lt__(self, other: QTreeWidgetItem) -> bool:
        col = self.treeWidget().sortColumn() if self.treeWidget() else 0
        a, b = self.data(col, SORT_ROLE), other.data(col, SORT_ROLE)
        if a is None or b is None:
            return super().__lt__(other)
        return a < b


class TotalsDialog(QDialog):
    """``shown()`` returns the UIDs that the main table shows now."""

    def __init__(self, model: AssetTreeModel, shown: Callable[[], list[str]],
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Totals")
        self.model = model
        self._shown = shown
        db = model.db

        self.group = QComboBox()
        self.group.addItem("(no groups)", None)
        for c in db.columns:
            if c.key != UID_KEY and not c.multiline:
                self.group.addItem(c.label, c.key)
        default = next((k for k in ("location", "status", "item_type") if db.column(k)), None)
        if default:
            self.group.setCurrentIndex(self.group.findData(default))
        self.scope = QComboBox()
        self.scope.addItem("All items", ALL)
        self.scope.addItem("Top-level items only", TOP_LEVEL)
        self.scope.addItem("Items with no sub-items", NO_SUB_ITEMS)
        self.scope.setToolTip("A parent's cost and its parts' costs can both be in the "
                              "table. Pick one level to count each thing only once.")
        self.shown_only = QCheckBox("Only the items that the table shows")
        self.shown_only.setToolTip("Use the search box, the Expiring filter and the "
                                   "hidden items setting of the main window")
        self.sums = QListWidget()
        self.sums.setMaximumHeight(110)
        for c in db.columns:
            if c.type is ColumnType.NUMBER:
                it = QListWidgetItem(c.label)
                it.setData(KEY_ROLE, c.key)
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(Qt.CheckState.Checked)
                self.sums.addItem(it)
        for w in (self.group, self.scope):
            w.currentIndexChanged.connect(self.refresh)
        self.shown_only.toggled.connect(self.refresh)
        self.sums.itemChanged.connect(self.refresh)

        form = QFormLayout()
        form.addRow("Group by:", self.group)
        form.addRow("Count:", self.scope)
        form.addRow("", self.shown_only)
        if self.sums.count():
            form.addRow("Add up:", self.sums)
        else:
            form.addRow("Add up:", QLabel("There are no number columns."))

        self.table = QTreeWidget()
        self.table.setRootIsDecorated(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSortingEnabled(True)
        self.total = QLabel()
        btn_copy = QPushButton("Copy")
        btn_copy.setToolTip("Copy the table, to paste into a spreadsheet")
        btn_copy.clicked.connect(self.copy)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.addButton(btn_copy, QDialogButtonBox.ButtonRole.ActionRole)
        buttons.rejected.connect(self.close)
        bottom = QHBoxLayout()
        bottom.addWidget(self.total, 1)
        bottom.addWidget(buttons)

        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(self.table, 1)
        lay.addLayout(bottom)
        self.resize(640, 520)
        self.refresh()

    def sum_keys(self) -> list[str]:
        return [self.sums.item(i).data(KEY_ROLE) for i in range(self.sums.count())
                if self.sums.item(i).checkState() == Qt.CheckState.Checked]

    def refresh(self, *_args) -> None:
        db = self.model.db
        keys = self.sum_keys()
        only = self._shown() if self.shown_only.isChecked() else None
        uids = items_in_scope(db, self.scope.currentData(), only)
        group_key = self.group.currentData()
        self.rows, self.grand = compute_totals(db, uids, group_key, keys)
        group_label = self.group.currentText() if group_key else "Group"
        self.headers = [group_label, "Items"] + [db.column(k).label for k in keys]
        self.table.setSortingEnabled(False)
        self.table.clear()
        self.table.setHeaderLabels(self.headers)
        right = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        for n, r in enumerate(self.rows):
            it = _Row([r.group, str(r.count)] + [self._fmt(k, r.sums[k]) for k in keys])
            it.setData(0, SORT_ROLE, n)              # the computed order: empty last
            it.setData(1, SORT_ROLE, r.count)
            for i, k in enumerate(keys, 2):
                it.setData(i, SORT_ROLE, r.sums[k])
                it.setTextAlignment(i, right)
            it.setTextAlignment(1, right)
            self.table.addTopLevelItem(it)
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        for c in range(len(self.headers)):
            self.table.resizeColumnToContents(c)
        parts = [f"{self.grand.count} item{'s' if self.grand.count != 1 else ''}"]
        parts += [f"{db.column(k).label} {self._fmt(k, self.grand.sums[k])}" for k in keys]
        self.total.setText("Total: " + ", ".join(parts))

    def _fmt(self, key: str, value: float) -> str:
        value = round(value, 6)
        if value == int(value):
            value = int(value)
        return f"{value:,}"

    def table_rows(self) -> list[list[str]]:
        rows = [self.headers]
        for i in range(self.table.topLevelItemCount()):
            it = self.table.topLevelItem(i)
            rows.append([it.text(c).replace(",", "") if c else it.text(c)
                         for c in range(len(self.headers))])
        rows.append(["Total", str(self.grand.count)]
                    + [str(round(self.grand.sums[k], 6)) for k in self.sum_keys()])
        return rows

    def copy(self) -> None:
        QGuiApplication.clipboard().setText(to_tsv(self.table_rows()))
