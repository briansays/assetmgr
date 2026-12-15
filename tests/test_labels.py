"""QR code encoder, label layouts and printing to PDF, and finding an item by a scan."""

import hashlib
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QMessageBox

from assetmgr.model import Database
from assetmgr.qrcode import encode


def fingerprint(m):
    return hashlib.sha256("".join("1" if d else "0" for r in m for d in r).encode()).hexdigest()[:16]


# These codes were read back correctly by the macOS QR code reader (CoreImage)
# when the encoder was written. The fingerprints keep the output the same.
@pytest.mark.parametrize("text,version,digest", [
    ("AM-00001", 1, "ee982c372cf4dbc8"),
    ("Größe – 東京 ✓", 2, "8fea805b85af789a"),
    ("x" * 120, 7, "41c119024543b539"),       # has version information
    ("Q" * 1000, 26, "104004adcbfef1ce"),     # many blocks of two lengths
])
def test_qr_output_matches_codes_a_reader_decoded(text, version, digest):
    m = encode(text)
    assert len(m) == 17 + 4 * version and all(len(r) == len(m) for r in m)
    assert fingerprint(m) == digest


def test_qr_structure():
    m = encode("AM-12345")
    n = len(m)
    finder = [[max(abs(x - 3), abs(y - 3)) not in (2, 4) for x in range(7)] for y in range(7)]
    for ox, oy in ((0, 0), (n - 7, 0), (0, n - 7)):
        assert [row[ox:ox + 7] for row in m[oy:oy + 7]] == finder
    assert [m[6][x] for x in range(8, n - 8)] == [x % 2 == 0 for x in range(8, n - 8)]
    assert m[n - 8][8]                            # the dark module
    assert len(encode("z" * 2331)) == 177         # version 40, the largest
    with pytest.raises(ValueError):
        encode("z" * 2332)


# ------------------------------------------------------------------ labels
@pytest.fixture(scope="module")
def app(tmp_path_factory):
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope,
                      str(tmp_path_factory.mktemp("lbl-settings")))
    a = QApplication.instance() or QApplication([])
    a.setOrganizationName("AssetMgrTest")
    a.setApplicationName("AssetMgrTest")
    return a


def _db(n):
    db = Database()
    for i in range(n):
        db.add_item(values={"description": f"Item {i} with a rather long description",
                            "serial_number": f"SN-{i:04}"})
    return db


def test_layout_positions_and_page_count():
    from assetmgr.ui.labels import LAYOUTS, page_count
    sheet = LAYOUTS[2]                       # Letter, 3 x 10
    assert sheet.per_page == 30
    r = sheet.label_rect(4)                  # row 1, column 1
    assert (round(r.x(), 3), round(r.y(), 3)) == (round(4.76 + 66.675 + 3.175, 3), round(12.7 + 25.4, 3))
    assert sheet.label_rect(30) == sheet.label_rect(0)
    right = sheet.label_rect(29)
    assert right.right() <= sheet.page_w and right.bottom() <= sheet.page_h + 0.01
    assert page_count(sheet, 30) == 1 and page_count(sheet, 30, skip=1) == 2
    assert page_count(LAYOUTS[0], 3) == 3 and page_count(sheet, 0) == 0
    for lay in LAYOUTS:                      # every label is on its page
        last = lay.label_rect(lay.per_page - 1)
        assert last.right() <= lay.page_w + 0.01 and last.bottom() <= lay.page_h + 0.01


def test_save_pdf_writes_one_page_per_sheet(app, tmp_path):
    from assetmgr.ui.labels import LAYOUTS, save_pdf
    db = _db(31)
    uids = list(db.items)
    assert save_pdf(tmp_path / "a.pdf", LAYOUTS[2], db, uids, ["serial_number"]) == 2
    assert save_pdf(tmp_path / "b.pdf", LAYOUTS[2], db, uids[:30], [], skip=0) == 1
    assert save_pdf(tmp_path / "c.pdf", LAYOUTS[0], db, uids[:3], []) == 3
    data = (tmp_path / "a.pdf").read_bytes()
    assert data.startswith(b"%PDF") and data.count(b"/Type /Page\n") + \
        data.count(b"/Type /Page ") + data.count(b"/Type /Page>") >= 2


def test_dialog_preview_and_options(app, tmp_path, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QFileDialog
    from assetmgr.ui.labels import MAX_FIELDS, LabelsDialog
    db = _db(5)
    d = LabelsDialog(db, list(db.items))
    assert d.field_keys() == ["serial_number", "location"]
    for i in range(d.fields.count()):        # no more than MAX_FIELDS can be checked
        d.fields.item(i).setCheckState(Qt.CheckState.Checked)
    assert len(d.field_keys()) == MAX_FIELDS
    d.layout_combo.setCurrentIndex(2)
    d.skip.setValue(28)
    assert d.info.text() == "5 labels on 2 pages. The preview shows page 1."
    img = d.render_preview()
    assert img.width() > 2000 and not img.isNull()
    d.layout_combo.setCurrentIndex(0)        # one label per page: nothing to skip
    assert d.skip.value() == 0 and not d.skip.isEnabled()
    out = tmp_path / "labels"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(out), ""))
    d.save_as_pdf()
    assert d.saved_path.endswith("labels.pdf") and (tmp_path / "labels.pdf").exists()


# ------------------------------------------------- find an item by a scan
def test_scanned_uid_in_the_search_box_selects_the_item(app, monkeypatch):
    from assetmgr.ui.main_window import MainWindow
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    db = Database()
    rack = db.add_item(values={"description": "Rack"}).uid
    node = db.add_item(rack, values={"description": "node"}).uid
    db.items[node].hidden = True
    db.add_item(values={"description": "AM-00002 spare"})
    w = MainWindow()
    w.model.set_database(db)
    w.a_show_hidden.setChecked(False)
    w._show_hidden_toggled()
    w.search.setText(" am-00002 ")           # scanners type, then press Enter
    w.search.returnPressed.emit()
    assert w._current_uid() == node and w.search.text() == ""
    assert w.a_show_hidden.isChecked()       # it was hidden
    assert "Found AM-00002: node" in w.statusBar().currentMessage()
    w.search.setText("spare")                # not a UID: an ordinary search
    w.search.returnPressed.emit()
    assert w.search.text() == "spare"
    w.setWindowModified(False)
    w.close()
