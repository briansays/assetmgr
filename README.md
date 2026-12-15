# AssetMgr: asset and attribute manager

AssetMgr is a desktop app for Python 3.10 or later. It uses PySide6 (Qt) for the interface and openpyxl for Excel export.

<img width="3644" height="2370" alt="CleanShot 2026-12-14 at 11 59 46 PM@2x" src="https://github.com/user-attachments/assets/06ca5c59-73f0-4241-9223-0ca797130908" />

## Run

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/python -m assetmgr examples/sample.amdb   # or just `.venv/bin/assetmgr`
```

If you give no file, AssetMgr opens the last database again. If there is no last database, it starts with an empty one.

`examples/make_sample.py` makes the sample database again. It sets the license dates relative to today.

## Build a standalone app

Build the app on each operating system that you want to supply it for. PyInstaller does not cross-compile.

```bash
.venv/bin/pip install -e '.[build]'
.venv/bin/python packaging/build.py              # build the app
.venv/bin/python packaging/build.py --package    # build the app and a file to hand out
.venv/bin/python packaging/build.py --onefile    # Windows and Linux: one executable file
```

On Windows, use `.venv\Scripts\python` instead of `.venv/bin/python`.

| System | `build.py` | `--onefile` | `--package` |
|---|---|---|---|
| macOS | `dist/AssetMgr.app` | not available | `dist/AssetMgr-<version>.dmg` |
| Windows | `dist/AssetMgr/AssetMgr.exe` | `dist/AssetMgr.exe` | `dist/AssetMgr-<version>-windows-<arch>.zip` |
| Linux | `dist/AssetMgr/AssetMgr` | `dist/AssetMgr` | `dist/AssetMgr-<version>-linux-<arch>.tar.gz` |

The build script works as follows:

1. It builds the app with PyInstaller (`packaging/AssetMgr.spec`). The spec stores the git commit hash and version tag for Help → About ([MANUAL.md](MANUAL.md#about-and-version-information)).
2. It starts the built app without a window, as a smoke test (`ASSETMGR_SMOKE_TEST=1`).
3. It reports success only if the smoke test passes.
4. With `--package`, it makes the .dmg, .zip or .tar.gz file.

With `--onefile --package`, the .zip or .tar.gz name ends in `-onefile`.

On macOS, the app is about 97 MB, and the .dmg is about 41 MB.

A one-file build is easier to copy, but it starts more slowly. Each time it starts, it unpacks itself to a temporary folder.

To run the Linux build on a minimal Debian or Ubuntu system, first install the Qt system libraries:

```bash
sudo apt install libegl1 libgl1 libxcb-cursor0 libxcb-icccm4 libxcb-keysyms1 libxcb-shape0 libxcb-xkb1 libxkbcommon-x11-0
```

## Manual

[MANUAL.md](MANUAL.md) describes the features, the keyboard shortcuts, the details of each platform build, the file format and the code layout.
