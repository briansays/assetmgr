"""Choose a backup of the open database to restore."""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..model import backup_dir, backup_time, format_size, list_backups

PATH_ROLE = Qt.ItemDataRole.UserRole


def _item_count(path: Path) -> str:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return str(len(data.get("items", [])))
    except (OSError, ValueError, AttributeError):
        return "unreadable"


class BackupsDialog(QDialog):
    """After ``exec()``, ``chosen`` is the backup to restore (or None)."""

    def __init__(self, db_path: Path, keep: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Restore Backup")
        self.chosen: Path | None = None
        self.chosen_label = ""
        self.folder = backup_dir(db_path)
        backups = list_backups(db_path)

        if keep:
            how = (f"Before each save, AssetMgr copies {db_path.name} into the folder "
                   f"“{self.folder.name}” and keeps the newest {keep}.")
        else:
            how = "Backups are off. To turn them on, use Preferences → General."
        intro = QLabel(how + " Restoring puts the backup in this window. The file changes "
                       "only when you save, and that save makes a backup of it first.")
        intro.setWordWrap(True)

        self.list = QTreeWidget()
        self.list.setHeaderLabels(["Saved", "Items", "Size"])
        self.list.setRootIsDecorated(False)
        self.list.setAlternatingRowColors(True)
        for p in backups:
            t = backup_time(p)
            when = t.strftime("%Y-%m-%d %H:%M:%S") if t else p.name
            it = QTreeWidgetItem([when, _item_count(p), format_size(p.stat().st_size)])
            it.setData(0, PATH_ROLE, str(p))
            it.setToolTip(0, str(p))
            it.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            it.setTextAlignment(2, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.list.addTopLevelItem(it)
        for c in range(3):
            self.list.resizeColumnToContents(c)
        self.empty = QLabel("There are no backups of this database yet.")
        self.empty.setVisible(not backups)
        self.list.setVisible(bool(backups))
        self.list.itemDoubleClicked.connect(lambda *_: self._restore())
        self.list.currentItemChanged.connect(lambda *_: self._update())

        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.btn_restore = QPushButton("Restore")
        self.btn_restore.setDefault(True)
        self.btn_restore.clicked.connect(self._restore)
        self.btn_folder = QPushButton("Show Folder")
        self.btn_folder.setEnabled(self.folder.is_dir())
        self.btn_folder.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.folder))))
        self.buttons.addButton(self.btn_folder, QDialogButtonBox.ButtonRole.ActionRole)
        self.buttons.addButton(self.btn_restore, QDialogButtonBox.ButtonRole.AcceptRole)
        self.buttons.rejected.connect(self.reject)

        lay = QVBoxLayout(self)
        lay.addWidget(intro)
        lay.addWidget(self.list)
        lay.addWidget(self.empty)
        lay.addWidget(self.buttons)
        self.resize(520, 380)
        if backups:
            self.list.setCurrentItem(self.list.topLevelItem(0))
        self._update()

    def _update(self) -> None:
        self.btn_restore.setEnabled(self.list.currentItem() is not None)

    def _restore(self) -> None:
        it = self.list.currentItem()
        if it is None:
            return
        self.chosen = Path(it.data(0, PATH_ROLE))
        self.chosen_label = it.text(0)
        self.accept()
