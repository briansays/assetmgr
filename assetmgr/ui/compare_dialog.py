"""Compare the open database with another database file, such as a backup."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont, QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..clipboard import to_tsv
from ..compare import ADDED, CHANGED, REMOVED, Comparison, compare, comparison_rows
from ..model import Database
from .tree_model import AssetTreeModel

UID_ROLE = Qt.ItemDataRole.UserRole
THIS = "this window"

_GROUPS = [(ADDED, "Added"), (REMOVED, "Removed"), (CHANGED, "Changed")]


def _one_line(text: str, limit: int = 120) -> str:
    first = text.split("\n", 1)[0]
    if len(first) > limit:
        return first[:limit - 1] + "…"
    return first + (" …" if first != text else "")


class CompareDialog(QDialog):
    """Modeless. Compares ``other`` (a database loaded from a file) with the
    database of the main window, which can change while the dialog is open.
    At the start ``other`` is the old side; Swap exchanges the sides.

    ``select(uid)`` shows an item in the main window.
    """

    def __init__(self, model: AssetTreeModel, other: Database, other_label: str,
                 select: Callable[[str], None], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Compare Databases")
        self.model = model
        self.other = other
        self.other_label = other_label
        self.other_is_old = True
        self._select = select
        self.result: Comparison | None = None

        self.sides = QLabel()
        self.sides.setWordWrap(True)
        self.sides.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        btn_swap = QPushButton("Swap")
        btn_swap.setToolTip("Exchange the old and the new database")
        btn_swap.clicked.connect(self.swap)
        top = QHBoxLayout()
        top.addWidget(self.sides, 1)
        top.addWidget(btn_swap, 0, Qt.AlignmentFlag.AlignTop)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Item", "UID", "Field", "Old Value", "New Value"])
        self.tree.setAlternatingRowColors(True)
        self.tree.setUniformRowHeights(True)
        self.tree.itemDoubleClicked.connect(self._show_item)
        self.summary = QLabel()
        self.expand_changes = QCheckBox("Show the changed fields")
        self.expand_changes.setChecked(True)
        self.expand_changes.toggled.connect(self._expand)

        btn_copy = QPushButton("Copy")
        btn_copy.setToolTip("Copy the differences, to paste into a spreadsheet")
        btn_copy.clicked.connect(self.copy)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.addButton(btn_copy, QDialogButtonBox.ButtonRole.ActionRole)
        buttons.rejected.connect(self.close)
        bottom = QHBoxLayout()
        bottom.addWidget(self.summary, 1)
        bottom.addWidget(self.expand_changes)
        bottom.addWidget(buttons)

        hint = QLabel("Items match by UID. Double-click an item to show it in the main "
                      "window. The change history of an item is not compared.")
        hint.setWordWrap(True)
        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addWidget(self.tree, 1)
        lay.addWidget(hint)
        lay.addLayout(bottom)
        self.resize(980, 600)

        # The main window's database can change: refresh, joining many changes.
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(200)
        self._timer.timeout.connect(self.refresh)
        for sig in (model.dataChanged, model.rowsInserted, model.rowsRemoved,
                    model.rowsMoved, model.modelReset):
            sig.connect(lambda *_: self._timer.start())
        self.refresh()

    # ----------------------------------------------------------------- sides
    def old_new(self) -> tuple[Database, Database]:
        if self.other_is_old:
            return self.other, self.model.db
        return self.model.db, self.other

    def set_other(self, other: Database, label: str) -> None:
        self.other, self.other_label = other, label
        self.other_is_old = True
        self.refresh()

    def swap(self) -> None:
        self.other_is_old = not self.other_is_old
        self.refresh()

    # --------------------------------------------------------------- results
    def refresh(self) -> None:
        old, new = self.old_new()
        old_label, new_label = ((self.other_label, THIS) if self.other_is_old
                                else (THIS, self.other_label))
        self.sides.setText(f"<b>Old:</b> {old_label}<br><b>New:</b> {new_label}")
        scroll = self.tree.verticalScrollBar().value()
        self.result = compare(old, new)
        self.tree.clear()
        bold = QFont(self.tree.font())
        bold.setBold(True)
        for kind, title in _GROUPS:
            diffs = self.result.of_kind(kind)
            if not diffs:
                continue
            group = QTreeWidgetItem([f"{title} ({len(diffs)})"])
            group.setFont(0, bold)
            group.setFirstColumnSpanned(True)
            group.setData(0, UID_ROLE, None)
            self.tree.addTopLevelItem(group)
            for d in diffs:
                name = f"{d.name}   ({d.where})" if d.where else d.name
                n = len(d.changes)
                field = f"{n} field{'s' if n != 1 else ''}" if kind == CHANGED else ""
                row = QTreeWidgetItem(group, [name, d.uid, field, "", ""])
                row.setData(0, UID_ROLE, d.uid)
                row.setToolTip(0, name)
                for c in d.changes:
                    ch = QTreeWidgetItem(row, ["", "", c.field, _one_line(c.old),
                                               _one_line(c.new)])
                    ch.setData(0, UID_ROLE, d.uid)
                    ch.setToolTip(3, c.old)
                    ch.setToolTip(4, c.new)
            group.setExpanded(True)
        if self.result.columns:
            group = QTreeWidgetItem([f"Columns ({len(self.result.columns)})"])
            group.setFont(0, bold)
            group.setFirstColumnSpanned(True)
            self.tree.addTopLevelItem(group)
            for c in self.result.columns:
                QTreeWidgetItem(group, [c.label, "", c.kind.capitalize(), "", c.detail])
            group.setExpanded(True)
        if self.result.same:
            empty = QTreeWidgetItem(["The two databases have the same items and columns."])
            empty.setFirstColumnSpanned(True)
            self.tree.addTopLevelItem(empty)
        self._expand(self.expand_changes.isChecked())
        for c in range(5):
            self.tree.resizeColumnToContents(c)
        self.tree.setColumnWidth(0, min(self.tree.columnWidth(0), 360))
        self.tree.verticalScrollBar().setValue(scroll)
        self.summary.setText(self.result.summary())

    def _expand(self, on: bool) -> None:
        for i in range(self.tree.topLevelItemCount()):
            g = self.tree.topLevelItem(i)
            for j in range(g.childCount()):
                if g.child(j).childCount():
                    g.child(j).setExpanded(on)

    def _show_item(self, item: QTreeWidgetItem, _col: int) -> None:
        uid = item.data(0, UID_ROLE)
        if uid and uid in self.model.db.items:
            self._select(uid)

    def copy(self) -> None:
        if self.result is not None:
            QGuiApplication.clipboard().setText(to_tsv(comparison_rows(self.result)))
