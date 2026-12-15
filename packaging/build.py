"""Build a standalone AssetMgr app with PyInstaller, then smoke-test it.

    python packaging/build.py          # dist/AssetMgr.app (macOS) or dist/AssetMgr/ (Win/Linux)
    python packaging/build.py --dmg    # macOS: also dist/AssetMgr-<version>.dmg

Needs the build extra:  pip install -e '.[build]'
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from assetmgr import __version__  # noqa: E402


def run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    print("$", " ".join(cmd), flush=True)
    return subprocess.run(cmd, check=True, **kw)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dmg", action="store_true", help="macOS: also build a .dmg")
    ap.add_argument("--skip-smoke-test", action="store_true")
    args = ap.parse_args()

    icns, ico = ROOT / "packaging" / "AssetMgr.icns", ROOT / "packaging" / "AssetMgr.ico"
    if not (ROOT / "assetmgr" / "resources" / "app-icon.png").exists() or \
            (sys.platform == "darwin" and not icns.exists()) or \
            (sys.platform == "win32" and not ico.exists()):
        run([sys.executable, str(ROOT / "packaging" / "make_icon.py")])

    run([sys.executable, "-m", "PyInstaller", str(ROOT / "packaging" / "AssetMgr.spec"),
         "--noconfirm", "--clean",
         "--distpath", str(ROOT / "dist"), "--workpath", str(ROOT / "build")])

    if sys.platform == "darwin":
        app = ROOT / "dist" / "AssetMgr.app"
        exe = app / "Contents" / "MacOS" / "AssetMgr"
    else:
        app = ROOT / "dist" / "AssetMgr"
        exe = app / ("AssetMgr.exe" if sys.platform == "win32" else "AssetMgr")

    if not args.skip_smoke_test:
        env = dict(os.environ, ASSETMGR_SMOKE_TEST="1", QT_QPA_PLATFORM="offscreen")
        out = subprocess.run([str(exe)], env=env, capture_output=True, text=True, timeout=120)
        if out.returncode != 0 or "smoke test OK" not in out.stdout:
            print(out.stdout, out.stderr, sep="\n", file=sys.stderr)
            print("Smoke test FAILED", file=sys.stderr)
            return 1
        print(out.stdout.strip())

    if args.dmg and sys.platform == "darwin":
        dmg = ROOT / "dist" / f"AssetMgr-{__version__}.dmg"
        dmg.unlink(missing_ok=True)
        stage = ROOT / "build" / "dmg"
        shutil.rmtree(stage, ignore_errors=True)
        stage.mkdir(parents=True)
        shutil.copytree(app, stage / "AssetMgr.app", symlinks=True)
        (stage / "Applications").symlink_to("/Applications")
        run(["hdiutil", "create", "-volname", "AssetMgr", "-srcfolder", str(stage),
             "-ov", "-format", "UDZO", str(dmg)], stdout=subprocess.DEVNULL)
        print("Built", dmg.relative_to(ROOT))

    size = sum(f.stat().st_size for f in app.rglob("*")
               if f.is_file() and not f.is_symlink()) / 1e6
    print(f"Built {app.relative_to(ROOT)} ({size:.0f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
