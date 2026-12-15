"""Run AssetMgr:  python -m assetmgr [database.amdb]

Environment:
  ASSETMGR_SMOKE_TEST=1   start, open the window, then quit after a moment with
                          exit code 0 (used to check a packaged build works).
  ASSETMGR_SMOKE_TEST_OUT=<file>  also write the smoke-test result to this file.
                          A windowed Windows .exe has no stdout to capture.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    from PySide6.QtCore import QEvent, QSettings, QTimer
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication

    from . import __version__
    from .ui.main_window import MainWindow
    from .ui.settings import AppSettings

    class AssetMgrApp(QApplication):
        """Receives macOS "open file" events (double-click, drop on the Dock icon)."""

        def __init__(self, args: list[str]) -> None:
            super().__init__(args)
            self.window: MainWindow | None = None
            self.pending: list[str] = []

        def event(self, e) -> bool:
            if e.type() == QEvent.Type.FileOpen and e.file():
                if self.window is None:
                    self.pending.append(e.file())
                else:
                    self.window.open_path(e.file())
                return True
            return super().event(e)

    argv = sys.argv if argv is None else argv
    app = AssetMgrApp(argv)
    app.setApplicationName("AssetMgr")
    app.setOrganizationName("AssetMgr")
    app.setApplicationVersion(__version__)
    icon = Path(__file__).resolve().parent / "resources" / "app-icon.png"
    if icon.is_file():
        app.setWindowIcon(QIcon(str(icon)))

    # macOS may add a "-psn_…" process argument when launched from Finder.
    files = [a for a in argv[1:] if not a.startswith("-psn")]
    path = files[0] if files else None
    if path is None and AppSettings.load().reopen_last_file:
        last = QSettings().value("last_file")
        if last and Path(str(last)).is_file():
            path = str(last)

    win = MainWindow(path)
    app.window = win
    for f in app.pending:
        win.open_path(f)
    win.show()

    if os.environ.get("ASSETMGR_SMOKE_TEST"):
        def done() -> None:
            from .build_info import build_hash
            msg = (f"AssetMgr {__version__} (build {build_hash()}) smoke test OK: "
                   f"{len(win.model.db.items)} items, {win.model.columnCount()} columns")
            if sys.stdout is not None:
                print(msg, flush=True)
            out = os.environ.get("ASSETMGR_SMOKE_TEST_OUT")
            if out:
                Path(out).write_text(msg + "\n", encoding="utf-8")
            win.setWindowModified(False)
            app.quit()
        QTimer.singleShot(1500, done)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
