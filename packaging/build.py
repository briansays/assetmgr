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

Signing and installers:

    --sign IDENTITY       macOS: "Developer ID Application: Name (TEAMID)", or "-" for
                          an ad-hoc signature with the hardened runtime (testing only).
                          Windows: the code-signing certificate's subject name, or "auto".
                          Default: the ASSETMGR_SIGN_IDENTITY environment variable.
    --notarize PROFILE    macOS: notarize and staple the .dmg (implies --package).
                          PROFILE is a notarytool keychain profile. Default: the
                          ASSETMGR_NOTARY_PROFILE environment variable.
    --installer           Windows: also build an installer with Inno Setup
                          (dist/AssetMgr-<version>-windows-<arch>-setup.exe).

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

sys.path.insert(0, str(ROOT / "packaging"))
import signing  # noqa: E402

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


def find_iscc() -> str | None:
    found = shutil.which("ISCC") or shutil.which("iscc")
    if found:
        return found
    for base in (os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
                 os.environ.get("ProgramFiles", r"C:\Program Files"),
                 os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs")):
        exe = Path(base) / "Inno Setup 6" / "ISCC.exe"
        if exe.is_file():
            return str(exe)
    return None


def build_installer(folder: Path) -> Path:
    """Windows: make a setup .exe from the folder build with Inno Setup."""
    iscc = find_iscc()
    if iscc is None:
        sys.exit("Inno Setup (ISCC.exe) not found. Install Inno Setup 6.3 or later "
                 "from https://jrsoftware.org/isinfo.php, or put ISCC on PATH.")
    name = f"AssetMgr-{__version__}-windows-{arch()}-setup"
    out = DIST / f"{name}.exe"
    out.unlink(missing_ok=True)
    run([iscc, f"/DAppVersion={__version__}", f"/DSourceDir={folder}", f"/DOutputDir={DIST}",
         f"/DOutputName={name}", f"/DArch={'arm64' if arch() == 'arm64' else 'x64'}",
         str(ROOT / "packaging" / "windows" / "AssetMgr.iss")])
    return out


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
    ap.add_argument("--sign", metavar="IDENTITY", default=os.environ.get("ASSETMGR_SIGN_IDENTITY"),
                    help="sign the app (see the top of this file)")
    ap.add_argument("--notarize", metavar="PROFILE",
                    default=os.environ.get("ASSETMGR_NOTARY_PROFILE"),
                    help="macOS: notarize the .dmg with this notarytool keychain profile")
    ap.add_argument("--installer", action="store_true",
                    help="Windows: also build an Inno Setup installer")
    ap.add_argument("--skip-smoke-test", action="store_true")
    args = ap.parse_args()

    def fail(msg: str) -> int:
        print(f"build.py: {msg}", file=sys.stderr)
        return 2

    if args.onefile and MAC:
        return fail("--onefile is for Windows and Linux. macOS always builds AssetMgr.app.")
    if args.sign and not (MAC or WINDOWS):
        return fail("--sign is for macOS and Windows.")
    if args.notarize:
        if not MAC:
            return fail("--notarize is for macOS.")
        if not args.sign or args.sign == "-":
            return fail("--notarize needs --sign with a Developer ID identity, not ad-hoc.")
        args.package = True
    if args.installer:
        if not WINDOWS:
            return fail("--installer is for Windows.")
        if args.onefile:
            return fail("--installer installs the folder build. Leave out --onefile.")

    ensure_icons()
    built, exe = build(args.onefile)
    if args.sign and MAC:
        signing.sign_macos_app(built, args.sign)
    elif args.sign and WINDOWS:
        signing.sign_windows([exe], args.sign)
    if not args.skip_smoke_test and not smoke_test(exe):
        return 1
    if not (MAC or WINDOWS) and not args.package:
        add_linux_files(built, args.onefile)
    print(f"Built {built.relative_to(ROOT)} ({size_mb(built):.0f} MB)")

    if args.package or args.dmg:
        out = package(built, args.onefile)
        if MAC and args.sign:
            signing.sign_macos_file(out, args.sign)
        if args.notarize:
            signing.notarize(out, args.notarize)
        print(f"Built {out.relative_to(ROOT)} ({size_mb(out):.0f} MB)")
    if args.installer:
        setup = build_installer(built)
        if args.sign:
            signing.sign_windows([setup], args.sign)
        print(f"Built {setup.relative_to(ROOT)} ({size_mb(setup):.0f} MB)")
    if MAC and args.sign and args.sign != "-":
        print("Gatekeeper check:")
        signing.gatekeeper_check(built)
    return 0


if __name__ == "__main__":
    sys.exit(main())
