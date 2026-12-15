"""Backups on save, and restoring one."""

import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QDialog

from assetmgr.model import Database, backup_dir, backup_time, list_backups, make_backup


def _save(db, path, desc, mtime):
    db.items[next(iter(db.items))].values["description"] = desc
    db.save(path)
    os.utime(path, (mtime, mtime))


def test_backups_are_made_named_by_save_time_and_pruned(tmp_path):
    path = tmp_path / "lab.amdb"
    assert make_backup(path, 5) is None                     # no file yet
    db = Database()
    db.add_item(values={"description": "v0"})
    t = time.mktime((2026, 12, 1, 9, 0, 0, 0, 0, -1))
    _save(db, path, "v0", t)
    for i in range(1, 8):
        b = make_backup(path, 3)
        assert b is not None and b.read_bytes() == path.read_bytes()
        assert os.stat(b).st_mtime == os.stat(path).st_mtime
        _save(db, path, f"v{i}", t + 60 * i)
    assert make_backup(path, 3).name == "lab 2026-12-01 09-07-00.amdb"
    assert make_backup(path, 3) is None                    # unchanged: no new copy
    names = [p.name for p in list_backups(path)]
    assert names == ["lab 2026-12-01 09-07-00.amdb", "lab 2026-12-01 09-06-00.amdb",
                     "lab 2026-12-01 09-05-00.amdb"]       # newest 3 only
    assert backup_dir(path) == tmp_path / "lab backups"
    assert backup_time(list_backups(path)[0]).minute == 7
    assert make_backup(path, 0) is None                    # off


def test_same_save_time_gets_a_second_name(tmp_path):
    path = tmp_path / "x.amdb"
    db = Database()
    db.add_item(values={"description": "a"})
    _save(db, path, "a", 1_800_000_000)
    first = make_backup(path, 10)
    _save(db, path, "b", 1_800_000_000)
    second = make_backup(path, 10)
    assert second.name == first.stem + "_2.amdb"
    assert list_backups(path)[0] == second                 # the newest first


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope,
                      str(tmp_path_factory.mktemp("bk-settings")))
    a = QApplication.instance() or QApplication([])
    a.setOrganizationName("AssetMgrTest")
    a.setApplicationName("AssetMgrTest")
    return a


def test_save_makes_a_backup_and_restore_brings_it_back(app, tmp_path, monkeypatch):
    from assetmgr.ui import backups_dialog
    from assetmgr.ui.main_window import MainWindow
    path = tmp_path / "lab.amdb"
    db = Database()
    uid = db.add_item(values={"description": "first"}).uid
    db.save(path)
    os.utime(path, (1_800_000_000, 1_800_000_000))
    w = MainWindow(str(path))
    w.theme.apply_settings(w.theme.settings.copy(backups_keep=10))
    w._do("e", lambda: w.model.set_value(uid, "description", "second"))
    assert w.save()
    backups = list_backups(path)
    assert len(backups) == 1 and Database.load(backups[0]).items[uid].values["description"] \
        == "first"
    assert Database.load(path).items[uid].values["description"] == "second"

    def fake_exec(dlg):
        assert dlg.list.topLevelItemCount() == 1 and dlg.list.topLevelItem(0).text(1) == "1"
        dlg.btn_restore.click()
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(backups_dialog.BackupsDialog, "exec", fake_exec)
    w.restore_backup()
    assert w.model.db.items[uid].values["description"] == "first"
    assert w.isWindowModified()
    assert Database.load(path).items[uid].values["description"] == "second"  # not saved yet
    w.setWindowModified(False)
    w.close()
