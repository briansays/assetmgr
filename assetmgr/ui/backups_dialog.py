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
    """After ``exec()``, ``chosen`` is the selected backup (or None), and
    ``action`` is "restore" or "compare". With ``compare_only``, the dialog
    only offers Compare."""

    def __init__(self, db_path: Path, keep: int, parent: QWidget | None = None,
                 compare_only: bool = False) -> None:
        super().__init__(parent)
        self.setWindowTitle("Compare with Backup" if compare_only else "Restore Backup")
        self.chosen: Path | None = None
        self.action = "restore"
        self.chosen_label = ""
        self.folder = backup_dir(db_path)
        backups = list_backups(db_path)

        if keep:
            how = (f"Before each save, AssetMgr copies {db_path.name} into the folder "
                   f"“{self.folder.name}” and keeps the newest {keep}.")
        else:
            how = "Backups are off. To turn them on, use Preferences → General."
        if compare_only:
            how += " Compare shows what changed between a backup and this window."
        else:
            how += (" Restoring puts the backup in this window. The file changes only "
                    "when you save, and that save makes a backup of it first. Compare "
                    "shows what changed between a backup and this window.")
        intro = QLabel(how)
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
        self.list.itemDoubleClicked.connect(
            lambda *_: self._choose("compare" if compare_only else "restore"))
        self.list.currentItemChanged.connect(lambda *_: self._update())

        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.btn_restore = QPushButton("Restore")
        self.btn_restore.clicked.connect(lambda: self._choose("restore"))
        self.btn_compare = QPushButton("Compare")
        self.btn_compare.setToolTip("Show what changed between the backup and this window")
        self.btn_compare.clicked.connect(lambda: self._choose("compare"))
        (self.btn_compare if compare_only else self.btn_restore).setDefault(True)
        self.btn_folder = QPushButton("Show Folder")
        self.btn_folder.setEnabled(self.folder.is_dir())
        self.btn_folder.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.folder))))
        self.buttons.addButton(self.btn_folder, QDialogButtonBox.ButtonRole.ActionRole)
        self.buttons.addButton(self.btn_compare, QDialogButtonBox.ButtonRole.ActionRole)
        if not compare_only:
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
        self.btn_compare.setEnabled(self.list.currentItem() is not None)

    def _choose(self, action: str) -> None:
        it = self.list.currentItem()
        if it is None:
            return
        self.action = action
        self.chosen = Path(it.data(0, PATH_ROLE))
        self.chosen_label = it.text(0)
        self.accept()
