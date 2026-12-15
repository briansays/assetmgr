"""Tree view with drag-and-drop to reorder and nest items.

The view does not let Qt move the rows.  It works out *what* was dropped and
*where*, then emits :attr:`AssetTreeView.itemsDropped`; the main window applies
the move through the model.  Dropping on a row nests the items inside it;
dropping on the line between rows places them there.
"""

from __future__ import annotations

import json
from enum import Enum

from PySide6.QtCore import QByteArray, QMimeData, QPoint, Qt, Signal
from PySide6.QtGui import QColor, QDrag, QPainter, QPixmap
from PySide6.QtWidgets import QAbstractItemView, QTreeView

MIME_TYPE = "application/x-assetmgr-uids"


class DropPosition(str, Enum):
    INSIDE = "inside"            # last child of the target
    FIRST_CHILD = "first_child"  # first child of the target (below an expanded row)
    BEFORE = "before"            # sibling just above the target
    AFTER = "after"              # sibling just below the target
    END = "end"                  # end of the top level (empty space)


class AssetTreeView(QTreeView):
    # (dragged UIDs in display order, target UID or None, DropPosition)
    itemsDropped = Signal(list, object, object)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setAutoExpandDelay(700)  # hover over a collapsed row to open it
        # Set by the owner: (dragged uids, target uid, position) -> bool
        self.can_drop = lambda uids, target, pos: True
        # Set by the owner: proxy/view index -> uid
        self.uid_for_index = lambda index: None
        self.drag_uids = lambda: []

    # ------------------------------------------------------------------ drag
    def startDrag(self, supported_actions) -> None:
        uids = self.drag_uids()
        if not uids:
            return
        mime = QMimeData()
        mime.setData(MIME_TYPE, QByteArray(json.dumps(uids).encode()))
        drag = QDrag(self)
        drag.setMimeData(mime)
        pm, hot = self._drag_pixmap(len(uids))
        if pm is not None:
            drag.setPixmap(pm)
            drag.setHotSpot(hot)
        # The drop handler performs the move, so nothing to remove afterwards.
        drag.exec(Qt.DropAction.MoveAction)

    def _drag_pixmap(self, count: int) -> tuple[QPixmap | None, QPoint]:
        index = self.currentIndex()
        if not index.isValid():
            return None, QPoint()
        rect = self.visualRect(index.siblingAtColumn(0))
        rect.setLeft(0)
        rect.setWidth(min(420, self.viewport().width()))
        if rect.isEmpty():
            return None, QPoint()
        pm = self.viewport().grab(rect)
        if count > 1:
            p = QPainter(pm)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            text = f"{count} items"
            fm = p.fontMetrics()
            w, h = fm.horizontalAdvance(text) + 14, fm.height() + 4
            x, y = pm.width() / pm.devicePixelRatio() - w - 4, 2
            p.setBrush(self.palette().highlight())
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(x, y, w, h - 4, 8, 8)
            p.setPen(self.palette().highlightedText().color())
            p.drawText(int(x + 7), int(y + fm.ascent()), text)
            p.end()
        faded = QPixmap(pm.size())
        faded.setDevicePixelRatio(pm.devicePixelRatio())
        faded.fill(QColor(0, 0, 0, 0))
        p = QPainter(faded)
        p.setOpacity(0.8)
        p.drawPixmap(0, 0, pm)
        p.end()
        return faded, QPoint(16, int(rect.height() / 2))

    # ------------------------------------------------------------------ drop
    @staticmethod
    def _decode(event) -> list[str] | None:
        md = event.mimeData()
        if not md.hasFormat(MIME_TYPE):
            return None
        try:
            uids = json.loads(bytes(md.data(MIME_TYPE)).decode())
        except ValueError:
            return None
        return [u for u in uids if isinstance(u, str)] or None

    def _target(self, event) -> tuple[str | None, DropPosition]:
        """Map the current drop indicator to (target uid, position)."""
        pos = self.dropIndicatorPosition()
        index = self.indexAt(event.position().toPoint())
        Ind = QAbstractItemView.DropIndicatorPosition
        if pos == Ind.OnViewport or not index.isValid():
            return None, DropPosition.END
        index = index.siblingAtColumn(0)
        uid = self.uid_for_index(index)
        if pos == Ind.OnItem:
            return uid, DropPosition.INSIDE
        if pos == Ind.AboveItem:
            return uid, DropPosition.BEFORE
        # Below an expanded row with children, the next row is its first child,
        # so the drop lands there.
        if self.isExpanded(index) and self.model().rowCount(index) > 0:
            return uid, DropPosition.FIRST_CHILD
        return uid, DropPosition.AFTER

    def dragEnterEvent(self, event) -> None:
        if event.source() is self and self._decode(event):
            super().dragEnterEvent(event)
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event) -> None:
        uids = self._decode(event) if event.source() is self else None
        if not uids:
            event.ignore()
            return
        super().dragMoveEvent(event)  # updates the drop indicator / autoscroll
        target, pos = self._target(event)
        if self.can_drop(uids, target, pos):
            event.setDropAction(Qt.DropAction.MoveAction)
            event.accept()
        else:
            event.ignore()

    def dropEvent(self, event) -> None:
        uids = self._decode(event) if event.source() is self else None
        if not uids:
            event.ignore()
            return
        target, pos = self._target(event)
        # Hide the indicator and stop autoscroll the way the base class would.
        self.setState(QAbstractItemView.State.NoState)
        self.viewport().update()
        if not self.can_drop(uids, target, pos):
            event.ignore()
            return
        event.setDropAction(Qt.DropAction.MoveAction)
        event.accept()
        self.itemsDropped.emit(uids, target, pos)
