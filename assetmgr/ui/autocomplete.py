"""Suggest values already used in a column while the user types.

Suggestions are ordered by how often each value is used, so the usual answer
is the first one offered.  They are rebuilt every time an editor gains focus,
so they always reflect the current data and the current preferences.
"""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QStringListModel, Qt
from PySide6.QtWidgets import QComboBox, QCompleter, QLineEdit, QWidget

from ..model import UID_KEY, ColumnDef, ColumnType, Database
from .theme import current_settings

MAX_VISIBLE = 10


def suggestions_for(db: Database, col: ColumnDef | None) -> list[str]:
    """Values to offer for ``col``: [] when autocomplete does not apply.

    Choice columns always get their predefined choices, even with autocomplete
    off; with it on, values typed in by hand are added after them.
    """
    if col is None or col.key == UID_KEY:
        return []
    if not current_settings().autocomplete:
        return list(col.choices) if col.type is ColumnType.CHOICE else []
    if col.type is ColumnType.CHOICE:
        used = db.common_values(col.key)
        # Predefined choices first (in their own order), then ad-hoc values in use.
        known = {c.casefold() for c in col.choices}
        return list(col.choices) + [v for v in used if v.casefold() not in known]
    if col.type is ColumnType.TEXT and not col.multiline:
        return db.common_values(col.key)
    return []


def make_completer() -> QCompleter:
    # No parent on purpose: Qt deletes a completer that is parented to its widget
    # whenever setCompleter() replaces or removes it.  The widget keeps a Python
    # reference instead, so one completer is reused for the widget's lifetime.
    c = QCompleter()
    c.setModel(QStringListModel(c))
    c.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
    c.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
    c.setModelSorting(QCompleter.ModelSorting.UnsortedModel)  # keep most-used first
    c.setMaxVisibleItems(MAX_VISIBLE)
    return c


def _apply(widget: QLineEdit | QComboBox, completer: QCompleter, words: list[str]) -> None:
    """Point ``completer`` at ``words`` and attach it, or detach it if off/empty."""
    settings = current_settings()
    if not words or not settings.autocomplete:
        # Also drops the default completer an editable QComboBox creates itself.
        if widget.completer() is not None:
            widget.setCompleter(None)
        return
    completer.model().setStringList(words)
    completer.setFilterMode(Qt.MatchFlag.MatchContains if settings.autocomplete_anywhere
                            else Qt.MatchFlag.MatchStartsWith)
    if widget.completer() is not completer:
        widget.setCompleter(completer)


class SuggestLineEdit(QLineEdit):
    """A line edit whose suggestions are refreshed from ``source()`` on focus."""

    def __init__(self, source: Callable[[], list[str]], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._source = source
        self._completer = make_completer()

    def refresh_suggestions(self) -> None:
        _apply(self, self._completer, self._source())

    def focusInEvent(self, e) -> None:
        self.refresh_suggestions()
        super().focusInEvent(e)


class SuggestComboBox(QComboBox):
    """An editable combo box listing ``source()`` values, refreshed on focus/popup."""

    def __init__(self, source: Callable[[], list[str]], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self._source = source
        self._completer = make_completer()

    def refresh_suggestions(self) -> None:
        text = self.currentText()
        words = self._source()
        self.blockSignals(True)
        self.clear()
        self.addItem("")
        self.addItems(words)
        self.setCurrentText(text)
        self.blockSignals(False)
        _apply(self, self._completer, words)

    def focusInEvent(self, e) -> None:
        self.refresh_suggestions()
        super().focusInEvent(e)

    def showPopup(self) -> None:
        self.refresh_suggestions()
        super().showPopup()
