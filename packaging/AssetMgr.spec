# PyInstaller spec for AssetMgr.  Build with:  python packaging/build.py
# (or: pyinstaller packaging/AssetMgr.spec --noconfirm [-- --onefile])
#
#   macOS          dist/AssetMgr.app            (always a folder bundle)
#   Windows        dist/AssetMgr/AssetMgr.exe   or, with --onefile, dist/AssetMgr.exe
#   Linux          dist/AssetMgr/AssetMgr       or, with --onefile, dist/AssetMgr
import argparse
import sys
from pathlib import Path

_opts = argparse.ArgumentParser()
_opts.add_argument("--onefile", action="store_true",
                   help="Windows/Linux: one self-extracting executable instead of a folder")
ONEFILE = _opts.parse_args().onefile and sys.platform != "darwin"

ROOT = Path(SPECPATH).resolve().parent  # noqa: F821 - provided by PyInstaller
sys.path.insert(0, str(ROOT))
from assetmgr import __version__ as VERSION  # noqa: E402
from assetmgr.build_info import write_module  # noqa: E402

# The app has no .git folder: store the git commit and tag for Help → About.
BUILD_HASH, BUILD_TAG = write_module()
print(f"AssetMgr {VERSION}, build {BUILD_HASH} {BUILD_TAG}".rstrip())

a = Analysis(
    [str(ROOT / "packaging" / "launcher.py")],
    pathex=[str(ROOT)],
    datas=[(str(ROOT / "assetmgr" / "resources"), "assetmgr/resources")],
    excludes=["tkinter", "pytest"],
    noarchive=False,
)
# AssetMgr's interface is English-only: leave out Qt's translation files (~7 MB).
a.datas = [d for d in a.datas if "/translations/" not in d[0].replace("\\", "/")]
pyz = PYZ(a.pure)

icon = str(ROOT / "packaging" / ("AssetMgr.icns" if sys.platform == "darwin" else "AssetMgr.ico"))


def windows_version_info():
    """Name and version shown in the .exe's Properties → Details tab."""
    from PyInstaller.utils.win32.versioninfo import (
        FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct,
        VSVersionInfo)
    nums = tuple((list(map(int, VERSION.split(".")[:4])) + [0, 0, 0, 0])[:4])
    strings = [StringStruct(k, v) for k, v in [
        ("CompanyName", "AssetMgr"),
        ("FileDescription", "AssetMgr configuration item manager"),
        ("FileVersion", VERSION),
        ("InternalName", "AssetMgr"),
        ("OriginalFilename", "AssetMgr.exe"),
        ("ProductName", "AssetMgr"),
        ("ProductVersion", VERSION),
    ]]
    return VSVersionInfo(
        ffi=FixedFileInfo(filevers=nums, prodvers=nums),
        kids=[StringFileInfo([StringTable("040904B0", strings)]),
              VarFileInfo([VarStruct("Translation", [0x0409, 1200])])])


exe_options = dict(
    name="AssetMgr",
    console=False,      # GUI app: no terminal window
    icon=icon,
    version=windows_version_info() if sys.platform == "win32" else None,
)

if ONEFILE:
    # Everything in one executable, which unpacks itself to a temp folder at start.
    exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], **exe_options)
else:
    exe = EXE(pyz, a.scripts, [], exclude_binaries=True, **exe_options)
    coll = COLLECT(exe, a.binaries, a.datas, name="AssetMgr")

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="AssetMgr.app",
        icon=icon,
        bundle_identifier="com.assetmgr.AssetMgr",
        version=VERSION,
        info_plist={
            "CFBundleDisplayName": "AssetMgr",
            "CFBundleShortVersionString": VERSION,
            "CFBundleVersion": VERSION,
            "NSHighResolutionCapable": True,
            "NSRequiresAquaSystemAppearance": False,  # follow macOS dark mode
            "LSApplicationCategoryType": "public.app-category.productivity",
            # Double-clicking a .amdb file opens it in AssetMgr.
            "CFBundleDocumentTypes": [{
                "CFBundleTypeName": "AssetMgr Database",
                "CFBundleTypeRole": "Editor",
                "LSHandlerRank": "Owner",
                "LSItemContentTypes": ["com.assetmgr.database"],
                "CFBundleTypeIconFile": "AssetMgr.icns",
            }],
            "UTExportedTypeDeclarations": [{
                "UTTypeIdentifier": "com.assetmgr.database",
                "UTTypeDescription": "AssetMgr Database",
                "UTTypeConformsTo": ["public.json", "public.data"],
                "UTTypeIconFile": "AssetMgr.icns",
                "UTTypeTagSpecification": {"public.filename-extension": ["amdb"]},
            }],
        },
    )
