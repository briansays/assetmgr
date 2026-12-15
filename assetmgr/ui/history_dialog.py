"""Change history of all items, with filters and export."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QDate, Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..history import HistoryRow, collect, filter_rows, people
from .tree_model import AssetTreeModel

UID_ROLE = Qt.ItemDataRole.UserRole
EVERYONE = "Everyone"


class HistoryDialog(QDialog):
    """Modeless. ``select(uid)`` shows an item in the main window;
    ``selected()`` returns the main window's selected UIDs; ``export(rows, kind)``
    saves rows ("csv" or "xlsx")."""

    SHOWN = 5000

    def __init__(self, model: AssetTreeModel, select: Callable[[str], None],
                 selected: Callable[[], list[str]],
                 export: Callable[[list[HistoryRow], str], None],
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Change History")
        self.model = model
        self._select = select
        self._selected = selected
        self._export = export
        self.rows: list[HistoryRow] = []

        self.person = QComboBox()
        self.person.setMinimumContentsLength(12)
        self.from_check = QCheckBox("From")
        self.to_check = QCheckBox("To")
        today = QDate.currentDate()
        self.from_date = QDateEdit(today.addDays(-30))
        self.to_date = QDateEdit(today)
        for d, c in ((self.from_date, self.from_check), (self.to_date, self.to_check)):
            d.setCalendarPopup(True)
            d.setDisplayFormat("yyyy-MM-dd")
            d.setEnabled(False)
            c.toggled.connect(d.setEnabled)
            c.toggled.connect(self.apply_filter)
            d.dateChanged.connect(self.apply_filter)
        self.text = QLineEdit()
        self.text.setPlaceholderText("Search item, UID or change…")
        self.text.setClearButtonEnabled(True)
        self.text.textChanged.connect(self.apply_filter)
        self.person.currentIndexChanged.connect(self.apply_filter)
        self.selected_only = QCheckBox("Selected items only")
        self.selected_only.setToolTip("Show only the items that are selected in the main window")
        self.selected_only.toggled.connect(self.refresh)

        top = QHBoxLayout()
        top.addWidget(QLabel("Who:"))
        top.addWidget(self.person)
        top.addSpacing(12)
        for w in (self.from_check, self.from_date, self.to_check, self.to_date):
            top.addWidget(w)
        top.addSpacing(12)
        top.addWidget(self.text, 1)
        top.addWidget(self.selected_only)

        self.list = QTreeWidget()
        self.list.setHeaderLabels(["When", "Who", "UID", "Item", "Change"])
        self.list.setRootIsDecorated(False)
        self.list.setAlternatingRowColors(True)
        self.list.setUniformRowHeights(True)
        self.list.itemDoubleClicked.connect(self._show_item)
        self.summary = QLabel()

        self.btn_export = QPushButton("Export…")
        menu = QMenu(self.btn_export)
        menu.addAction("Export to CSV…", lambda: self._export(self.shown_rows, "csv"))
        menu.addAction("Export to Excel…", lambda: self._export(self.shown_rows, "xlsx"))
        self.btn_export.setMenu(menu)
        self.btn_clear = QPushButton("Clear Filters")
        self.btn_clear.clicked.connect(self.clear_filters)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.close)
        bottom = QHBoxLayout()
        bottom.addWidget(self.summary, 1)
        bottom.addWidget(self.btn_clear)
        bottom.addWidget(self.btn_export)
        bottom.addWidget(buttons)

        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addWidget(self.list)
        lay.addLayout(bottom)
        self.resize(1000, 560)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(150)
        self._timer.timeout.connect(self.refresh)
        for sig in (model.historyChanged, model.rowsRemoved, model.modelReset,
                    model.dataChanged):
            sig.connect(self._schedule)
        self.shown_rows: list[HistoryRow] = []
        self.refresh()

    def _schedule(self, *_args) -> None:
        self._timer.start()

    def refresh(self) -> None:
        """Collect the history again, then filter it."""
        self._timer.stop()
        db = self.model.db
        self.rows = collect(db, self._selected() if self.selected_only.isChecked() else None)
        current = self.person.currentText()
        self.person.blockSignals(True)
        self.person.clear()
        self.person.addItem(EVERYONE)
        self.person.addItems(people(self.rows))
        i = self.person.findText(current)
        self.person.setCurrentIndex(max(0, i))
        self.person.blockSignals(False)
        self.apply_filter()

    def filters(self) -> dict:
        person = self.person.currentText()
        return {
            "person": "" if person == EVERYONE else person,
            "start": self.from_date.date().toPython() if self.from_check.isChecked() else None,
            "end": self.to_date.date().toPython() if self.to_check.isChecked() else None,
            "text": self.text.text(),
        }

    def apply_filter(self, *_args) -> None:
        self.shown_rows = filter_rows(self.rows, **self.filters())
        self.list.clear()
        items = []
        for r in self.shown_rows[:self.SHOWN]:
            it = QTreeWidgetItem([r.at.replace("T", " "), r.by, r.uid, r.item, r.change])
            it.setData(0, UID_ROLE, r.uid)
            it.setToolTip(4, r.change)
            items.append(it)
        self.list.addTopLevelItems(items)
        for c in range(4):
            self.list.resizeColumnToContents(c)
        n, total = len(self.shown_rows), len(self.rows)
        text = f"{n} of {total} changes" if n != total else \
            f"{total} change{'s' if total != 1 else ''}"
        if n > self.SHOWN:
            text += f" (the newest {self.SHOWN} are shown; export includes all)"
        self.summary.setText(text)
        self.btn_export.setEnabled(n > 0)

    def clear_filters(self) -> None:
        for w in (self.person, self.from_check, self.to_check, self.text, self.selected_only):
            w.blockSignals(True)
        self.person.setCurrentIndex(0)
        self.from_check.setChecked(False)
        self.to_check.setChecked(False)
        self.from_date.setEnabled(False)
        self.to_date.setEnabled(False)
        self.text.clear()
        self.selected_only.setChecked(False)
        for w in (self.person, self.from_check, self.to_check, self.text, self.selected_only):
            w.blockSignals(False)
        self.refresh()

    def _show_item(self, row: QTreeWidgetItem, _col: int) -> None:
        uid = row.data(0, UID_ROLE)
        if uid and uid in self.model.db.items:
            self._select(uid)
