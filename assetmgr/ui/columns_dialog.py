"""Dialogs for managing column definitions."""

from __future__ import annotations

import copy

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from ..model import UID_KEY, ColumnDef, ColumnType, slugify


class ColumnEditDialog(QDialog):
    def __init__(self, col: ColumnDef, existing_keys: set[str], is_new: bool, parent=None):
        super().__init__(parent)
        self.setWindowTitle("New Column" if is_new else f"Edit Column: {col.label}")
        self._col = col
        self._existing = existing_keys
        self._is_new = is_new

        self.label_edit = QLineEdit(col.label)
        self.type_combo = QComboBox()
        for t in ColumnType:
            # Store the plain value: PySide returns combo data as str, not the enum.
            self.type_combo.addItem(t.value.capitalize(), t.value)
        self.type_combo.setCurrentIndex(list(ColumnType).index(col.type))
        self.type_combo.setEnabled(col.key != UID_KEY)
        self.choices_edit = QLineEdit(", ".join(col.choices))
        self.choices_edit.setPlaceholderText("Comma-separated, e.g. Active, Spare, Retired")
        self.expiry_check = QCheckBox("Track expiration (highlight expired / expiring soon)")
        self.expiry_check.setChecked(col.track_expiry)
        self.multiline_check = QCheckBox("Multi-line text (notes, descriptions, config snippets)")
        self.multiline_check.setChecked(col.multiline)

        form = QFormLayout()
        form.addRow("Label:", self.label_edit)
        form.addRow("Type:", self.type_combo)
        form.addRow("Choices:", self.choices_edit)
        form.addRow("", self.expiry_check)
        form.addRow("", self.multiline_check)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(buttons)

        self.type_combo.currentIndexChanged.connect(self._update_enabled)
        self._update_enabled()
        self.resize(420, self.sizeHint().height())

    def _update_enabled(self) -> None:
        t = ColumnType(self.type_combo.currentData())
        self.choices_edit.setEnabled(t is ColumnType.CHOICE)
        self.expiry_check.setEnabled(t is ColumnType.DATE)
        self.multiline_check.setEnabled(t is ColumnType.TEXT)

    def accept(self) -> None:
        label = self.label_edit.text().strip()
        if not label:
            QMessageBox.warning(self, "Column", "A column needs a label.")
            return
        self._col.label = label
        self._col.type = ColumnType(self.type_combo.currentData())
        self._col.choices = [c.strip() for c in self.choices_edit.text().split(",") if c.strip()]
        self._col.track_expiry = self._col.type is ColumnType.DATE and self.expiry_check.isChecked()
        self._col.multiline = self._col.type is ColumnType.TEXT and self.multiline_check.isChecked()
        if self._is_new:
            base = slugify(label)
            key, n = base, 2
            while key in self._existing:
                key, n = f"{base}_{n}", n + 1
            self._col.key = key
        super().accept()


class ColumnsDialog(QDialog):
    """Add, edit, remove, reorder and show/hide columns.

    Works on a copy; read :attr:`columns` after the dialog is accepted.
    """

    def __init__(self, columns: list[ColumnDef], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Manage Columns")
        self.columns = [copy.deepcopy(c) for c in columns]

        self.list = QListWidget()
        self.list.itemDoubleClicked.connect(lambda _: self._edit())
        self.list.itemChanged.connect(self._check_changed)
        self.list.currentRowChanged.connect(self._update_buttons)

        self.add_btn = QPushButton("Add…")
        self.edit_btn = QPushButton("Edit…")
        self.remove_btn = QPushButton("Remove")
        self.up_btn = QPushButton("Move Up")
        self.down_btn = QPushButton("Move Down")
        self.add_btn.clicked.connect(self._add)
        self.edit_btn.clicked.connect(self._edit)
        self.remove_btn.clicked.connect(self._remove)
        self.up_btn.clicked.connect(lambda: self._move(-1))
        self.down_btn.clicked.connect(lambda: self._move(1))

        side = QVBoxLayout()
        for b in (self.add_btn, self.edit_btn, self.remove_btn, self.up_btn, self.down_btn):
            side.addWidget(b)
        side.addStretch(1)

        body = QHBoxLayout()
        body.addWidget(self.list, 1)
        body.addLayout(side)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)

        lay = QVBoxLayout(self)
        lay.addLayout(body)
        lay.addWidget(buttons)
        self.resize(460, 420)
        self._rebuild(0)

    def _describe(self, c: ColumnDef) -> str:
        extra = c.type.value
        if c.track_expiry:
            extra += ", expiry"
        if c.multiline:
            extra += ", multi-line"
        if c.builtin:
            extra += ", default"
        return f"{c.label}    [{extra}]"

    def _rebuild(self, select: int) -> None:
        self.list.blockSignals(True)
        self.list.clear()
        for c in self.columns:
            it = QListWidgetItem(self._describe(c))
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked if c.visible else Qt.CheckState.Unchecked)
            self.list.addItem(it)
        self.list.blockSignals(False)
        self.list.setCurrentRow(max(0, min(select, len(self.columns) - 1)))
        self._update_buttons()

    def _check_changed(self, it: QListWidgetItem) -> None:
        self.columns[self.list.row(it)].visible = it.checkState() == Qt.CheckState.Checked

    def _update_buttons(self) -> None:
        r = self.list.currentRow()
        has = 0 <= r < len(self.columns)
        self.edit_btn.setEnabled(has)
        self.remove_btn.setEnabled(has and self.columns[r].key != UID_KEY)
        self.up_btn.setEnabled(has and r > 0)
        self.down_btn.setEnabled(has and r < len(self.columns) - 1)

    def _add(self) -> None:
        col = ColumnDef(key="", label="")
        dlg = ColumnEditDialog(col, {c.key for c in self.columns}, True, self)
        if dlg.exec():
            r = self.list.currentRow() + 1 if self.list.currentRow() >= 0 else len(self.columns)
            self.columns.insert(r, col)
            self._rebuild(r)

    def _edit(self) -> None:
        r = self.list.currentRow()
        if r < 0:
            return
        dlg = ColumnEditDialog(self.columns[r], {c.key for c in self.columns}, False, self)
        if dlg.exec():
            self._rebuild(r)

    def _remove(self) -> None:
        r = self.list.currentRow()
        if r < 0 or self.columns[r].key == UID_KEY:
            return
        c = self.columns[r]
        if QMessageBox.question(
            self, "Remove Column",
            f"Remove column “{c.label}”? Its values will be deleted from every item "
            "when you press OK.\n\n(To keep the values, uncheck the column to hide it instead.)",
        ) == QMessageBox.StandardButton.Yes:
            del self.columns[r]
            self._rebuild(r)

    def _move(self, delta: int) -> None:
        r = self.list.currentRow()
        t = r + delta
        if 0 <= r < len(self.columns) and 0 <= t < len(self.columns):
            self.columns[r], self.columns[t] = self.columns[t], self.columns[r]
            self._rebuild(t)

    def _accept(self) -> None:
        if not any(c.visible for c in self.columns):
            QMessageBox.warning(self, "Columns", "At least one column must be visible.")
            return
        self.accept()
