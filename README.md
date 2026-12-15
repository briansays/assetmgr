# AssetMgr

AssetMgr manages hardware and software configuration items. [PLAN.md](PLAN.md) lists the goals.

AssetMgr is a desktop app for Python 3.10 or later. It uses PySide6 (Qt) for the interface and openpyxl for Excel export.

## Run

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/python -m assetmgr examples/sample.amdb   # or just `.venv/bin/assetmgr`
```

If you give no file, AssetMgr opens the last database again. If there is no last database, it starts with an empty one.

`examples/make_sample.py` makes the sample database again. It sets the license dates relative to today.

## Tests

```bash
.venv/bin/python -m pytest
```

The GUI tests run without a window (`QT_QPA_PLATFORM=offscreen`).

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

1. It builds the app with PyInstaller (`packaging/AssetMgr.spec`).
2. It starts the built app without a window, as a smoke test (`ASSETMGR_SMOKE_TEST=1`).
3. It reports success only if the smoke test passes.
4. With `--package`, it makes the .dmg, .zip or .tar.gz file.

With `--onefile --package`, the .zip or .tar.gz name ends in `-onefile`.

On macOS, the app is about 97 MB, and the .dmg is about 41 MB.

A one-file build is easier to copy, but it starts more slowly. Each time it starts, it unpacks itself to a temporary folder.

Signing and the Windows installer:

```bash
# macOS: sign with a Developer ID, then notarize the .dmg
.venv/bin/python packaging/build.py --sign "Developer ID Application: <Name> (<TEAMID>)" --notarize <notarytool profile>
# Windows: build an Inno Setup installer, and sign the .exe and the installer
.venv\Scripts\python packaging\build.py --installer --sign "<certificate subject name>"
```

To run the Linux build on a minimal Debian or Ubuntu system, first install the Qt system libraries:

```bash
sudo apt install libegl1 libgl1 libxcb-cursor0 libxcb-icccm4 libxcb-keysyms1 libxcb-shape0 libxcb-xkb1 libxkbcommon-x11-0
```

GitHub Actions (`.github/workflows/build.yml`) runs the tests and builds the app on Windows, Linux and macOS for each push to `main`. The builds are on the run's page, under Artifacts.

## Manual

[MANUAL.md](MANUAL.md) describes the features, the keyboard shortcuts, the details of each platform build, the file format and the code layout.
