"""Code signing and notarization for the AssetMgr builds (used by build.py).

macOS
    sign_macos_app()   signs every binary in AssetMgr.app from the inside out,
                       with the hardened runtime and packaging/macos/entitlements.plist.
                       Identity "-" makes an ad-hoc signature (for testing on
                       this Mac only); use your "Developer ID Application: …"
                       identity to hand the app out.
    notarize()         sends a signed .dmg to Apple with `xcrun notarytool`,
                       waits for the result and staples the ticket to it.

Windows
    sign_windows()     signs .exe files with signtool (a code-signing
                       certificate in the Windows certificate store).
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ENTITLEMENTS = Path(__file__).resolve().parent / "macos" / "entitlements.plist"
TIMESTAMP_URL = "http://timestamp.digicert.com"

_MACHO_MAGIC = {
    b"\xfe\xed\xfa\xce", b"\xce\xfa\xed\xfe",  # 32-bit
    b"\xfe\xed\xfa\xcf", b"\xcf\xfa\xed\xfe",  # 64-bit
    b"\xca\xfe\xba\xbe", b"\xbe\xba\xfe\xca",  # universal
}


def _run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    print("$", " ".join(cmd), flush=True)
    return subprocess.run(cmd, check=True, **kw)


def _is_macho(path: Path) -> bool:
    try:
        with path.open("rb") as f:
            return f.read(4) in _MACHO_MAGIC
    except OSError:
        return False


def _codesign(target: Path, identity: str, entitlements: bool) -> None:
    cmd = ["codesign", "--force", "--sign", identity, "--options", "runtime",
           "--timestamp=none" if identity == "-" else "--timestamp"]
    if entitlements:
        cmd += ["--entitlements", str(ENTITLEMENTS)]
    subprocess.run(cmd + [str(target)], check=True, capture_output=True, text=True)


def sign_macos_app(app: Path, identity: str) -> None:
    """Sign all code in ``app`` inside-out, then the app; then verify the result."""
    # Nested code must be signed before what contains it: deepest paths first.
    binaries = [p for p in app.rglob("*")
                if p.is_file() and not p.is_symlink() and _is_macho(p)]
    bundles = [p for p in app.rglob("*")
               if p.is_dir() and not p.is_symlink() and p.suffix in (".framework", ".app")]
    main_exe = app / "Contents" / "MacOS" / app.stem
    for p in sorted(binaries, key=lambda p: len(p.parts), reverse=True):
        if p != main_exe:
            _codesign(p, identity, entitlements=False)
    for b in sorted(bundles, key=lambda p: len(p.parts), reverse=True):
        _codesign(b, identity, entitlements=False)
    _codesign(app, identity, entitlements=True)  # also signs Contents/MacOS/AssetMgr
    print(f"Signed {len(binaries)} binaries and {len(bundles) + 1} bundles "
          f"({'ad-hoc' if identity == '-' else identity})")
    _run(["codesign", "--verify", "--deep", "--strict", "--verbose=1", str(app)])


def sign_macos_file(path: Path, identity: str) -> None:
    """Sign a .dmg (notarization needs the disk image itself signed too)."""
    _run(["codesign", "--force", "--sign", identity,
          "--timestamp=none" if identity == "-" else "--timestamp", str(path)])


def notarize(path: Path, keychain_profile: str) -> None:
    """Notarize ``path`` (a signed .dmg) and staple the ticket to it.

    Create the keychain profile once with:
        xcrun notarytool store-credentials <profile> --apple-id <id> --team-id <team>
    """
    _run(["xcrun", "notarytool", "submit", str(path),
          "--keychain-profile", keychain_profile, "--wait"])
    _run(["xcrun", "stapler", "staple", str(path)])
    _run(["xcrun", "stapler", "validate", str(path)])


def gatekeeper_check(app: Path) -> bool:
    """Ask Gatekeeper whether it would let ``app`` start on another Mac."""
    out = subprocess.run(["spctl", "--assess", "--type", "execute", "--verbose", str(app)],
                         capture_output=True, text=True)
    print((out.stdout + out.stderr).strip())
    return out.returncode == 0


def find_signtool() -> str | None:
    found = shutil.which("signtool")
    if found:
        return found
    kits = Path(r"C:\Program Files (x86)\Windows Kits\10\bin")
    candidates = sorted(kits.glob("*/x64/signtool.exe"), reverse=True) if kits.is_dir() else []
    return str(candidates[0]) if candidates else None


def sign_windows(files: list[Path], certificate: str) -> None:
    """Sign files with signtool.

    ``certificate`` is the subject name of a code-signing certificate in the
    certificate store, or "auto" to let signtool pick the best one.
    """
    tool = find_signtool()
    if tool is None:
        sys.exit("signtool.exe not found. Install the Windows SDK, or put signtool on PATH.")
    pick = ["/a"] if certificate == "auto" else ["/n", certificate]
    for f in files:
        _run([tool, "sign", *pick, "/fd", "SHA256", "/tr", TIMESTAMP_URL, "/td", "SHA256",
              str(f)])
        _run([tool, "verify", "/pa", str(f)])
