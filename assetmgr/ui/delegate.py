"""Cell editors per column type and the sub-item count annotation."""

from __future__ import annotations

from typing import Any, Callable

from PySide6.QtCore import QDate, QModelIndex, Qt
from PySide6.QtGui import QDoubleValidator, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDateEdit,
    QLineEdit,
    QPlainTextEdit,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
)

from ..model import ColumnDef, ColumnType
from .autocomplete import SuggestComboBox, SuggestLineEdit, suggestions_for
from .tree_model import AttachmentCountRole, ChildCountRole, ColumnRole

_EMPTY_DATE = QDate(1900, 1, 1)


def _db(index: QModelIndex):
    """The Database behind an index, through any proxy models."""
    m = index.model()
    while hasattr(m, "sourceModel"):
        m = m.sourceModel()
    return m.db


class AssetDelegate(QStyledItemDelegate):
    """Cell editors and painting.

    The owner can set two hooks for editing many selected rows at once:
    ``rows_affected(index) -> int`` says how many rows an edit of ``index``
    changes (for the editor's hint), and ``multi_edit(index, raw) -> bool``
    applies a finished edit; it returns False to fall back to a one-cell edit.
    """

    rows_affected: Callable[[QModelIndex], int] | None = None
    multi_edit: Callable[[QModelIndex, Any], bool] | None = None

    # ----------------------------------------------------------------- editors
    def createEditor(self, parent, option, index: QModelIndex):
        editor = self._create_editor(parent, option, index)
        n = self.rows_affected(index) if self.rows_affected and editor is not None else 1
        if n > 1:
            hint = f"Applies to {n} selected rows"
            editor.setToolTip(hint)
            if isinstance(editor, QLineEdit):
                editor.setPlaceholderText(hint)
            elif isinstance(editor, QComboBox) and editor.lineEdit() is not None:
                editor.lineEdit().setPlaceholderText(hint)
            elif isinstance(editor, QPlainTextEdit):
                editor.setPlaceholderText(hint)
        return editor

    def _create_editor(self, parent, option, index: QModelIndex):
        col: ColumnDef = index.data(ColumnRole)
        if col is None:
            return super().createEditor(parent, option, index)
        if col.type is ColumnType.DATE:
            ed = QDateEdit(parent)
            ed.setCalendarPopup(True)
            ed.setDisplayFormat("yyyy-MM-dd")
            ed.setMinimumDate(_EMPTY_DATE)
            ed.setSpecialValueText(" ")  # shown for the minimum date = "no date"
            return ed
        if col.type is ColumnType.CHOICE:
            cb = SuggestComboBox(lambda: suggestions_for(_db(index), col), parent)
            cb.refresh_suggestions()
            return cb
        if col.type is ColumnType.NUMBER:
            le = QLineEdit(parent)
            v = QDoubleValidator(le)
            v.setNotation(QDoubleValidator.Notation.StandardNotation)
            le.setValidator(v)
            return le
        if col.multiline:
            ed = QPlainTextEdit(parent)
            ed.setTabChangesFocus(True)
            ed.setToolTip("Enter adds a line. Click elsewhere or press Tab to finish; Esc cancels.")
            return ed
        ed = SuggestLineEdit(lambda: suggestions_for(_db(index), col), parent)
        ed.refresh_suggestions()
        return ed

    def updateEditorGeometry(self, editor, option, index: QModelIndex) -> None:
        if isinstance(editor, QPlainTextEdit):
            # A multi-line editor needs more room than one table row.
            r = option.rect
            h = max(r.height() * 6, 140)
            w = max(r.width(), 360)
            vp = editor.parentWidget()
            if vp is not None:  # keep it inside the view
                r.moveTop(min(r.top(), max(0, vp.height() - h)))
                r.moveLeft(min(r.left(), max(0, vp.width() - w)))
            editor.setGeometry(r.left(), r.top(), w, h)
            return
        super().updateEditorGeometry(editor, option, index)

    def setEditorData(self, editor, index: QModelIndex) -> None:
        value = index.data(Qt.ItemDataRole.EditRole)
        if isinstance(editor, QDateEdit):
            d = QDate.fromString(value, "yyyy-MM-dd") if value else QDate()
            editor.setDate(d if d.isValid() else _EMPTY_DATE)
            if not value:
                # Open the calendar on today rather than the 1900 sentinel.
                editor.calendarWidget().setSelectedDate(QDate.currentDate())
        elif isinstance(editor, QComboBox):
            editor.setCurrentText("" if value is None else str(value))
        elif isinstance(editor, QPlainTextEdit):
            editor.setPlainText("" if value is None else str(value))
            editor.moveCursor(editor.textCursor().MoveOperation.End)
        elif isinstance(editor, QLineEdit):
            col: ColumnDef = index.data(ColumnRole)
            editor.setText(col.format(value) if col else ("" if value is None else str(value)))
        else:
            super().setEditorData(editor, index)

    def setModelData(self, editor, model, index: QModelIndex) -> None:
        if isinstance(editor, QDateEdit):
            d = editor.date()
            raw = None if d == _EMPTY_DATE else d.toString("yyyy-MM-dd")
        elif isinstance(editor, QComboBox):
            raw = editor.currentText()
        elif isinstance(editor, QPlainTextEdit):
            raw = editor.toPlainText()
        elif isinstance(editor, QLineEdit):
            raw = editor.text()
        else:
            return super().setModelData(editor, model, index)
        if self.multi_edit is not None and self.multi_edit(index, raw):
            return
        model.setData(index, raw)

    # ------------------------------------------------------------------ paint
    def paint(self, painter, option, index: QModelIndex) -> None:
        count = index.data(ChildCountRole) if index.column() == 0 else 0
        files = index.data(AttachmentCountRole) if index.column() == 0 else 0
        if not count and not files:
            return super().paint(painter, option, index)

        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        text = opt.text
        opt.text = ""
        widget = opt.widget
        style = widget.style() if widget else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, widget)

        rect = style.subElementRect(QStyle.SubElement.SE_ItemViewItemText, opt, widget)
        rect = rect.adjusted(2, 0, -2, 0)
        parts = []
        if count:
            parts.append(f"({count} sub-item{'s' if count != 1 else ''})")
        if files:
            parts.append(f"· {files} file{'s' if files != 1 else ''}")
        note = "  " + "  ".join(parts)
        note_w = opt.fontMetrics.horizontalAdvance(note)

        selected = bool(opt.state & QStyle.StateFlag.State_Selected)
        group = QPalette.ColorGroup.Active if opt.state & QStyle.StateFlag.State_Active \
            else QPalette.ColorGroup.Inactive
        text_color = opt.palette.color(
            group, QPalette.ColorRole.HighlightedText if selected else QPalette.ColorRole.Text)
        note_color = text_color if selected else opt.palette.color(
            group, QPalette.ColorRole.PlaceholderText)

        painter.save()
        align = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        font = opt.font
        font.setBold(bool(count))  # parents are bold
        painter.setFont(font)
        bold_fm = painter.fontMetrics()
        main = bold_fm.elidedText(text, Qt.TextElideMode.ElideRight, max(0, rect.width() - note_w))
        painter.setPen(text_color)
        painter.drawText(rect, align, main)
        font.setBold(False)
        painter.setFont(font)
        painter.setPen(note_color)
        painter.drawText(rect.adjusted(bold_fm.horizontalAdvance(main), 0, 0, 0), align, note)
        painter.restore()
