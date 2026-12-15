import datetime as dt
import json
import os

import pytest

from assetmgr.model import (
    UID_KEY,
    ColumnDef,
    ColumnType,
    Database,
    DatabaseError,
    ExpiryStatus,
)


def make_db():
    db = Database()
    server = db.add_item(values={"description": "Server 01", "item_type": "Hardware"})
    cpu = db.add_item(server.uid, values={"description": "CPU", "vendor": "AMD"})
    db.add_item(server.uid, values={"description": "RAM 64GB"})
    os_ = db.add_item(server.uid, values={"description": "Ubuntu 24.04", "item_type": "Software"})
    lic = db.add_item(os_.uid, values={"description": "Pro subscription",
                                       "item_type": "License", "expiration": "2027-01-10"})
    db.add_item(values={"description": "Switch"})
    return db, server, cpu, os_, lic


def test_uids_are_sequential_and_unique():
    db, server, cpu, *_ = make_db()
    assert server.uid == "AM-00001"
    assert cpu.uid == "AM-00002"
    assert len(set(db.items)) == len(db.items) == 6


def test_tree_queries():
    db, server, cpu, os_, lic = make_db()
    assert db.child_count(None) == 2
    assert db.child_count(server.uid) == 3
    assert db.descendant_count(server.uid) == 4
    assert db.depth(lic.uid) == 2
    assert db.is_ancestor(server.uid, lic.uid)
    assert not db.is_ancestor(lic.uid, server.uid)
    order = [it.values["description"] for it, _ in db.walk()]
    assert order == ["Server 01", "CPU", "RAM 64GB", "Ubuntu 24.04", "Pro subscription", "Switch"]


def test_round_trip(tmp_path):
    db, server, *_ = make_db()
    db.add_column(ColumnDef("cores", "Cores", ColumnType.NUMBER))
    db.set_value(db.items["AM-00002"], "cores", "16")
    path = tmp_path / "x.amdb"
    db.save(path)
    raw = json.loads(path.read_text())
    assert raw["format"] == "assetmgr-db"
    assert all("parent" in r for r in raw["items"])  # flat list
    db2 = Database.load(path)
    assert db2.to_dict() == db.to_dict()
    assert db2.items["AM-00002"].values["cores"] == 16
    assert db2.add_item().uid == "AM-00007"


def test_load_tolerates_out_of_order_and_orphans():
    data = Database().to_dict()
    data["items"] = [
        {"uid": "c", "parent": "p", "values": {}},
        {"uid": "p", "parent": None, "values": {}},
        {"uid": "o", "parent": "missing", "values": {}},
    ]
    db = Database.from_dict(data)
    assert db.items["c"].parent == "p"
    assert db.items["o"].parent is None


def test_move_and_guard():
    db, server, cpu, os_, lic = make_db()
    db.move_item(lic.uid, None, 0)
    assert db.children(None)[0] == lic.uid
    assert db.child_count(os_.uid) == 0
    with pytest.raises(DatabaseError):
        db.move_item(server.uid, cpu.uid, 0)


def test_remove_cascades():
    db, server, *_ = make_db()
    removed = db.remove_item(server.uid)
    assert len(removed) == 5
    assert len(db.items) == 1


def test_duplicate_copies_subtree():
    db, server, *_ = make_db()
    new = db.duplicate_item(server.uid)
    assert db.children(None)[1] == new.uid
    assert db.descendant_count(new.uid) == 4
    assert new.values == server.values and new.values is not server.values


def test_coercion():
    num = ColumnDef("n", "N", ColumnType.NUMBER)
    assert num.coerce("3") == 3 and num.coerce("2.5") == 2.5 and num.coerce("") is None
    with pytest.raises(ValueError):
        num.coerce("abc")
    d = ColumnDef("d", "D", ColumnType.DATE)
    assert d.coerce(dt.date(2026, 1, 2)) == "2026-01-02"
    with pytest.raises(ValueError):
        d.coerce("02/01/2026")
    b = ColumnDef("b", "B", ColumnType.BOOL)
    assert b.coerce("yes") is True and b.coerce(False) is False


def test_uid_is_read_only():
    db, server, *_ = make_db()
    with pytest.raises(DatabaseError):
        db.set_value(server, UID_KEY, "X")
    assert db.get_value(server, UID_KEY) == server.uid


def test_expiry():
    db, server, cpu, os_, lic = make_db()
    today = dt.date(2026, 12, 14)
    assert db.expiry_status(lic, today) is ExpiryStatus.SOON
    assert db.expiry_status(lic, dt.date(2027, 2, 1)) is ExpiryStatus.EXPIRED
    assert db.expiry_status(lic, dt.date(2026, 1, 1)) is None
    assert db.expiry_status(cpu, today) is None
    assert db.expiry_summary(today) == (0, 1)


def test_set_columns_drops_removed_and_converts_types():
    db, server, cpu, *_ = make_db()
    db.add_column(ColumnDef("ram", "RAM", ColumnType.TEXT))
    db.set_value(cpu, "ram", "64")
    cols = [c for c in db.columns if c.key != "vendor"]
    for c in cols:
        if c.key == "ram":
            c.type = ColumnType.NUMBER
    db.set_columns(cols)
    assert "vendor" not in cpu.values
    assert cpu.values["ram"] == 64
    with pytest.raises(DatabaseError):
        db.set_columns([c for c in db.columns if c.key != UID_KEY])


def test_column_export_import(tmp_path):
    a = Database()
    a.add_column(ColumnDef("ip", "IP Address"))
    a.column("status").choices = ["Up", "Down"]
    path = tmp_path / "cols.amcols"
    a.export_columns(path)

    b = Database()
    added, updated = b.import_columns(path)
    assert added == 1 and updated == len(Database().columns)
    assert b.column("ip").label == "IP Address"
    assert b.column("status").choices == ["Up", "Down"]


