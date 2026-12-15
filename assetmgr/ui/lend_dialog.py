"""Ask who borrows the selected items, and when they must come back."""

from __future__ import annotations

import datetime as dt

from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QCompleter,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

DEFAULT_DAYS = 14


class LendDialog(QDialog):
    def __init__(self, count: int, names: list[str], on_loan: int = 0,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Lend")
        self.person = QLineEdit()
        self.person.setPlaceholderText("Name of the person")
        completer = QCompleter(names, self)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self.person.setCompleter(completer)
        self.due_check = QCheckBox("Due back")
        self.due_check.setChecked(True)
        self.due = QDateEdit(QDate.currentDate().addDays(DEFAULT_DAYS))
        self.due.setCalendarPopup(True)
        self.due.setDisplayFormat("yyyy-MM-dd")
        self.due.setMinimumDate(QDate.currentDate())
        self.due_check.toggled.connect(self.due.setEnabled)
        due_row = QHBoxLayout()
        due_row.addWidget(self.due_check)
        due_row.addWidget(self.due, 1)
        self.note = QLineEdit()
        self.note.setPlaceholderText("Optional, for the history")

        form = QFormLayout()
        form.addRow("Lend to:", self.person)
        form.addRow("", due_row)
        form.addRow("Note:", self.note)
        what = f"Lend {count} item{'s' if count != 1 else ''}."
        if on_loan:
            what += (f" {on_loan} of them {'is' if on_loan == 1 else 'are'} on loan now; "
                     "this replaces that loan.")
        head = QLabel(what)
        head.setWordWrap(True)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                        | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Lend")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.person.textChanged.connect(self._update)
        lay = QVBoxLayout(self)
        lay.addWidget(head)
        lay.addLayout(form)
        lay.addWidget(self.buttons)
        self.setMinimumWidth(380)
        self._update()

    def _update(self) -> None:
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(
            bool(self.person.text().strip()))

    def values(self) -> tuple[str, dt.date | None, str]:
        due = self.due.date().toPython() if self.due_check.isChecked() else None
        return self.person.text().strip(), due, self.note.text().strip()
