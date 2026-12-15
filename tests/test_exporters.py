import csv
import datetime as dt

from openpyxl import load_workbook

from assetmgr.exporters import export_csv, export_xlsx
from assetmgr.model import Database


def make_db():
    db = Database()
    s = db.add_item(values={"description": "Server", "item_type": "Hardware"})
    db.add_item(s.uid, values={"description": "CPU, 16 core"})
    os_ = db.add_item(s.uid, values={"description": "OS"})
    db.add_item(os_.uid, values={"description": "License", "expiration": "2020-01-01"})
    db.add_item(values={"description": "Switch"})
    return db


def test_csv(tmp_path):
    path = tmp_path / "out.csv"
    assert export_csv(make_db(), path) == 5
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    assert rows[0][:4] == ["Level", "Parent UID", "Description", "UID"]
    assert [r[0] for r in rows[1:]] == ["0", "1", "1", "2", "0"]
    assert rows[2][2] == "CPU, 16 core"
    assert rows[2][1] == "AM-00001"


def test_xlsx(tmp_path):
    path = tmp_path / "out.xlsx"
    assert export_xlsx(make_db(), path) == 5
    ws = load_workbook(path).active
    assert ws.cell(1, 3).value == "Description"
    assert ws.max_row == 6
    assert ws.row_dimensions[3].outline_level == 1
    assert ws.row_dimensions[5].outline_level == 2
    exp_col = [c.value for c in ws[1]].index("Expiration") + 1
    v = ws.cell(5, exp_col).value
    assert isinstance(v, dt.datetime) and v.date() == dt.date(2020, 1, 1)
    assert ws.cell(5, exp_col).fill.fgColor.rgb.endswith("F8CBAD")


def test_visible_only(tmp_path):
    db = make_db()
    db.column("notes").visible = False
    path = tmp_path / "out.csv"
    export_csv(db, path, visible_only=True)
    header = path.read_text(encoding="utf-8-sig").splitlines()[0]
    assert "Notes" not in header


def test_xlsx_custom_colors(tmp_path):
    path = tmp_path / "out.xlsx"
    export_xlsx(make_db(), path, expired_color="#112233")
    ws = load_workbook(path).active
    exp_col = [c.value for c in ws[1]].index("Expiration") + 1
    assert ws.cell(5, exp_col).fill.fgColor.rgb.endswith("112233")


def test_xlsx_hidden_rows(tmp_path):
    db = make_db()
    os_uid = db.children(db.children(None)[0])[1]
    db.set_hidden([os_uid], True)
    path = tmp_path / "out.xlsx"
    assert export_xlsx(db, path) == 5  # hidden items are still exported
    ws = load_workbook(path).active
    assert ws.row_dimensions[4].hidden and ws.row_dimensions[5].hidden  # OS + its license
    assert not ws.row_dimensions[3].hidden
