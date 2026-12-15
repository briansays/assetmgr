"""Undo/redo support.

Every change to the database goes through a few primitive model operations:
insert a subtree, remove one, move an item, set a value, set the hidden flag,
or swap the column set.  While a command runs for the first time, the model
records each primitive together with what it needs to reverse it.  Undo replays
that list backwards and redo replays it forwards.  So any user action, however
many steps it takes, becomes one undoable command.

Use :func:`run_undoable` to perform an action.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Callable

from PySide6.QtGui import QUndoCommand, QUndoStack

if TYPE_CHECKING:
    from .tree_model import AssetTreeModel


class RecordedCommand(QUndoCommand):
    """An already-performed action, kept as its recorded primitive steps."""

    def __init__(self, model: "AssetTreeModel", text: str, ops: list) -> None:
        super().__init__(text)
        self._model = model
        self._ops = ops
        self._applied = True  # QUndoStack.push() calls redo(); the action already ran

    def redo(self) -> None:
        if self._applied:
            self._applied = False
            return
        self._model.replay(self._ops, forward=True)

    def undo(self) -> None:
        self._model.replay(self._ops, forward=False)


def run_undoable(stack: "QUndoStack", model: "AssetTreeModel", text: str,
                 fn: Callable[[], Any]) -> Any:
    """Run ``fn`` and, if it changed anything, put it on ``stack`` as ``text``.

    Running first and pushing after means a no-op (e.g. "Move Up" on the first
    row) never reaches the stack, so it cannot wipe the redo history.  Steps
    done before an exception are still pushed, so they can be undone, and the
    exception is then re-raised.
    """
    ops, result, error = model.record(fn)
    if ops:
        stack.push(RecordedCommand(model, text, ops))
    if error is not None:
        raise error
    return result
