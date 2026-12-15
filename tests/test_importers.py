import datetime as dt

import pytest

from assetmgr.exporters import export_csv, export_xlsx
from assetmgr.importers import (
    ImportError_,
    Target,
    build_plan,
    detect_type,
    import_into,
    read_table,
    suggest_mapping,
)
from assetmgr.model import Attachment, ColumnDef, ColumnType, Database


def sample():
    db = Database()
    db.add_column(ColumnDef("cost", "Cost", ColumnType.NUMBER))
    s = db.add_item(values={"description": "Server", "cost": 1234.5, "status": "Active"})
    db.add_item(s.uid, values={"description": "CPU", "vendor": "AMD"})
    os_ = db.add_item(s.uid, values={"description": "OS", "notes": "line 1\nline 2"})
    db.add_item(os_.uid, values={"description": "License", "expiration": "2027-01-10"})
    db.add_item(values={"description": "Switch, 48-port"})
    db.items[s.uid].attachments.append(Attachment("cfg.txt", b"x"))
    return db


def tree(db):
    return [(depth, it.values) for it, depth in db.walk()]


@pytest.mark.parametrize("exporter,suffix", [(export_csv, ".csv"), (export_xlsx, ".xlsx")])
def test_export_then_import_round_trips(tmp_path, exporter, suffix):
    src = sample()
    path = tmp_path / f"out{suffix}"
    exporter(src, path)

    dst = Database()  # no Cost column yet -> it is created as a number column
    plan = import_into(dst, path)
    assert plan.hierarchy == "parent"
    assert [c.label for c in plan.new_columns] == ["Cost"]
    assert dst.column("cost").type is ColumnType.NUMBER
    assert tree(dst) == tree(src)
    assert set(dst.items) == set(src.items)  # UIDs kept in an empty database
    assert not plan.warnings


def test_import_into_same_db_gets_new_uids_but_same_shape(tmp_path):
    db = sample()
    path = tmp_path / "out.csv"
    export_csv(db, path)
    before = len(db.items)
    plan = import_into(db, path)
    assert len(db.items) == before * 2
    assert all(r.uid is None for r in plan.rows)  # all UIDs were taken
    top = db.children(None)
    assert [db.items[u].values["description"] for u in top] == \
        ["Server", "Switch, 48-port", "Server", "Switch, 48-port"]
    assert db.descendant_count(top[2]) == 3


def test_plain_spreadsheet_with_level_column(tmp_path):
    path = tmp_path / "plain.csv"
    path.write_text("Level;Name;Serial Number;Purchased;Price\n"
                    "0;Rack;R1;2024-05-01;1,200.50\n"
                    "1;Server;S1;2024-05-02;9000\n"
                    "3;Disk;D1;;12\n"           # skips a level
                    "0;Spare;;;\n"
                    ";;;;\n", encoding="utf-8")
    db = Database()
    table = read_table(path)
    assert table.headers == ["Level", "Name", "Serial Number", "Purchased", "Price"]
    mapping = suggest_mapping(db, table)
    assert [m.target for m in mapping] == [Target.LEVEL, Target.COLUMN, Target.COLUMN,
                                           Target.NEW, Target.NEW]
    assert mapping[1].key == "description"  # "Name" is a known synonym
    assert mapping[3].new_type is ColumnType.DATE and mapping[4].new_type is ColumnType.NUMBER
    plan = build_plan(db, table, mapping)
    assert plan.hierarchy == "level" and len(plan.rows) == 4
    assert any("skips a level" in w for w in plan.warnings)
    assert plan.rows[0].values == {"description": "Rack", "serial_number": "R1",
                                   "purchased": "2024-05-01", "price": 1200.5}
    assert [r.parent_key for r in plan.rows] == [None, 1, 2, None]


def test_bad_values_are_reported_not_fatal(tmp_path):
    path = tmp_path / "bad.csv"
    path.write_text("Description,Expiration\nA,next week\nB,2027-02-03\n", encoding="utf-8")
    db = Database()
    plan = import_into(db, path)
    assert len(db.items) == 2
    assert "next week" in plan.warnings[0]
    assert [it.values.get("expiration") for it, _ in db.walk()] == [None, "2027-02-03"]


def test_excel_native_types(tmp_path):
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.append(["Description", "Bought", "Qty", "Code"])
    ws.append(["Thing", dt.datetime(2025, 3, 4), 3, 7.0])
    ws2 = wb.create_sheet("Other")
    ws2.append(["X"])
    path = tmp_path / "t.xlsx"
    wb.save(path)
    t = read_table(path)
    assert t.sheets == ["Sheet", "Other"]
    db = Database()
    db.add_column(ColumnDef("code", "Code"))  # text column receiving a number
    import_into(db, path)
    item = next(iter(db.items.values()))
    assert item.values == {"description": "Thing", "bought": "2025-03-04", "qty": 3, "code": "7"}
    assert read_table(path, sheet="Other").headers == ["X"]


def test_detect_type_and_errors(tmp_path):
    assert detect_type(["1", "2.5", " 3 "])[0] is ColumnType.NUMBER
    assert detect_type(["2024-01-01", None])[0] is ColumnType.DATE
    assert detect_type(["a\nb"]) == (ColumnType.TEXT, True)
    empty = tmp_path / "e.csv"
    empty.write_text("\n\n", encoding="utf-8")
    with pytest.raises(ImportError_):
        read_table(empty)


def test_common_header_synonyms(tmp_path):
    path = tmp_path / "s.csv"
    path.write_text("Asset Name,Manufacturer,S/N,Comments,Expires,Color\nA,B,C,D,2027-01-01,red\n")
    db = Database()
    m = suggest_mapping(db, read_table(path))
    assert [(x.target, x.key) for x in m[:5]] == [
        (Target.COLUMN, "description"), (Target.COLUMN, "vendor"),
        (Target.COLUMN, "serial_number"), (Target.COLUMN, "notes"),
        (Target.COLUMN, "expiration")]
    assert m[5].target is Target.NEW
