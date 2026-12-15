# PyInstaller spec for AssetMgr.  Build with:  python packaging/build.py
# (or: pyinstaller packaging/AssetMgr.spec --noconfirm)
import sys
from pathlib import Path

ROOT = Path(SPECPATH).resolve().parent  # noqa: F821 - provided by PyInstaller
sys.path.insert(0, str(ROOT))
from assetmgr import __version__ as VERSION  # noqa: E402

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

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="AssetMgr",
    console=False,      # GUI app: no terminal window
    icon=icon,
)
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
