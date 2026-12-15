"""Help → About: the git commit and version tag of the build."""

import os
import shutil
import subprocess

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from assetmgr import build_info

needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")


def _git(repo, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com",
                    "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false", *args],
                   cwd=repo, check=True, capture_output=True)


@needs_git
def test_git_info_hash_tag_and_dirty(tmp_path):
    assert build_info.git_info(tmp_path) is None               # not a checkout
    _git(tmp_path, "init", "-q")
    (tmp_path / "a.txt").write_text("1")
    _git(tmp_path, "add", "a.txt")
    _git(tmp_path, "commit", "-q", "-m", "one")
    commit, tag = build_info.git_info(tmp_path)
    assert len(commit) >= 7 and "-" not in commit and tag == ""
    _git(tmp_path, "tag", "v1.0")
    assert build_info.git_info(tmp_path) == (commit, "v1.0")
    (tmp_path / "new.txt").write_text("untracked files do not count")
    assert build_info.git_info(tmp_path)[0] == commit
    (tmp_path / "a.txt").write_text("2")                       # a tracked change
    assert build_info.git_info(tmp_path)[0] == commit + "-dirty"


def test_environment_wins_and_module_is_written(tmp_path, monkeypatch):
    monkeypatch.setenv("ASSETMGR_BUILD_HASH", "abc1234")
    monkeypatch.setenv("ASSETMGR_BUILD_TAG", "v2.0")
    build_info.build_info.cache_clear()
    try:
        assert build_info.build_info() == ("abc1234", "v2.0")
        out = tmp_path / "_build_info.py"
        assert build_info.write_module(out, tmp_path) == ("abc1234", "v2.0")
        ns: dict = {}
        exec(out.read_text(), ns)
        assert (ns["HASH"], ns["TAG"]) == ("abc1234", "v2.0")
    finally:
        build_info.build_info.cache_clear()


def test_no_source_gives_unknown(tmp_path, monkeypatch):
    monkeypatch.delenv("ASSETMGR_BUILD_HASH", raising=False)
    assert build_info.write_module(tmp_path / "b.py", tmp_path) == ("unknown", "")


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope,
                      str(tmp_path_factory.mktemp("about-settings")))
    return QApplication.instance() or QApplication([])


def test_dialog_shows_picture_link_and_build(app, monkeypatch):
    from assetmgr.ui.about_dialog import AboutDialog
    monkeypatch.setenv("ASSETMGR_BUILD_HASH", "abc1234")
    monkeypatch.setenv("ASSETMGR_BUILD_TAG", "")
    build_info.build_info.cache_clear()
    try:
        dlg = AboutDialog()
        assert dlg.avatar.pixmap() is not None and not dlg.avatar.pixmap().isNull()
        assert "github.com/briansays/assetmgr" in dlg.link.text()
        assert "Build:&nbsp;&nbsp;</td><td>abc1234" in dlg.info.text()
        dlg.copy()
        text = QApplication.clipboard().text()
        assert "https://github.com/briansays/assetmgr" in text and "Build: abc1234" in text
    finally:
        build_info.build_info.cache_clear()
