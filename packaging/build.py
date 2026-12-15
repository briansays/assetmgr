"""Build a standalone AssetMgr app with PyInstaller, then smoke-test it.

Run it on the operating system you are building for (PyInstaller does not
cross-compile):

    python packaging/build.py              macOS: dist/AssetMgr.app
                                           Windows: dist/AssetMgr/AssetMgr.exe
                                           Linux: dist/AssetMgr/AssetMgr
    python packaging/build.py --onefile    Windows/Linux: one file, dist/AssetMgr(.exe)
    python packaging/build.py --package    also make a file to hand out:
                                           macOS: dist/AssetMgr-<version>.dmg
                                           Windows: dist/AssetMgr-<version>-windows-<arch>.zip
                                           Linux: dist/AssetMgr-<version>-linux-<arch>.tar.gz
                                           (with --onefile, the name ends in -onefile)

Needs the build extra:  pip install -e '.[build]'
"""

from __future__ import annotations

import argparse
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from assetmgr import __version__  # noqa: E402

MAC, WINDOWS = sys.platform == "darwin", sys.platform == "win32"
DIST, WORK = ROOT / "dist", ROOT / "build"
LINUX_FILES = ROOT / "packaging" / "linux"


def run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    print("$", " ".join(cmd), flush=True)
    return subprocess.run(cmd, check=True, **kw)


def arch() -> str:
    m = platform.machine().lower()
    return {"amd64": "x64", "x86_64": "x64", "aarch64": "arm64"}.get(m, m)


def ensure_icons() -> None:
    needed = [ROOT / "assetmgr" / "resources" / "app-icon.png"]
    needed.append(ROOT / "packaging" / ("AssetMgr.icns" if MAC else "AssetMgr.ico"))
    if not (MAC or WINDOWS):
        needed.append(LINUX_FILES / "assetmgr.png")
    if not all(p.exists() for p in needed):
        run([sys.executable, str(ROOT / "packaging" / "make_icon.py")])


def build(onefile: bool) -> tuple[Path, Path]:
    """Run PyInstaller. Returns (what was built, the executable inside it)."""
    # A folder build and a one-file build use the same name on Linux
    # (dist/AssetMgr): remove both so neither blocks the other.
    for old in (DIST / "AssetMgr", DIST / "AssetMgr.exe"):
        if old.is_dir():
            shutil.rmtree(old)
        elif old.exists():
            old.unlink()
    cmd = [sys.executable, "-m", "PyInstaller", str(ROOT / "packaging" / "AssetMgr.spec"),
           "--noconfirm", "--clean", "--distpath", str(DIST), "--workpath", str(WORK)]
    if onefile:
        cmd += ["--", "--onefile"]
    run(cmd)

    exe_name = "AssetMgr.exe" if WINDOWS else "AssetMgr"
    if MAC:
        app = DIST / "AssetMgr.app"
        return app, app / "Contents" / "MacOS" / "AssetMgr"
    if onefile:
        return DIST / exe_name, DIST / exe_name
    return DIST / "AssetMgr", DIST / "AssetMgr" / exe_name


def smoke_test(exe: Path) -> bool:
    """Start the built app without a window and wait for its OK message."""
    with tempfile.TemporaryDirectory() as tmp:
        result = Path(tmp) / "smoke.txt"
        env = dict(os.environ, ASSETMGR_SMOKE_TEST="1", ASSETMGR_SMOKE_TEST_OUT=str(result),
                   QT_QPA_PLATFORM="offscreen")
        try:
            out = subprocess.run([str(exe)], env=env, capture_output=True, text=True,
                                 timeout=180)
        except subprocess.TimeoutExpired:
            print("Smoke test FAILED: the app did not quit within 180 s", file=sys.stderr)
            return False
        # A windowed Windows .exe has no stdout, so the app also writes a file.
        message = result.read_text(encoding="utf-8").strip() if result.exists() else ""
        if out.returncode != 0 or "smoke test OK" not in message:
            print(out.stdout, out.stderr, sep="\n", file=sys.stderr)
            print(f"Smoke test FAILED (exit code {out.returncode})", file=sys.stderr)
            return False
        print(message)
        return True


def add_linux_files(built: Path, onefile: bool) -> Path:
    """Put install.sh and the icon next to the Linux executable.

    A one-file build gets a folder of its own, so the archive unpacks into
    one folder in both cases.
    """
    folder = built
    if onefile:
        folder = DIST / f"AssetMgr-{__version__}"
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir()
        shutil.copy2(built, folder / "AssetMgr")
    for name in ("install.sh", "assetmgr.png"):
        shutil.copy2(LINUX_FILES / name, folder / name)
    (folder / "install.sh").chmod(0o755)
    return folder


def package(built: Path, onefile: bool) -> Path:
    name = f"AssetMgr-{__version__}"
    kind = "-onefile" if onefile else ""  # so the two builds do not overwrite each other
    if MAC:
        dmg = DIST / f"{name}.dmg"
        dmg.unlink(missing_ok=True)
        stage = WORK / "dmg"
        shutil.rmtree(stage, ignore_errors=True)
        stage.mkdir(parents=True)
        shutil.copytree(built, stage / "AssetMgr.app", symlinks=True)
        (stage / "Applications").symlink_to("/Applications")
        run(["hdiutil", "create", "-volname", "AssetMgr", "-srcfolder", str(stage),
             "-ov", "-format", "UDZO", str(dmg)], stdout=subprocess.DEVNULL)
        return dmg
    if WINDOWS:
        archive = DIST / f"{name}-windows-{arch()}{kind}.zip"
        archive.unlink(missing_ok=True)
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
            if onefile:
                z.write(built, "AssetMgr.exe")
            else:
                for f in sorted(built.rglob("*")):
                    z.write(f, Path("AssetMgr") / f.relative_to(built))
        return archive
    archive = DIST / f"{name}-linux-{arch()}{kind}.tar.gz"
    archive.unlink(missing_ok=True)
    folder = add_linux_files(built, onefile)
    with tarfile.open(archive, "w:gz") as t:
        t.add(folder, arcname="AssetMgr")  # tar keeps the executable bits
    return archive


def size_mb(path: Path) -> float:
    if path.is_file():
        return path.stat().st_size / 1e6
    return sum(f.stat().st_size for f in path.rglob("*")
               if f.is_file() and not f.is_symlink()) / 1e6


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--onefile", action="store_true",
                    help="Windows/Linux: build one executable instead of a folder")
    ap.add_argument("--package", action="store_true",
                    help="also make a .dmg (macOS), .zip (Windows) or .tar.gz (Linux)")
    ap.add_argument("--dmg", action="store_true", help=argparse.SUPPRESS)  # old name
    ap.add_argument("--skip-smoke-test", action="store_true")
    args = ap.parse_args()
    if args.onefile and MAC:
        print("--onefile is for Windows and Linux. macOS always builds AssetMgr.app.",
              file=sys.stderr)
        return 2

    ensure_icons()
    built, exe = build(args.onefile)
    if not args.skip_smoke_test and not smoke_test(exe):
        return 1
    if not (MAC or WINDOWS) and not args.package:
        add_linux_files(built, args.onefile)
    print(f"Built {built.relative_to(ROOT)} ({size_mb(built):.0f} MB)")
    if args.package or args.dmg:
        out = package(built, args.onefile)
        print(f"Built {out.relative_to(ROOT)} ({size_mb(out):.0f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
