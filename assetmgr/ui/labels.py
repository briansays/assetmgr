"""Item labels with a QR code of the UID: layouts, drawing, and the Print Labels dialog.

A handheld scanner (or a phone) reads the QR code and types the UID. Typed into
the search box, followed by Enter, the UID selects the item (see
``MainWindow._search_entered``).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QMarginsF, QRectF, QSizeF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QImage,
    QPageLayout,
    QPageSize,
    QPainter,
    QPdfWriter,
    QPixmap,
)
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..model import UID_KEY, Database
from ..qrcode import encode

MAX_FIELDS = 3
QUIET = 2      # light modules around the QR code (the standard asks for 4; the label
               # edge and padding give the rest)


@dataclass(frozen=True)
class LabelLayout:
    name: str
    page_w: float          # all sizes in millimeters
    page_h: float
    label_w: float
    label_h: float
    cols: int = 1
    rows: int = 1
    left: float = 0.0      # page margin to the first label
    top: float = 0.0
    gap_x: float = 0.0     # space between labels
    gap_y: float = 0.0

    @property
    def per_page(self) -> int:
        return self.cols * self.rows

    def label_rect(self, n: int) -> QRectF:
        """Position ``n`` on its page (0 = top left, across, then down)."""
        n %= self.per_page
        r, c = divmod(n, self.cols)
        return QRectF(self.left + c * (self.label_w + self.gap_x),
                      self.top + r * (self.label_h + self.gap_y), self.label_w, self.label_h)


LAYOUTS = [
    LabelLayout("Label printer, 62 × 29 mm (one label per page)", 62, 29, 62, 29),
    LabelLayout("Label printer, 54 × 25 mm (one label per page)", 54, 25, 54, 25),
    LabelLayout("Letter sheet, 3 × 10, 66.7 × 25.4 mm (like Avery 5160)",
                215.9, 279.4, 66.675, 25.4, 3, 10, 4.76, 12.7, 3.175, 0),
    LabelLayout("A4 sheet, 3 × 7, 63.5 × 38.1 mm (like Avery L7160)",
                210, 297, 63.5, 38.1, 3, 7, 7.2, 15.15, 2.5, 0),
    LabelLayout("A4 sheet, 2 × 7, 99.1 × 38.1 mm (like Avery L7163)",
                210, 297, 99.1, 38.1, 2, 7, 4.65, 15.15, 2.5, 0),
]


def page_count(layout: LabelLayout, n_items: int, skip: int = 0) -> int:
    return max(1, -(-(n_items + skip) // layout.per_page)) if n_items else 0


def draw_label(p: QPainter, rect: QRectF, db: Database, uid: str, fields: list[str]) -> None:
    """Draw one label in ``rect`` (millimeter units): QR code left, text right."""
    pad = min(2.0, rect.height() * 0.07)
    inner = rect.adjusted(pad, pad, -pad, -pad)
    matrix = encode(uid)
    n = len(matrix) + 2 * QUIET
    side = min(inner.height(), inner.width() * 0.4)
    module = side / n
    p.save()
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("black"))
    x0, y0 = inner.left() + QUIET * module, inner.top() + (inner.height() - side) / 2 \
        + QUIET * module
    for y, row in enumerate(matrix):
        x = 0
        while x < len(row):        # one rectangle for each run of dark modules
            if row[x]:
                start = x
                while x < len(row) and row[x]:
                    x += 1
                # A little overlap stops thin light lines between modules.
                p.drawRect(QRectF(x0 + start * module, y0 + y * module,
                                  (x - start) * module + 0.01, module + 0.01))
            else:
                x += 1
    p.restore()

    item = db.items[uid]
    text = QRectF(inner.left() + side + pad, inner.top(),
                  inner.width() - side - pad, inner.height())
    lines: list[tuple[str, QFont]] = []
    base_mm = max(1.5, min(3.0, inner.height() / 7))   # text height
    pt = base_mm * 72 / 25.4

    def font(scale: float, bold: bool = False, mono: bool = False) -> QFont:
        f = QFont("Menlo, Consolas, DejaVu Sans Mono, monospace") if mono else QFont()
        if mono:
            f.setStyleHint(QFont.StyleHint.Monospace)
        f.setBold(bold)
        f.setPointSizeF(pt * scale)
        return f

    lines.append((uid, font(1.15, bold=True, mono=True)))
    desc = " ".join(str(item.values.get("description") or "").split())
    if desc:
        lines.append((desc, font(1.1, bold=True)))
        lines.append(("", font(1.1, bold=True)))   # a second line, if it wraps
    for key in fields:
        col = db.column(key)
        v = db.get_value(item, key) if col else None
        if col and v not in (None, ""):
            lines.append((f"{col.label}: {col.format(v).splitlines()[0]}", font(0.85)))

    # Fonts are sized for the device, so draw the text without the mm scale.
    k = p.device().logicalDpiY() / 25.4
    width = text.width() * k
    fitted: list[tuple[str, QFont, float]] = []
    room = text.height() * k + 0.5
    for i, (line, f) in enumerate(lines):
        fm = QFontMetricsF(f, p.device())
        if i == 2:                       # the description's second line
            first = fitted[-1][0] if len(fitted) == 2 else ""
            line = desc[len(first):].strip() if first and first != desc else ""
            if not line:
                continue
        elif i == 1:                     # the description: break it at a word
            line = _first_line(line, fm, width)
        if fm.height() > room:
            break
        room -= fm.height()
        fitted.append((fm.elidedText(line, Qt.TextElideMode.ElideRight, width), f,
                       fm.height()))
    p.save()
    p.resetTransform()
    p.setPen(QColor("black"))
    y = text.top() * k + (text.height() * k - sum(h for _s, _f, h in fitted)) / 2
    for line, f, h in fitted:
        p.setFont(f)
        p.drawText(QRectF(text.left() * k, y, width, h),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, line)
        y += h
    p.restore()


def _first_line(s: str, fm: QFontMetricsF, width: float) -> str:
    """The longest start of ``s`` that fits ``width`` and ends at a word break."""
    if fm.horizontalAdvance(s) <= width:
        return s
    words, line = s.split(" "), ""
    for w in words:
        trial = f"{line} {w}".strip()
        if fm.horizontalAdvance(trial) > width:
            break
        line = trial
    return line or s


def paint_pages(device, layout: LabelLayout, db: Database, uids: list[str],
                fields: list[str], skip: int = 0, new_page: Callable[[], bool] | None = None,
                outlines: bool = False) -> int:
    """Draw all labels on ``device`` (a QPdfWriter, QPrinter or QImage).

    ``new_page`` starts the next page (QPdfWriter.newPage); without it only the
    first page is drawn, which is enough for a preview. Returns the pages drawn.
    """
    p = QPainter(device)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
    scale = device.logicalDpiX() / 25.4
    p.scale(scale, scale)
    pages = 1
    for i, uid in enumerate(uids):
        pos = i + skip
        if pos and pos % layout.per_page == 0:
            if new_page is None:
                break
            new_page()
            pages += 1
        rect = layout.label_rect(pos)
        if outlines:
            p.save()
            p.setPen(QColor(180, 180, 180))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(rect)
            p.restore()
        draw_label(p, rect, db, uid, fields)
    if outlines and new_page is None:
        # Show the empty places on the preview too.
        p.save()
        p.setPen(QColor(220, 220, 220))
        for pos in list(range(skip)) + list(range(skip + len(uids), layout.per_page)):
            p.drawRect(layout.label_rect(pos))
        p.restore()
    p.end()
    return pages


def page_layout(layout: LabelLayout) -> QPageLayout:
    size = QPageSize(QSizeF(layout.page_w, layout.page_h), QPageSize.Unit.Millimeter,
                     "", QPageSize.SizeMatchPolicy.FuzzyMatch)
    orient = QPageLayout.Orientation.Landscape if layout.page_w > layout.page_h \
        else QPageLayout.Orientation.Portrait
    if orient is QPageLayout.Orientation.Landscape:
        size = QPageSize(QSizeF(layout.page_h, layout.page_w), QPageSize.Unit.Millimeter,
                         "", QPageSize.SizeMatchPolicy.FuzzyMatch)
    return QPageLayout(size, orient, QMarginsF(0, 0, 0, 0), QPageLayout.Unit.Millimeter)


def save_pdf(path: str | Path, layout: LabelLayout, db: Database, uids: list[str],
             fields: list[str], skip: int = 0) -> int:
    w = QPdfWriter(str(path))
    w.setResolution(600)
    w.setTitle("AssetMgr labels")
    w.setCreator("AssetMgr")
    w.setPageLayout(page_layout(layout))
    return paint_pages(w, layout, db, uids, fields, skip, w.newPage)


class LabelsDialog(QDialog):
    def __init__(self, db: Database, uids: list[str], parent: QWidget | None = None,
                 last_dir: str = "") -> None:
        super().__init__(parent)
        self.setWindowTitle("Print Labels")
        self.db = db
        self.uids = uids
        self.last_dir = last_dir

        self.layout_combo = QComboBox()
        for lay in LAYOUTS:
            self.layout_combo.addItem(lay.name)
        self.layout_combo.currentIndexChanged.connect(self._changed)
        self.skip = QSpinBox()
        self.skip.setToolTip("Leave this many labels empty at the start of the first sheet, "
                             "for a sheet that you used before")
        self.skip.valueChanged.connect(self._changed)
        self.fields = QListWidget()
        self.fields.setMaximumHeight(140)
        defaults = ("serial_number", "location")
        for col in db.columns:
            if col.key in (UID_KEY, "description") or col.multiline:
                continue
            it = QListWidgetItem(col.label)
            it.setData(Qt.ItemDataRole.UserRole, col.key)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked if col.key in defaults
                             else Qt.CheckState.Unchecked)
            self.fields.addItem(it)
        self.fields.itemChanged.connect(self._field_checked)

        form = QFormLayout()
        form.addRow("Labels:", self.layout_combo)
        form.addRow("Skip labels at the start:", self.skip)
        form.addRow(f"Also show (up to {MAX_FIELDS}):", self.fields)
        note = QLabel("Each label shows a QR code of the item's UID, the UID and the "
                      "description. To find an item, scan its label into the search box.")
        note.setWordWrap(True)

        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumSize(360, 360)
        self.preview.setStyleSheet("background: #888;")
        self.info = QLabel()

        self.btn_pdf = QPushButton("Save as PDF…")
        self.btn_pdf.clicked.connect(self.save_as_pdf)
        self.btn_print = QPushButton("Print…")
        self.btn_print.setDefault(True)
        self.btn_print.clicked.connect(self.print_labels)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.addButton(self.btn_pdf, QDialogButtonBox.ButtonRole.ActionRole)
        buttons.addButton(self.btn_print, QDialogButtonBox.ButtonRole.ActionRole)
        buttons.rejected.connect(self.reject)

        left = QVBoxLayout()
        left.addLayout(form)
        left.addWidget(note)
        left.addStretch(1)
        right = QVBoxLayout()
        right.addWidget(self.preview, 1)
        right.addWidget(self.info)
        body = QHBoxLayout()
        body.addLayout(left, 1)
        body.addLayout(right, 1)
        lay = QVBoxLayout(self)
        lay.addLayout(body)
        lay.addWidget(buttons)
        self._changed()

    def label_layout(self) -> LabelLayout:
        return LAYOUTS[self.layout_combo.currentIndex()]

    def field_keys(self) -> list[str]:
        return [self.fields.item(i).data(Qt.ItemDataRole.UserRole)
                for i in range(self.fields.count())
                if self.fields.item(i).checkState() == Qt.CheckState.Checked]

    def _field_checked(self, item: QListWidgetItem) -> None:
        if item.checkState() == Qt.CheckState.Checked and len(self.field_keys()) > MAX_FIELDS:
            self.fields.blockSignals(True)
            item.setCheckState(Qt.CheckState.Unchecked)
            self.fields.blockSignals(False)
            return
        self._changed()

    def _changed(self, *_args) -> None:
        lay = self.label_layout()
        self.skip.blockSignals(True)
        self.skip.setRange(0, lay.per_page - 1)
        self.skip.setEnabled(lay.per_page > 1)
        self.skip.blockSignals(False)
        self.render_preview()
        n = len(self.uids)
        pages = page_count(lay, n, self.skip.value())
        self.info.setText(f"{n} label{'s' if n != 1 else ''} on {pages} "
                          f"{'page' if pages == 1 else 'pages'}. The preview shows page 1.")

    def render_preview(self) -> QImage:
        lay = self.label_layout()
        dpi = 300
        img = QImage(round(lay.page_w / 25.4 * dpi), round(lay.page_h / 25.4 * dpi),
                     QImage.Format.Format_RGB32)
        img.setDotsPerMeterX(round(dpi / 0.0254))
        img.setDotsPerMeterY(round(dpi / 0.0254))
        img.fill(QColor("white"))
        paint_pages(img, lay, self.db, self.uids, self.field_keys(), self.skip.value(),
                    outlines=True)
        size = self.preview.size() * 0.95
        self.preview.setPixmap(QPixmap.fromImage(img).scaled(
            size, Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation))
        return img

    def save_as_pdf(self) -> None:
        start = str(Path(self.last_dir or Path.home()) / "labels.pdf")
        fn, _ = QFileDialog.getSaveFileName(self, "Save Labels as PDF", start, "PDF (*.pdf)")
        if not fn:
            return
        if not fn.lower().endswith(".pdf"):
            fn += ".pdf"
        try:
            save_pdf(fn, self.label_layout(), self.db, self.uids, self.field_keys(),
                     self.skip.value())
        except OSError as e:
            QMessageBox.critical(self, "Save Labels", f"Could not save the PDF:\n{e}")
            return
        self.saved_path = fn
        self.accept()

    def print_labels(self) -> None:
        from PySide6.QtPrintSupport import QPrintDialog, QPrinter

        lay = self.label_layout()
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setPageLayout(page_layout(lay))
        printer.setFullPage(True)
        dlg = QPrintDialog(printer, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        paint_pages(printer, lay, self.db, self.uids, self.field_keys(), self.skip.value(),
                    printer.newPage)
        self.accept()
