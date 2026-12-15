"""Help → About AssetMgr: the author's picture, the GitHub path and the build."""

from __future__ import annotations

import platform
from pathlib import Path

from PySide6 import __version__ as PYSIDE_VERSION
from PySide6.QtCore import QRectF, QSize, QSysInfo, Qt, qVersion
from PySide6.QtGui import QGuiApplication, QPainter, QPainterPath, QPalette, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from ..build_info import GITHUB_URL, build_hash, version_tag

AVATAR = Path(__file__).resolve().parent.parent / "resources" / "github-avatar.png"


def rounded_pixmap(path: Path, side: int, dpr: float) -> QPixmap | None:
    """The picture at ``path``, ``side`` pixels square, with rounded corners."""
    src = QPixmap(str(path))
    if src.isNull():
        return None
    px = round(side * dpr)
    out = QPixmap(px, px)
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    clip = QPainterPath()
    clip.addRoundedRect(QRectF(0, 0, px, px), px * 0.2, px * 0.2)
    p.setClipPath(clip)
    p.drawPixmap(out.rect(), src)
    p.end()
    out.setDevicePixelRatio(dpr)
    return out


def about_lines() -> list[tuple[str, str]]:
    """The build and the libraries, as (name, value) lines."""
    try:
        import openpyxl
        openpyxl_version = openpyxl.__version__
    except ImportError:
        openpyxl_version = "not installed"
    return [
        ("Version", __version__ + (f" ({version_tag()})" if version_tag() else "")),
        ("Build", build_hash()),
        ("System", f"{QSysInfo.prettyProductName()} ({QSysInfo.currentCpuArchitecture()})"),
        ("Python", platform.python_version()),
        ("Qt", f"{qVersion()}, PySide6 {PYSIDE_VERSION}"),
        ("openpyxl", openpyxl_version),
    ]


class AboutDialog(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("About AssetMgr")

        title = QLabel("AssetMgr - configuration item manager")
        f = title.font()
        f.setPointSizeF(f.pointSizeF() * 1.25)
        f.setBold(True)
        title.setFont(f)
        repo = GITHUB_URL.removeprefix("https://")
        grey = self.palette().color(QPalette.ColorRole.PlaceholderText).name()
        self.link = QLabel(f"<a href='{GITHUB_URL}' style='color: {grey}; "
                           f"text-decoration: none'>{repo}</a>")
        self.link.setOpenExternalLinks(True)
        self.link.setToolTip(GITHUB_URL)
        names = QVBoxLayout()
        names.setSpacing(2)
        names.addStretch(1)
        names.addWidget(title)
        names.addWidget(self.link)
        names.addStretch(1)

        head = QHBoxLayout()
        side = round(self.fontMetrics().lineSpacing() * 4)
        self.avatar = QLabel()
        pix = rounded_pixmap(AVATAR, side, self.devicePixelRatioF())
        if pix is not None:  # without the file the window just has no picture
            self.avatar.setPixmap(pix)
            self.avatar.setFixedSize(QSize(side, side))
            head.addWidget(self.avatar)
            head.addSpacing(self.fontMetrics().averageCharWidth() * 2)
        head.addLayout(names, 1)

        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        line.setFrameShadow(QFrame.Shadow.Sunken)

        rows = "".join(f"<tr><td>{k}:&nbsp;&nbsp;</td><td>{v}</td></tr>"
                       for k, v in about_lines())
        self.info = QLabel(f"<table cellspacing='0' cellpadding='1'>{rows}</table>")
        self.info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        credits = QLabel("Icons: <a href='https://lucide.dev'>Lucide</a> (ISC license).")
        credits.setOpenExternalLinks(True)

        btn_copy = QPushButton("Copy")
        btn_copy.setToolTip("Copy the version information, for example for a bug report")
        btn_copy.clicked.connect(self.copy)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.addButton(btn_copy, QDialogButtonBox.ButtonRole.ActionRole)
        buttons.rejected.connect(self.reject)

        lay = QVBoxLayout(self)
        lay.addLayout(head)
        lay.addWidget(line)
        lay.addWidget(self.info)
        lay.addWidget(credits)
        lay.addWidget(buttons)
        lay.setSizeConstraint(QVBoxLayout.SizeConstraint.SetFixedSize)

    @staticmethod
    def text() -> str:
        return "\n".join(["AssetMgr", GITHUB_URL] + [f"{k}: {v}" for k, v in about_lines()])

    def copy(self) -> None:
        QGuiApplication.clipboard().setText(self.text())
