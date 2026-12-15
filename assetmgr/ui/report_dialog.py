"""Print a list of items, or save it as a PDF report."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from PySide6.QtCore import QLocale, QMarginsF, QRectF, QSizeF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QImage,
    QPageLayout,
    QPageSize,
    QPainter,
    QPdfWriter,
    QPixmap,
    QTextDocument,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..model import Database
from ..report import report_html

KEY_ROLE = Qt.ItemDataRole.UserRole
SHOWN, SELECTED, ALL = "shown", "selected", "all"
_SCOPES = [(SHOWN, "The items that the table shows"), (SELECTED, "The selected items"),
           (ALL, "All items, also hidden items")]
MARGIN_CM = 2.0  # QTextDocument.print_ puts this margin around the text


def default_page_size() -> QPageSize.PageSizeId:
    country = QLocale().territory()
    letter = {QLocale.Country.UnitedStates, QLocale.Country.Canada, QLocale.Country.Mexico,
              QLocale.Country.Philippines, QLocale.Country.Chile, QLocale.Country.Colombia}
    return QPageSize.PageSizeId.Letter if country in letter else QPageSize.PageSizeId.A4


def make_document(html: str, point_size: float) -> QTextDocument:
    doc = QTextDocument()
    font = QFont()
    font.setPointSizeF(point_size)
    doc.setDefaultFont(font)
    doc.setHtml(html)
    return doc


def render_page(doc: QTextDocument, layout: QPageLayout, page: int = 0,
                dpi: int = 110) -> tuple[QImage, int]:
    """Page ``page`` of ``doc`` as an image, laid out the same way as
    QTextDocument.print_ does it; and the number of pages."""
    full = layout.fullRectPixels(dpi)
    img = QImage(full.width(), full.height(), QImage.Format.Format_RGB32)
    img.setDotsPerMeterX(round(dpi / 0.0254))
    img.setDotsPerMeterY(round(dpi / 0.0254))
    img.fill(QColor("white"))
    clone = doc.clone()
    clone.documentLayout().setPaintDevice(img)
    fmt = clone.rootFrame().frameFormat()
    fmt.setMargin(MARGIN_CM / 2.54 * dpi)
    clone.rootFrame().setFrameFormat(fmt)
    size = QSizeF(full.size())
    clone.setPageSize(size)
    pages = clone.pageCount()
    page = max(0, min(page, pages - 1))
    p = QPainter(img)
    p.translate(0, -page * size.height())
    clone.drawContents(p, QRectF(0, page * size.height(), size.width(), size.height()))
    p.resetTransform()
    p.setPen(QColor("#555555"))
    margin = MARGIN_CM / 2.54 * dpi
    foot = QRectF(0, size.height() - margin, size.width() - margin, margin / 2)
    p.drawText(foot, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, str(page + 1))
    p.end()
    return img, pages


def page_layout(size: QPageSize.PageSizeId, landscape: bool) -> QPageLayout:
    orient = QPageLayout.Orientation.Landscape if landscape else QPageLayout.Orientation.Portrait
    return QPageLayout(QPageSize(size), orient, QMarginsF(0, 0, 0, 0))


def save_pdf(path: str | Path, doc: QTextDocument, layout: QPageLayout, title: str) -> None:
    w = QPdfWriter(str(path))
    w.setResolution(300)
    w.setTitle(title)
    w.setCreator("AssetMgr")
    w.setPageLayout(layout)
    doc.print_(w)


class ReportDialog(QDialog):
    """``entries(scope)`` gives the ``(uid, depth)`` rows to print for a scope;
    ``notes(scope)`` gives lines for under the title (e.g. the search text)."""

    def __init__(self, db: Database, entries: Callable[[str], list[tuple[str, int]]],
                 notes: Callable[[str], list[str]], title: str, has_selection: bool,
                 parent: QWidget | None = None, last_dir: str = "",
                 expired_color: str = "#f8cbad", expiring_color: str = "#ffe699",
                 warning_days: int = 30) -> None:
        super().__init__(parent)
        self.setWindowTitle("Print List")
        self.db = db
        self._entries = entries
        self._notes = notes
        self.last_dir = last_dir
        self.colors = (expired_color, expiring_color)
        self.warning_days = warning_days
        self.saved_path: str | None = None
        self.page = 0

        self.title = QLineEdit(title)
        self.title.textChanged.connect(self._changed)
        self.scope = QComboBox()
        for key, label in _SCOPES:
            self.scope.addItem(label, key)
        if not has_selection:
            self.scope.model().item(1).setEnabled(False)
        self.scope.currentIndexChanged.connect(self._changed)
        self.columns = QListWidget()
        self.columns.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.columns.setToolTip("Check the columns to print. Drag a column to move it.")
        for col in db.columns:
            it = QListWidgetItem(col.label)
            it.setData(KEY_ROLE, col.key)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked if col.visible else Qt.CheckState.Unchecked)
            self.columns.addItem(it)
        self.columns.itemChanged.connect(self._changed)
        self.columns.model().rowsMoved.connect(self._changed)
        self.paper = QComboBox()
        for name, pid in (("A4", QPageSize.PageSizeId.A4),
                          ("Letter", QPageSize.PageSizeId.Letter),
                          ("Legal", QPageSize.PageSizeId.Legal),
                          ("A3", QPageSize.PageSizeId.A3)):
            self.paper.addItem(name, pid)
        self.paper.setCurrentIndex(self.paper.findData(default_page_size()))
        self.paper.currentIndexChanged.connect(self._changed)
        self.orientation = QComboBox()
        self.orientation.addItems(["Portrait", "Landscape"])
        self.orientation.setCurrentIndex(1 if len(self.keys()) > 5 else 0)
        self.orientation.currentIndexChanged.connect(self._changed)
        self.text_size = QSpinBox()
        self.text_size.setRange(6, 14)
        self.text_size.setValue(8)
        self.text_size.setSuffix(" pt")
        self.text_size.valueChanged.connect(self._changed)

        form = QFormLayout()
        form.addRow("Title:", self.title)
        form.addRow("Items:", self.scope)
        form.addRow("Columns:", self.columns)
        form.addRow("Paper:", self.paper)
        form.addRow("Orientation:", self.orientation)
        form.addRow("Text size:", self.text_size)

        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumSize(420, 420)
        self.preview.setStyleSheet("background: #888;")
        self.info = QLabel()
        self.btn_prev = QPushButton("‹")
        self.btn_next = QPushButton("›")
        for b, step in ((self.btn_prev, -1), (self.btn_next, 1)):
            b.setFixedWidth(36)
            b.clicked.connect(lambda _=False, s=step: self._turn(s))
        self.btn_prev.setToolTip("Previous page")
        self.btn_next.setToolTip("Next page")
        nav = QHBoxLayout()
        nav.addWidget(self.info, 1)
        nav.addWidget(self.btn_prev)
        nav.addWidget(self.btn_next)

        self.btn_pdf = QPushButton("Save as PDF…")
        self.btn_pdf.clicked.connect(self.save_as_pdf)
        self.btn_print = QPushButton("Print…")
        self.btn_print.setDefault(True)
        self.btn_print.clicked.connect(self.print_report)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.addButton(self.btn_pdf, QDialogButtonBox.ButtonRole.ActionRole)
        buttons.addButton(self.btn_print, QDialogButtonBox.ButtonRole.ActionRole)
        buttons.rejected.connect(self.reject)

        right = QVBoxLayout()
        right.addWidget(self.preview, 1)
        right.addLayout(nav)
        body = QHBoxLayout()
        body.addLayout(form, 2)
        body.addLayout(right, 3)
        lay = QVBoxLayout(self)
        lay.addLayout(body)
        lay.addWidget(buttons)
        self.resize(980, 640)
        self._changed()

    # ---------------------------------------------------------------- options
    def keys(self) -> list[str]:
        return [self.columns.item(i).data(KEY_ROLE) for i in range(self.columns.count())
                if self.columns.item(i).checkState() == Qt.CheckState.Checked]

    def page_layout(self) -> QPageLayout:
        return page_layout(self.paper.currentData(), self.orientation.currentIndex() == 1)

    def html(self) -> str:
        scope = self.scope.currentData()
        return report_html(self.db, self._entries(scope), self.keys(),
                           self.title.text().strip() or "Items", self._notes(scope),
                           expired_color=self.colors[0], expiring_color=self.colors[1],
                           warning_days=self.warning_days)

    def document(self) -> QTextDocument:
        return make_document(self.html(), self.text_size.value())

    # ---------------------------------------------------------------- preview
    def _changed(self, *_args) -> None:
        self.page = 0
        self._doc = self.document()
        self.render_preview()

    def _turn(self, step: int) -> None:
        self.page += step
        self.render_preview()

    def render_preview(self) -> None:
        img, pages = render_page(self._doc, self.page_layout(), self.page)
        self.pages = pages
        self.page = max(0, min(self.page, pages - 1))
        size = self.preview.size() * 0.95
        self.preview.setPixmap(QPixmap.fromImage(img).scaled(
            size, Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation))
        n = len(self._entries(self.scope.currentData()))
        self.info.setText(f"{n} item{'s' if n != 1 else ''} on {pages} "
                          f"{'page' if pages == 1 else 'pages'}. "
                          f"The preview shows page {self.page + 1}.")
        self.btn_prev.setEnabled(self.page > 0)
        self.btn_next.setEnabled(self.page < pages - 1)
        ok = bool(self.keys())
        self.btn_pdf.setEnabled(ok)
        self.btn_print.setEnabled(ok)

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        if hasattr(self, "_doc"):
            self.render_preview()

    # ----------------------------------------------------------------- output
    def save_as_pdf(self) -> None:
        stem = "".join(ch if ch.isalnum() or ch in " -_." else "_"
                       for ch in self.title.text().strip()) or "items"
        start = str(Path(self.last_dir or Path.home()) / f"{stem}.pdf")
        fn, _ = QFileDialog.getSaveFileName(self, "Save List as PDF", start, "PDF (*.pdf)")
        if not fn:
            return
        if not fn.lower().endswith(".pdf"):
            fn += ".pdf"
        try:
            save_pdf(fn, self.document(), self.page_layout(), self.title.text())
        except OSError as e:
            QMessageBox.critical(self, "Save List", f"Could not save the PDF:\n{e}")
            return
        self.saved_path = fn
        self.accept()

    def print_report(self) -> None:
        from PySide6.QtPrintSupport import QPrintDialog, QPrinter

        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setPageLayout(self.page_layout())
        printer.setDocName(self.title.text())
        dlg = QPrintDialog(printer, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        self.document().print_(printer)
        self.accept()
