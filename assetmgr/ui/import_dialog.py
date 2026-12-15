"""Import from CSV / Excel: choose what each file column becomes, preview, import."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from ..importers import (
    ColumnMapping,
    ImportError_,
    ImportPlan,
    Table,
    Target,
    _cell_text,
    build_plan,
    read_table,
    suggest_mapping,
)
from ..model import UID_KEY, ColumnType, Database

_SPECIAL = [
    ("— Ignore —", (Target.IGNORE, None)),
    ("UID (keep item IDs)", (Target.UID, None)),
    ("Level (hierarchy)", (Target.LEVEL, None)),
    ("Parent UID (hierarchy)", (Target.PARENT, None)),
]
_NEW = "+ New column"
_TYPES = [ColumnType.TEXT, ColumnType.NUMBER, ColumnType.DATE, ColumnType.CHOICE, ColumnType.BOOL]


class ImportDialog(QDialog):
    def __init__(self, db: Database, path: str, table: Table, selected_label: str | None = None,
                 parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Import {Path(path).name}")
        self.db, self.path, self.table = db, path, table
        self._plan: ImportPlan | None = None

        self.sheet_combo = QComboBox()
        self.sheet_combo.addItems(table.sheets)
        if table.sheet:
            self.sheet_combo.setCurrentText(table.sheet)
        self.sheet_combo.currentTextChanged.connect(self._sheet_changed)

        self.grid = QTableWidget(0, 4)
        self.grid.setHorizontalHeaderLabels(["File column", "Example values", "Import as", "Type"])
        self.grid.verticalHeader().setVisible(False)
        self.grid.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        h = self.grid.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        h.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)

        self.keep_uids = QCheckBox("Keep UIDs from the file when they are not already in use")
        self.keep_uids.setChecked(True)
        self.keep_uids.toggled.connect(self._update_plan)
        self.under_selected = QCheckBox(
            f"Put the imported items inside “{selected_label}”" if selected_label else "")
        self.under_selected.setVisible(bool(selected_label))

        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.warnings = QPlainTextEdit()
        self.warnings.setReadOnly(True)
        self.warnings.setMaximumHeight(110)

        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                        | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Import")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)

        form = QFormLayout()
        if len(table.sheets) > 1:
            form.addRow("Sheet:", self.sheet_combo)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(QLabel("Choose what each column in the file becomes:"))
        lay.addWidget(self.grid, 1)
        lay.addWidget(self.keep_uids)
        lay.addWidget(self.under_selected)
        lay.addWidget(self.summary)
        lay.addWidget(self.warnings)
        lay.addWidget(self.buttons)
        self.resize(820, 560)
        self._fill()

    # ----------------------------------------------------------------- grid
    def _fill(self) -> None:
        t = self.table
        mapping = suggest_mapping(self.db, t)
        self.grid.setRowCount(len(t.headers))
        for i, (header, m) in enumerate(zip(t.headers, mapping)):
            name = QTableWidgetItem(header)
            name.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self.grid.setItem(i, 0, name)
            samples = [_cell_text(v) for v in t.column(i) if v not in (None, "")][:4]
            ex = QTableWidgetItem("  ·  ".join(s.replace("\n", " ⏎ ") for s in samples))
            ex.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self.grid.setItem(i, 1, ex)

            target = QComboBox()
            for label, data in _SPECIAL:
                target.addItem(label, data)
            for c in self.db.columns:
                if c.key != UID_KEY:
                    target.addItem(f"→ {c.label}", (Target.COLUMN, c.key))
            target.addItem(_NEW, (Target.NEW, None))
            want = (m.target, m.key)
            idx = next((j for j in range(target.count()) if target.itemData(j) == want), 0)
            target.setCurrentIndex(idx)
            target.currentIndexChanged.connect(self._update_plan)
            self.grid.setCellWidget(i, 2, target)

            ctype = QComboBox()
            for ct in _TYPES:
                ctype.addItem(ct.value.capitalize(), ct.value)
            ctype.setCurrentIndex(_TYPES.index(m.new_type))
            ctype.setProperty("multiline", m.new_multiline)
            ctype.currentIndexChanged.connect(self._update_plan)
            self.grid.setCellWidget(i, 3, ctype)
        self._update_plan()

    def mapping(self) -> list[ColumnMapping]:
        out = []
        for i, header in enumerate(self.table.headers):
            target, key = self.grid.cellWidget(i, 2).currentData()
            ctype_box = self.grid.cellWidget(i, 3)
            out.append(ColumnMapping(Target(target), key, new_label=header,
                                     new_type=ColumnType(ctype_box.currentData()),
                                     new_multiline=bool(ctype_box.property("multiline"))))
        return out

    def _sheet_changed(self, name: str) -> None:
        try:
            self.table = read_table(self.path, sheet=name)
        except (OSError, ImportError_) as e:
            QMessageBox.warning(self, "Import", str(e))
            return
        self._fill()

    def _update_plan(self, *_) -> None:
        mapping = self.mapping()
        for i, m in enumerate(mapping):
            self.grid.cellWidget(i, 3).setEnabled(m.target is Target.NEW)
        self._plan = build_plan(self.db, self.table, mapping, self.keep_uids.isChecked())
        p = self._plan
        how = {"parent": "nested using the UID and Parent UID columns",
               "level": "nested using the Level column",
               "flat": "all at one level (no Level or Parent UID column chosen)"}[p.hierarchy]
        text = f"<b>{len(p.rows)} items</b> will be imported, {how}."
        if p.new_columns:
            text += " New columns: " + ", ".join(
                f"{c.label} ({c.type.value})" for c in p.new_columns) + "."
        self.summary.setText(text)
        warn = list(p.warnings)
        if p.skipped_warnings:
            warn.append(f"… and {p.skipped_warnings} more.")
        self.warnings.setPlainText("\n".join(warn) if warn else "No problems found.")
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(bool(p.rows))

    def plan(self) -> ImportPlan:
        assert self._plan is not None
        return self._plan
