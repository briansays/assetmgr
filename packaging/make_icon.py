"""Render the AssetMgr app icon (Lucide "boxes" on a blue rounded square).

Writes:
  assetmgr/resources/app-icon.png   1024 px, used as the window icon
  packaging/AssetMgr.icns           macOS (needs `iconutil`, macOS only)
  packaging/AssetMgr.ico            Windows
  packaging/linux/assetmgr.png      Linux, 256 px (application menu and file icon)

Run:  python packaging/make_icon.py
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QLinearGradient, QPainter, QPainterPath
from PySide6.QtSvg import QSvgRenderer

ROOT = Path(__file__).resolve().parent.parent
SVG = ROOT / "assetmgr" / "resources" / "icons" / "boxes.svg"


def render(size: int) -> QImage:
    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    # macOS icon grid: the tile is ~80% of the canvas with a soft corner.
    m = size * 0.1
    tile = QRectF(m, m, size - 2 * m, size - 2 * m)
    path = QPainterPath()
    path.addRoundedRect(tile, tile.width() * 0.225, tile.width() * 0.225)
    grad = QLinearGradient(tile.topLeft(), tile.bottomLeft())
    grad.setColorAt(0, QColor("#3b82f6"))
    grad.setColorAt(1, QColor("#1d4ed8"))
    p.fillPath(path, grad)
    svg = SVG.read_text(encoding="utf-8").replace("currentColor", "#ffffff")
    if size <= 64:  # thicker strokes stay legible when small
        svg = svg.replace('stroke-width="2"', 'stroke-width="2.4"')
    g = tile.width() * 0.62
    QSvgRenderer(QByteArray(svg.encode())).render(
        p, QRectF(tile.center().x() - g / 2, tile.center().y() - g / 2, g, g))
    p.end()
    return img


def main() -> int:
    QGuiApplication(sys.argv)
    png = ROOT / "assetmgr" / "resources" / "app-icon.png"
    render(1024).save(str(png))
    print("wrote", png.relative_to(ROOT))

    linux = ROOT / "packaging" / "linux" / "assetmgr.png"
    linux.parent.mkdir(exist_ok=True)
    render(256).save(str(linux))
    print("wrote", linux.relative_to(ROOT))

    ico = ROOT / "packaging" / "AssetMgr.ico"
    if render(256).save(str(ico), "ICO"):
        print("wrote", ico.relative_to(ROOT))

    if shutil.which("iconutil"):
        with tempfile.TemporaryDirectory() as tmp:
            iconset = Path(tmp) / "AssetMgr.iconset"
            iconset.mkdir()
            for s in (16, 32, 128, 256, 512):
                render(s).save(str(iconset / f"icon_{s}x{s}.png"))
                render(s * 2).save(str(iconset / f"icon_{s}x{s}@2x.png"))
            icns = ROOT / "packaging" / "AssetMgr.icns"
            subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(icns)], check=True)
            print("wrote", icns.relative_to(ROOT))
    return 0


if __name__ == "__main__":
    sys.exit(main())