def test_unique_column_key():
    db = Database()
    assert db.unique_column_key("Vendor") == "vendor_2"
    assert db.unique_column_key("MAC Address!") == "mac_address"


def test_hidden_flag_round_trip(tmp_path):
    db, server, cpu, os_, lic = make_db()
    assert db.set_hidden([os_.uid, cpu.uid], True) == [os_.uid, cpu.uid]
    assert db.set_hidden([os_.uid], True) == []  # already hidden
    assert db.is_effectively_hidden(lic.uid)  # via hidden parent
    assert not db.is_effectively_hidden(server.uid)
    assert db.hidden_uids() == [cpu.uid, os_.uid]
    path = tmp_path / "h.amdb"
    db.save(path)
    db2 = Database.load(path)
    assert db2.items[os_.uid].hidden and not db2.items[lic.uid].hidden
    assert db2.duplicate_item(cpu.uid).hidden


def test_column_type_is_always_enum():
    c = ColumnDef("x", "X", "date")
    assert c.type is ColumnType.DATE
    c.type = "choice"
    assert c.type is ColumnType.CHOICE
    with pytest.raises(ValueError):
        c.type = "bogus"


def test_linked_paths_follow_a_moved_folder(tmp_path):
    import shutil
    from assetmgr.model import Attachment
    proj = tmp_path / "proj"
    (proj / "configs").mkdir(parents=True)
    (proj / "configs" / "sw1.cfg").write_bytes(b"one")
    outside = tmp_path / "shared" / "policy.txt"
    outside.parent.mkdir()
    outside.write_bytes(b"policy")
    db = Database()
    u = db.add_item(values={"description": "sw1"}).uid
    db.add_attachment(u, Attachment.from_file(proj / "configs" / "sw1.cfg", link=True))
    db.add_attachment(u, Attachment.from_file(outside, link=True))
    db.save(proj / "lab.amdb")
    raw = (proj / "lab.amdb").read_text()
    assert '"link_rel": "configs/sw1.cfg"' in raw and '"link_rel": "../shared/policy.txt"' in raw

    # 1. The folder moves with its files: the relative path finds them.
    moved = tmp_path / "elsewhere" / "proj2"
    moved.parent.mkdir()
    shutil.move(str(proj), str(moved))
    atts = Database.load(moved / "lab.amdb").items[u].attachments
    assert atts[0].link == str((moved / "configs" / "sw1.cfg").resolve()) and atts[0].read() == b"one"
    # ../shared is not there relative to the new place: the absolute path still works.
    assert atts[1].link == str(outside.resolve()) and atts[1].read() == b"policy"

    # 2. Saving again stores the new absolute and relative paths.
    db2 = Database.load(moved / "lab.amdb")
    db2.save(moved / "lab.amdb")
    raw = (moved / "lab.amdb").read_text()
    assert '"link_rel": "configs/sw1.cfg"' in raw
    assert str((moved / "configs" / "sw1.cfg").resolve()).replace("\\", "\\\\") in raw

    # 3. The database moves on its own: the relative path finds nothing,
    #    so the absolute path is used.
    lone = tmp_path / "lone"
    lone.mkdir()
    shutil.copy(moved / "lab.amdb", lone / "lab.amdb")
    a = Database.load(lone / "lab.amdb").items[u].attachments[0]
    assert a.link == str((moved / "configs" / "sw1.cfg").resolve()) and a.read() == b"one"


def test_both_paths_missing_keeps_the_absolute_path(tmp_path):
    from assetmgr.model import Attachment
    f = tmp_path / "gone.txt"
    f.write_bytes(b"x")
    db = Database()
    u = db.add_item().uid
    db.add_attachment(u, Attachment.from_file(f, link=True))
    db.save(tmp_path / "d.amdb")
    f.unlink()
    a = Database.load(tmp_path / "d.amdb").items[u].attachments[0]
    assert a.link == str(f.resolve()) and not a.exists  # shown as "(missing)" with that path


@pytest.mark.skipif(os.name == "nt", reason="POSIX permissions")
def test_save_keeps_file_permissions(tmp_path):
    path = tmp_path / "db.amdb"
    db = Database()
    db.save(path)
    mask = os.umask(0)
    os.umask(mask)
    assert (path.stat().st_mode & 0o777) == 0o666 & ~mask   # new file: normal default
    os.chmod(path, 0o640)
    db.add_item(values={"description": "x"})
    db.save(path)
    assert (path.stat().st_mode & 0o777) == 0o640           # existing file: kept


def test_find_duplicates():
    from assetmgr.model import find_duplicates
    db = Database()
    a = db.add_item(values={"description": "a", "serial_number": "SN-1", "vendor": "Dell"}).uid
    b = db.add_item(a, values={"description": "b", "serial_number": " sn-1 ", "vendor": "dell"}).uid
    c = db.add_item(values={"description": "c", "serial_number": "SN-1", "vendor": "HPE"}).uid
    d = db.add_item(values={"description": "d", "serial_number": "SN 2"}).uid
    e = db.add_item(values={"description": "e", "serial_number": "sn  2"}).uid
    db.add_item(values={"description": "f"})                       # empty: never matches
    db.add_item(values={"description": "g"})
    assert find_duplicates(db, ["serial_number"]) == [[a, b, c], [d, e]]
    assert find_duplicates(db, ["serial_number", "vendor"]) == [[a, b]]  # d, e: no vendor
    assert find_duplicates(db, ["uid"]) == []
    assert find_duplicates(db, ["nope"]) == [] and find_duplicates(db, []) == []
