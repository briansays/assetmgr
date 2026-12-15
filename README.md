# AssetMgr

Hardware/software configuration item manager — see [PLAN.md](PLAN.md) for the goals.

Python 3.10+ desktop app built with PySide6 (Qt). Excel export uses openpyxl.

## Run

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/python -m assetmgr examples/sample.amdb   # or just `.venv/bin/assetmgr`
```

With no argument it reopens the last database (or starts an empty one).
`examples/make_sample.py` regenerates the sample, with license dates relative to today.

## Tests

```bash
.venv/bin/python -m pytest
```

GUI tests run headless (`QT_QPA_PLATFORM=offscreen`).

## Features (v0.1)

- **Nested items** in a tree with columns. Parent rows show their sub-item count, e.g. `(3 sub-items)`, and can be collapsed.
- **Default columns:** Description, UID (auto, `AM-00001`…, read-only), Type, Vendor, Part Number, Serial Number, Version, Status, Location, Expiration, Notes.
- **Custom columns** (Asset → Manage Columns): Text, Number, Date, Choice or Yes/No columns. You can rename, reorder, show/hide or remove them. Right-click the header to hide or show a column quickly.
- **Column definitions** export/import as `.amcols` files (File menu). Importing merges by key.
- **Expiration tracking:** any Date column can be flagged "track expiration". Expired items are shown red and items expiring soon (30 days by default) amber. The status bar shows the counts, and the *Expiring only* toggle filters the view down to them.
- **Search** across all columns; ancestors of matching items stay visible.
- **Editing:** add item / sub-item, duplicate (with sub-items), delete, move up/down, indent/outdent.
- **Autocomplete:** while you type in a text cell, in the table or the detail panel, AssetMgr suggests values already used in that column, most-used first. Type "de" in Vendor and pick "Dell" with ↓/Enter or a click. Matching ignores case, and spellings that differ only in case count as one value.
  - Choice columns list their predefined choices first, then any other values typed into that column.
  - Not offered for UID, numbers, dates or multi-line columns.
  - Preferences → General: turn suggestions off, or match anywhere in the text (so "xeon" finds "CPU: Xeon Gold").
- **Detail panel** (Asset → Show Details Panel, ⌘I) shows the selected item: its place in the tree, every field (including hidden columns), large editors for multi-line columns such as Notes, and its attachments. Edits there are undoable like any other.
- **Multi-line text columns** (Notes by default; tick "Multi-line text" for any text column). The table shows the first line plus "…" and the full text on hover. Editing a cell opens a larger editor: Enter adds a line, Tab or clicking away saves, Esc cancels.
- **Attachments:** add files to any item (e.g. a switch's startup-config) with the paperclip button, or drag them from Finder onto the attachment list. Open a copy in its default app, Save As, rename, or remove. Text files are previewed in the panel.
  - Files are stored **inside** the `.amdb` file (base64, with a SHA-256 checksum checked on load), so a database stays one portable file. You're asked before attaching anything over 10 MB.
  - Opening an attachment opens a temporary copy: changes to that copy are not saved back. Save As, edit, then re-attach.
  - Items with attachments show "· N files" in the tree. Exports list file names in an *Attachments* column, but not the file contents.
- **Sorting:** click a column header to sort ascending, again for descending, and a third time to return to the saved order (also in the header's right-click menu). Sorting is by type: numbers numerically, dates by date, and text naturally ("AM-2" before "AM-10", case ignored). Empty cells always go last, and sub-items are sorted within their parent.
  - Sorting only changes the view. **Asset → Apply Sort Order** saves the sorted order permanently, as an undoable step.
  - While sorted, Move Up/Down are paused. Dropping between rows just picks the new parent, because the sort decides the position. Indent uses the row shown above.
- **Import from CSV/Excel** (File menu, ⇧⌘O). A preview dialog lets you pick, for each file column: an existing column, a new column (with a detected type), UID, Level, Parent UID, or ignore.
  - Common headers are matched automatically, e.g. Name → Description, Manufacturer → Vendor, S/N → Serial Number, Comments → Notes.
  - Hierarchy comes from *UID + Parent UID* or from a *Level* column, so AssetMgr's own CSV/Excel exports re-import exactly. UIDs from the file are kept when they're free.
  - Values that don't fit a column's type (e.g. "next week" in a date column) are listed as warnings and left empty. They don't stop the import.
  - Excel files: choose the sheet; dates and numbers are read natively. CSV files: the delimiter and encoding are detected.
  - Optionally import inside the selected item. The whole import is one undo step.
- **Undo / redo** (Asset menu, toolbar, ⌘Z / ⇧⌘Z; Ctrl+Z / Ctrl+Y on Windows/Linux) covers every change to the database:
  - cell edits, add, delete, duplicate, move, indent/outdent and drag-and-drop
  - hide/unhide, and column changes (add, remove, retype, reorder, show/hide, import). Undoing a removed column brings its values back.
  - Each action is one step, even when it touches many rows (e.g. dragging 5 items). The menu names it, e.g. "Undo Delete 3 Items".
  - Undoing a delete restores the same UIDs, and the restored rows are selected and re-expanded.
  - The window's unsaved-changes marker follows the history: undo back to the last save and it clears.
  - History is kept per session, up to 500 steps, and is cleared when you open or create a database.
  - Column width changes are saved but not undoable. UIDs are never re-issued, even after undoing an add.
- **Drag and drop:** drag one or more selected rows to reorder or nest them. Their sub-items move with them.
  - Drop **on a row** to make the items sub-items of that row (added at the end).
  - Drop **on the line between rows** to place them there. On the line just below an expanded parent, they become its first sub-items.
  - Drop on **empty space** below the list to move them to the end of the top level.
  - Hover over a collapsed row for a moment to expand it. Dropping an item into itself or its own sub-items is refused. Multiple items keep their order.
- **Hiding rows:** select one or more rows and choose Asset → Hide (also in the toolbar and right-click menu). Hiding an item hides its sub-items too. **Asset → Show Hidden Items** toggles them back into view, dimmed and in italics, so you can select them and choose **Unhide**. Unhiding an item also unhides any hidden parent above it, so it really becomes visible. **Unhide All** clears everything.
  - The hidden flag is saved in the database (`"hidden": true` on the item). The *Show Hidden Items* toggle is remembered between sessions.
  - Search and the expiring filter never reveal hidden items unless *Show Hidden Items* is on. The status bar shows how many items are hidden.
  - Exports include hidden items. In Excel they are hidden rows, which you can unhide there.
- **Menus:** the menu bar sits inside the window on every OS, macOS included. It has **File** (database, export, column definitions, Appearance), **Asset** (every item, view and filter command) and **Help**.
- **Light / dark mode:** File → Appearance or the sun/moon button at the right of the toolbar. Choose System, Light or Dark, or toggle with Ctrl+Shift+D. The choice is remembered. *System* follows the OS setting live.
- **Preferences** (File → Preferences…, Ctrl+, or the theme button menu) are saved per user and applied as soon as you press Apply or OK:
  - *Appearance:* theme, accent (selection) color, toolbar style (icons only / text beside / text under), alternating row colors, and the expired / expiring-soon highlight colors. Those colors are muted automatically in dark mode and are also used for the Excel export.
  - *Font:* system font or any installed font, plus size (7–32 pt), with a live preview. Toolbar icons and column widths scale with the font size. Column widths are saved at the default size, so changing the font doesn't modify the database.
  - *General:* reopen the last database on startup, and how many days ahead counts as "expiring soon" (default 30).
  - *Restore Defaults* resets everything.
- **Icons:** [Lucide](https://lucide.dev) (ISC license, free for any use). They are stored as SVGs in `assetmgr/resources/icons/` with the license file, and are re-tinted for each theme.
- **Export:** CSV (with `Level` + `Parent UID` columns), and Excel with real Excel row grouping, so the hierarchy collapses in Excel too. Excel also gets indentation, date cells, expiry colors, frozen header and autofilter.

### Shortcuts

| Action | Key |
|---|---|
| Undo / redo | Ctrl+Z / Ctrl+Shift+Z (or Ctrl+Y) |
| Add item / sub-item | Ctrl+Enter / Ctrl+Shift+Enter |
| Duplicate | Ctrl+D |
| Delete | Delete or Ctrl+Backspace |
| Move up / down | Ctrl+↑ / Ctrl+↓ |
| Indent / outdent | Ctrl+] / Ctrl+[ |
| Expand / collapse all | Ctrl+Shift+E / Ctrl+Shift+C |
| Find | Ctrl+F |
| Show expiring only | Ctrl+Shift+X |
| Toggle light/dark | Ctrl+Shift+D |
| Preferences | Ctrl+, |
| Details panel | Ctrl+I |
| Import from CSV/Excel | Ctrl+Shift+O |
| Hide / unhide selected | Ctrl+Shift+H / Ctrl+Shift+U |
| Show hidden items | Ctrl+Shift+I |

(On macOS, Ctrl means ⌘.)

## Standalone app

```bash
.venv/bin/pip install -e '.[build]'
.venv/bin/python packaging/build.py          # macOS: dist/AssetMgr.app   Windows/Linux: dist/AssetMgr/
.venv/bin/python packaging/build.py --dmg    # macOS: also dist/AssetMgr-<version>.dmg
```

The build uses PyInstaller (`packaging/AssetMgr.spec`), then launches the built app in a headless smoke test (`ASSETMGR_SMOKE_TEST=1`) before reporting success. Build on each OS you want to ship for; PyInstaller does not cross-compile. On macOS the app is about 97 MB (40 MB as a .dmg).

- `.amdb` files are registered with the app: double-clicking one, or dropping it on the Dock icon, opens it.
- The app follows macOS light/dark mode when the theme is set to *System*.
- The app icon (Lucide "boxes") is generated by `packaging/make_icon.py`. Edit and re-run it to restyle.
- The macOS build is only ad-hoc signed. On other Macs, Gatekeeper will block it until you right-click → Open, or until it is signed with a Developer ID and notarized (`codesign` + `xcrun notarytool`).

## File format

A database is a single JSON file (`.amdb`). It holds the column definitions and a **flat** list of items in tree order. Each item records its `parent` UID:

```json
{
  "format": "assetmgr-db", "version": 1,
  "uid_prefix": "AM-", "next_uid": 18,
  "columns": [{"key": "description", "label": "Description", "type": "text", ...}],
  "items": [
    {"uid": "AM-00001", "parent": null, "values": {"description": "Lab Rack A"}},
    {"uid": "AM-00002", "parent": "AM-00001", "values": {"description": "Compute Node 01"}},
    {"uid": "AM-00003", "parent": "AM-00001", "values": {"description": "Old switch"}, "hidden": true,
     "attachments": [{"name": "startup-config", "added": "2026-12-14T21:00:00", "size": 107,
                      "sha256": "…", "data": "<base64>"}]}
  ]
}
```

Values are keyed by column key; dates are ISO `YYYY-MM-DD`. Saves are atomic (write to a temp file, then rename).

## Layout

```
assetmgr/model.py            Database, Item, ColumnDef, load/save, expiry (no Qt)
assetmgr/exporters.py        CSV / Excel export
assetmgr/importers.py        CSV / Excel import: read, map columns, plan, apply (no Qt)
assetmgr/ui/tree_model.py    QAbstractItemModel + search/expiry filter proxy
assetmgr/ui/tree_view.py      tree view with drag-and-drop reorder/nest
assetmgr/ui/undo.py          undo/redo: records each action's primitive steps
assetmgr/ui/delegate.py      per-type cell editors, sub-item count painting
assetmgr/ui/columns_dialog.py
assetmgr/ui/main_window.py
assetmgr/ui/autocomplete.py  column-value suggestions for editors
assetmgr/ui/detail_panel.py  details dock: fields, notes, attachments
assetmgr/ui/import_dialog.py column mapping + preview for imports
assetmgr/ui/theme.py         palettes, fonts, accent/expiry colors, themed SVG icons
assetmgr/ui/settings.py      AppSettings: user preferences saved via QSettings
assetmgr/ui/preferences.py   Preferences window
assetmgr/resources/icons/    Lucide SVGs + LICENSE-lucide.txt
packaging/                   PyInstaller spec, build script, icon generator
```

## Next ideas

- Edit a field for several selected items at once (detail panel)
- Option to link attachments to files on disk instead of embedding them
- Write changes made in an opened attachment back into the database
- Signed and notarized macOS build; Windows installer
