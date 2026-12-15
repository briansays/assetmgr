#!/bin/sh
# Add AssetMgr to your desktop's application menu and open .amdb files with it.
# Installs for the current user only (no root needed). Run it from the folder
# where you unpacked AssetMgr. To undo:  ./install.sh --uninstall
set -eu

HERE=$(cd "$(dirname "$0")" && pwd)
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
DESKTOP="$DATA/applications/assetmgr.desktop"
MIME="$DATA/mime/packages/assetmgr.xml"
ICON="$DATA/icons/hicolor/256x256/apps/assetmgr.png"
MIME_ICON="$DATA/icons/hicolor/256x256/mimetypes/application-x-assetmgr-database.png"

refresh() {
    command -v update-mime-database >/dev/null 2>&1 && update-mime-database "$DATA/mime" || true
    command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$DATA/applications" || true
    command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -q -t "$DATA/icons/hicolor" || true
}

if [ "${1:-}" = "--uninstall" ]; then
    rm -f "$DESKTOP" "$MIME" "$ICON" "$MIME_ICON"
    refresh
    echo "AssetMgr removed from the application menu."
    exit 0
fi

if [ ! -x "$HERE/AssetMgr" ]; then
    echo "install.sh: no AssetMgr executable next to this script ($HERE)" >&2
    exit 1
fi

mkdir -p "$(dirname "$DESKTOP")" "$(dirname "$MIME")" "$(dirname "$ICON")" "$(dirname "$MIME_ICON")"
cp "$HERE/assetmgr.png" "$ICON"
cp "$HERE/assetmgr.png" "$MIME_ICON"

cat > "$MIME" <<'XML'
<?xml version="1.0" encoding="UTF-8"?>
<mime-info xmlns="http://www.freedesktop.org/standards/shared-mime-info">
  <mime-type type="application/x-assetmgr-database">
    <comment>AssetMgr database</comment>
    <sub-class-of type="application/json"/>
    <glob pattern="*.amdb"/>
  </mime-type>
</mime-info>
XML

# The Exec path is quoted so a folder name with spaces still works.
cat > "$DESKTOP" <<DESK
[Desktop Entry]
Type=Application
Name=AssetMgr
Comment=Hardware and software configuration item manager
Exec="$HERE/AssetMgr" %f
Icon=assetmgr
Terminal=false
Categories=Office;Utility;
MimeType=application/x-assetmgr-database;
StartupWMClass=AssetMgr
DESK

refresh
echo "AssetMgr added to the application menu. It runs from: $HERE"
echo "If you move this folder, run install.sh again from the new place."
