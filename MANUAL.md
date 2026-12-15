# AssetMgr manual

This manual describes how to use AssetMgr and how it works. [README.md](README.md) tells you how to run, test and build it.

- [Features](#features)
- [Standalone app: platform details](#standalone-app-platform-details)
- [File format](#file-format)
- [Layout](#layout)
- [Next ideas](#next-ideas)

## Features

### Items and columns

- **Nested items:** items show as rows in a tree with columns. A parent row shows its sub-item count, for example `(3 sub-items)`. You can collapse a parent row.
- **Default columns:** Description, UID, Type, Vendor, Part Number, Serial Number, Version, Status, Location, Expiration, Notes.
  - AssetMgr sets the UID automatically (`AM-00001`, `AM-00002`, …). You cannot edit it.
- **Custom columns** (Asset → Manage Columns): add Text, Number, Date, Choice or Yes/No columns.
  - You can rename, reorder, show, hide or remove a column.
  - To hide or show a column quickly, right-click the column header.
- **Column definitions:** the File menu exports and imports column definitions as `.amcols` files. An import merges the definitions by key.
- **Editing:** add an item or a sub-item, duplicate an item (with its sub-items), delete, move up or down, indent and outdent.
- **Edit many rows in the table:** select two or more rows, then edit a cell in one of the selected rows. Press F2 or Enter, or start to type.
  - The editor shows "Applies to N selected rows".
  - When you finish the edit, AssetMgr sets the new value in that column for all the selected rows. The change is one undo step, for example "Edit Location (3 Items)".
  - If you finish the edit without a change, AssetMgr changes no row. It does not copy the value of one row to the other rows.
  - If you edit a row that is not in the selection, only that row changes.

### Expiration and search

- **Expiration tracking:** you can set "track expiration" on any Date column.
  - AssetMgr shows expired items in red.
  - It shows items that expire soon in amber. "Soon" means 30 days by default.
  - The status bar shows the counts. The *Expiring only* toggle shows only those items.
- **Search:** search looks in all columns. All items above a matching item in the tree stay visible.

### Notifications

AssetMgr tells you when items expired, when items expire soon and when loans are overdue. It does this once a day for each database:

- when you open the database
- when the date changes while the database is open

The notification shows the counts and the names of up to 3 items, for example "lab.amdb: 1 expired, 1 overdue loan". The status bar shows the same text.

- An overdue loan is an item on loan with a **Loan Due** date before today. The notification shows it as a loan, not as an expired item.
- Hidden items do not count.
- While items need attention, an icon shows in the system tray. On macOS, the icon is in the menu bar. Put the pointer on the icon to see the counts.
- Click the notification or the icon to show the window with the *Expiring only* filter on.
- AssetMgr can notify you only while it runs. A database that has no file yet gets no notifications.
- To stop notifications, clear *Notify me about expired items and overdue loans* in Preferences → General.

### Find duplicates

Asset → Find Duplicates… (⇧⌘F) finds items that have the same values, for example the same serial number.

- Select the columns to compare. At the start, AssetMgr selects Serial Number. Items are duplicates when they have the same value in all the selected columns.
- Case and extra spaces do not count. An empty value never matches.
- The results show one group for each shared value. Each row shows the item, its UID, its position in the tree and its number of sub-items.
- To show an item in the table, double-click it. The dialog stays open while you work.
- Check the items to remove or merge. **Check All but the First** keeps the first item of each group and checks the others.
- **Remove Checked…** asks before it removes anything. It also tells you how many sub-items the checked items contain, because AssetMgr removes them too. The removal is one undo step.
- **Merge Checked…** merges the checked items of each group into the first item of the group that is not checked. AssetMgr keeps that item. If you check all the items of a group, AssetMgr does not merge that group. A merge does these steps:
  1. Each empty field of the kept item gets the value from the merged item.
  2. If both items have a value, the kept item keeps its value. The history of the kept item records the other value.
  3. The attachments and sub-items of the merged item move to the kept item. AssetMgr does not move an attachment if the kept item has the same file with the same name.
  4. AssetMgr removes the merged item.
- A merge is one undo step. The status bar shows how many fields, attachments and sub-items changed.
- The results refresh when the data changes.

### Autocomplete

When you type in a text cell, AssetMgr suggests values that the same column already contains. This works in the table and in the detail panel.

- The most-used values come first. For example, type "de" in Vendor, then select "Dell" with ↓ and Enter, or click it.
- Matching ignores case. Spellings that differ only in case count as one value.
- A Choice column lists its predefined choices first. Then it lists other values that people typed in that column.
- AssetMgr does not suggest values for UID, Number, Date or multi-line columns.
- Preferences → General has two settings:
  - Turn suggestions off.
  - Match anywhere in the text. With this setting, "xeon" finds "CPU: Xeon Gold".

### Detail panel

Asset → Show Details Panel (⌘I) opens the detail panel. It shows the selected item:

- its position in the tree
- every field, including fields in hidden columns
- large editors for multi-line columns, such as Notes
- its attachments

You can undo an edit in the detail panel, the same as any other edit.

#### Edit many items at the same time

Select two or more items. The detail panel then edits all of them together.

- If all the selected items have the same value in a field, the field shows that value.
- If the values are different, the field is empty and shows "(mixed values)". A mixed Yes/No field is partly checked.
- When you change a field, AssetMgr sets that value on all the selected items. The change is one undo step, for example "Edit Vendor (5 Items)".
- A field changes only if you change it. If you move through a mixed field without typing, AssetMgr keeps the different values.
- The panel does not show attachments when you select more than one item.

### Multi-line text columns

Notes is a multi-line column by default. To make any other text column multi-line, select "Multi-line text" for it in Manage Columns.

- The table shows the first line and "…". To see the full text, put the pointer on the cell.
- When you edit the cell, a larger editor opens:
  - Enter adds a line.
  - Tab, or a click outside the editor, saves the text.
  - Esc cancels the edit.

### Attachments

You can attach files to any item, for example a switch's startup-config. There are two kinds of attachment:

- An **embedded** file is a copy stored **inside** the `.amdb` file. The database stays one portable file.
  - AssetMgr encodes each file as base64 and stores a SHA-256 checksum. It checks the checksum when it loads the database.
  - AssetMgr asks you before it embeds a file larger than 10 MB.
- A **linked** file stays where it is. The database stores only the file's path, so it stays small.
  - Open opens the real file. AssetMgr always shows the current content of the file.
  - If someone moves or deletes the file, the list shows "(missing)". Open, Save As and Embed a copy are then not available.
  - AssetMgr stores two paths for each linked file: the absolute path, and the path relative to the database's folder. When it opens the database, it uses the relative path if that file exists. Thus you can move or copy a folder that contains the database and its linked files. If you move only the database, AssetMgr uses the absolute path.
  - If you send only the database to another person, they cannot open the linked files. They can open them only if they have the same files at the same paths. Send the folder with the database and its files, or embed the files.

To attach files:

- Click the paperclip button to embed files. To link files, click the arrow next to the paperclip button, then select **Link to Files…**.
- You can also drag files from Finder or Explorer to the attachment list. This embeds the files. To link them, hold Option (macOS) or Alt (Windows, Linux) while you drop them.

The buttons above the attachment list:

- **Open:** for a linked file, this opens the file. For an embedded file, this opens a temporary copy in its default app. When you save the copy in that app, AssetMgr stores the changes in the database. This is an undoable step, for example "Update Attachment “startup-config”". The status bar shows a message.
- **Save As:** saves a copy of the file.
- **Rename:** changes the name that AssetMgr shows. It does not rename a linked file on disk.
- **Embed a copy:** for a linked file only. This stores the file's current content in the database and removes the link.
- **Remove:** removes the attachment from the item. A linked file itself stays on disk.

Other details:

- The panel shows a preview of text files.
- The tree shows "· N files" for an item with attachments.
- Exports list the file names in an *Attachments* column. They do not include the file contents.
- If you remove an embedded attachment while its copy is open, AssetMgr does not store later changes to the copy. The status bar shows "Not saved".

### Sorting

- Click a column header to sort ascending. Click again to sort descending. Click a third time to show the saved order again. The header's right-click menu has the same commands.
- AssetMgr sorts by column type:
  - Numbers sort by value.
  - Dates sort by date.
  - Text sorts in natural order, so "AM-2" comes before "AM-10". Text sorting ignores case.
- Empty cells always go last. Sub-items sort inside their parent.
- Sorting changes only the view. **Asset → Apply Sort Order** saves the sorted order permanently. You can undo this step.
- While the view is sorted:
  - Move Up and Move Down are not available.
  - A drop between rows selects only the new parent, because the sort sets the position.
  - Indent uses the row that shows above.

### Import from CSV or Excel

File → Import from CSV/Excel (⇧⌘O) opens a preview dialog. For each column in the file, you select one of these targets:

- an existing column
- a new column, with a type that AssetMgr detects
- UID, Level or Parent UID
- ignore

The import works as follows:

- AssetMgr matches common headers automatically. For example: Name → Description, Manufacturer → Vendor, S/N → Serial Number, Comments → Notes.
- The hierarchy comes from the *UID* and *Parent UID* columns, or from a *Level* column. Thus AssetMgr's own CSV and Excel exports import again exactly.
- AssetMgr keeps a UID from the file if no item uses that UID.
- A value that does not fit its column's type gets a warning, and AssetMgr leaves the cell empty. An example is "next week" in a Date column. Warnings do not stop the import.
- For an Excel file, you select the sheet. AssetMgr reads Excel dates and numbers directly.
- For a CSV file, AssetMgr detects the delimiter and the encoding.
- You can import the items inside the selected item.
- You can undo the full import in one step.

### Copy and paste

The copy and paste commands are in the Asset menu and the table's right-click menu. Their keys work while the table has the focus. In the search box and the detail panel, the keys copy and paste text as usual.

| Command | Key | What it does |
|---|---|---|
| Copy | Ctrl+C | Copies the current cell. If you selected more than one row, it copies the cells of the current column in all the selected rows. |
| Copy Rows | Ctrl+Alt+C | Copies the selected rows, with all the visible columns and a header row. Paste the result into a spreadsheet. |
| Paste | Ctrl+V | Pastes into the current cell. See the rules below. |
| Paste as New Items | Ctrl+Shift+V | Adds one new item for each pasted line, after the current item. |

Paste uses these rules:

- One value: AssetMgr puts the value in the current column of all the selected rows. If the current row is not selected, only the current cell changes.
- More than one value: AssetMgr fills the cells down from the current row and to the right from the current column. It uses the order of the rows and columns in the table.
- If the pasted text starts with a header row from Copy Rows, AssetMgr skips the header row.
- If a value does not fit its column (for example "next week" in a Date column), AssetMgr leaves that cell unchanged. The status bar shows how many values it left out.
- If there are more lines than rows below the current row, the status bar tells you. Use Paste as New Items to add rows.
- A paste is one undo step. AssetMgr never pastes into the UID column.

Paste as New Items uses these rules:

- If the first line names columns (for example "Description", "Vendor"), AssetMgr uses it to find the column for each cell.
- Without a header line, the cells go into the columns in the order that the table shows them.
- The new items get new UIDs. The paste is one undo step, and AssetMgr selects the new items.

Copy and paste use tab-separated text, so they work with Excel, Google Sheets and Numbers. Numbers keep all their digits. AssetMgr accepts thousands separators such as "1,200.50". Dates must use the ISO format `YYYY-MM-DD`.

### Lending items

To record that a person has items, select the items, then select Asset → Lend… (Ctrl+L). Type the name of the person. AssetMgr suggests the names of people who borrowed items before. Set the date when the items must come back, or clear **Due back** for no due date. A note is optional. AssetMgr writes it in the history.

- The first loan adds three columns: **Loaned To**, **Loaned On** and **Loan Due**. You can hide or move these columns as usual.
- **Loan Due** shows expiration colors. A loan that is past its due date shows as expired, and the Expiring filter shows it.
- To find the items that a person has, type the name in the search box.
- When items come back, select them, then select Asset → Return (Ctrl+Shift+L). AssetMgr clears the three loan fields.
- The history records each loan and each return as one entry, for example "Lent to Dana, due 2027-01-10".
- A loan or a return is one undo step. If you lend an item that is on loan, the new loan replaces the old loan.

### Totals

Asset → Totals… (Ctrl+Shift+T) counts the items in each group, and adds up the number columns, for example the cost.

- **Group by** selects the column that makes the groups, for example Location or Status. Values that differ only in case or spaces are in the same group. The items with an empty value are in the "(empty)" group.
- **Count** selects the items to count. A parent and its parts can both have a cost, so select one level to count each cost only once:
  - **All items**
  - **Top-level items only**
  - **Items with no sub-items**
- **Only the items that the table shows** uses the search box, the Expiring filter and the hidden items setting.
- **Add up** selects the number columns to add.
- Click a column header to sort the table. **Copy** copies the table, so that you can paste it into a spreadsheet.

### Labels with QR codes

To print labels for items, select the items, then select File → Print Labels… (Ctrl+P). The command is also in the right-click menu.

Each label shows a QR code, the UID and the description. You can also add up to 3 more fields, for example Serial Number and Location. The QR code contains only the UID, so it is small and easy to scan.

- **Labels** selects the label size. There are two sizes for label printers, with one label on each page. There are also three sheet layouts, the same as Avery 5160, L7160 and L7163 sheets.
- **Skip labels at the start** leaves empty positions on the first sheet. Use it for a sheet that you used before.
- The preview shows the first page.
- **Print…** opens the print dialog. **Save as PDF…** writes a PDF file.

When you print on a sheet, set the printer to "Actual size" or 100% scale. Otherwise the labels do not align with the sheet.

To find an item from its label, scan the QR code into the search box. A handheld scanner types the UID and presses Enter. AssetMgr then selects the item and clears the search box for the next scan. If the item is hidden, AssetMgr also shows the hidden items. You can also type a UID and press Enter.

### Print a list

To print a list of items, select File → Print List… (Ctrl+Shift+P). You can also save the list as a PDF file.

- **Title** shows at the top of the first page. At the start, it is the name of the database.
- **Items** selects the items to print:
  - **The items that the table shows:** the search box, the *Expiring only* filter, the hidden items setting and the sort order apply. AssetMgr prints the sub-items of collapsed rows too.
  - **The selected items**
  - **All items, also hidden items:** in the saved order.
- **Columns** selects the columns. At the start, AssetMgr selects the columns that the table shows. Drag a column to change the order.
- **Paper**, **Orientation** and **Text size** set the page. At the start, the orientation is Landscape if there are more than 5 columns.
- The preview shows one page. Use the arrow buttons to show the other pages.

The list has these features:

- Under the title: the date, the number of items, and the filter or the sort order that applies.
- Sub-items are indented below their parent. Hidden items are in italics.
- Dates in columns that track expiration have the expired and expiring colors. A legend explains the colors.
- The header row shows again at the top of each page. Each page has a page number.
- Multi-line text, such as Notes, prints in full.

### Backups

Before each save, AssetMgr copies the file into a folder next to it. For `lab.amdb`, the folder is `lab backups`. The name of each copy has the time when you saved that version, for example `lab 2026-12-14 21-05-00.amdb`.

- AssetMgr keeps the newest 10 copies. To change the number, set *Keep when saving* in Preferences → General. Set it to 0 (Off) to stop backups.
- If the file did not change since the newest copy, AssetMgr does not make a new copy.
- If AssetMgr cannot make a copy, it asks before it saves without one.

To go back to an earlier version, select File → Restore Backup…. Select a copy, then click **Restore**. **Show Folder** opens the backup folder.

AssetMgr puts the backup in the window, but the file does not change until you save. When you save, AssetMgr first makes a copy of the current file, so you can go back again.

To see what changed since a backup, select the backup, then click **Compare**. See [Compare two databases](#compare-two-databases).

### Compare two databases

File → Compare With shows the differences between the window and a database file. Select one of these files:

- **Saved File:** the file of this database. The result shows the changes that you did not save yet.
- **Backup…:** a backup of this database. The **Compare** button in File → Restore Backup… does the same.
- **Other Database…:** any `.amdb` file, for example a copy that another person changed.

At the start, the file is the old side and the window is the new side. **Swap** exchanges the two sides.

The result has these groups:

- **Added:** items that only the new side has.
- **Removed:** items that only the old side has. When a parent is removed, its sub-items are removed too, and each one shows.
- **Changed:** items that both sides have, with different values. Each changed field shows the old value and the new value. Expand the item to see its fields.
- **Columns:** columns that were added, removed, renamed or changed to a different type.

How AssetMgr compares:

- Items match by UID.
- A field changes if its value is different. 1 and 1.0 are the same number.
- A move to a different parent is a change ("Parent"). A move to a different position under the same parent is not a change.
- A change to the hidden flag is a change ("Hidden").
- Attachments: AssetMgr shows each attachment that was added, removed, renamed or changed. An embedded file changes when its content changes. A linked file changes when its path changes.
- AssetMgr does not compare the change history of the items.

Other details:

- The window stays open while you work. When you change the database, the result updates.
- To show an item in the table, double-click it.
- **Copy** copies the result as a table, with one row for each changed field. Paste it into a spreadsheet.

### Undo and redo

Undo and redo are in the Asset menu and the toolbar. The keys are ⌘Z and ⇧⌘Z on macOS, and Ctrl+Z and Ctrl+Y on Windows and Linux. Undo covers every change to the database:

- cell edits, add, delete, duplicate, move, indent, outdent, and drag and drop
- hide and unhide
- column changes: add, remove, change type, reorder, show, hide and import. If you undo the removal of a column, its values come back.

Details:

- Each action is one undo step, even if it changes many rows (for example, a drag of 5 items). The menu names the step, for example "Undo Delete 3 Items".
- When you undo a delete, AssetMgr restores the same UIDs. It selects the restored rows and expands them again.
- The window's unsaved-changes marker follows the history. If you undo back to the last save, the marker clears.
- AssetMgr keeps the history for the current session only, up to 500 steps. It clears the history when you open or create a database.
- AssetMgr saves changes to column widths, but you cannot undo them.
- AssetMgr never uses a UID again, even after you undo an add.

### Change history

AssetMgr records each change to an item in the item's history. The detail panel shows the history of the selected item, newest first, with the time, the name of the person, and the change.

AssetMgr records these changes:

- a field edit, with the old and the new value, for example "Vendor: “HPE” → “Dell”"
- the creation of an item, including items from a paste, an import or Duplicate ("Created as a copy of …")
- a move
- hide and unhide
- attachment changes: attach, link, remove, rename, update and embed
- a merge from Find Duplicates, with the values that the kept item did not take

Other details:

- The name is your login name. To use a different name, set *Name in change history* in Preferences → General.
- When you undo a change, AssetMgr also removes its history entry. When you redo the change, the entry comes back.
- AssetMgr saves the history in the `.amdb` file, with each item. A duplicate starts with its own history. It does not copy the history of the original.
- When you delete an item, its history goes with it. If you undo the delete, the history comes back.
- AssetMgr does not record column changes, such as a new column or a removed column.

To see the changes to all the items, select Asset → Change History… (⇧⌘Y). The window shows the newest changes first. It stays open while you work, and it shows new changes when they occur.

- Use **Who** to show the changes by one person.
- Use **From** and **To** to show the changes in a date range. The range includes both dates.
- Type in the search box to find text in the item, the UID or the change.
- Select **Selected items only** to show only the items that you selected in the main window.
- To show an item in the table, double-click its change.
- **Export…** writes the changes that the window shows to a CSV or Excel file. For an edit, the file also has the field, the old value and the new value in separate columns.
- The history of a deleted item is not in the window, because AssetMgr deletes it with the item.

### Drag and drop

Drag one or more selected rows to reorder or nest them. Their sub-items move with them.

- Drop **on a row** to make the items sub-items of that row. AssetMgr adds them at the end.
- Drop **on the line between two rows** to put the items there. On the line just below an expanded parent, the items become its first sub-items.
- Drop on the **empty space** below the list to move the items to the end of the top level.
- To expand a collapsed row, hold the pointer over it for a moment.
- AssetMgr does not let you drop an item into itself or into its own sub-items.
- When you drag more than one item, the items keep their order.

### Hiding rows

Select one or more rows, then select Asset → Hide. Hide is also in the toolbar and the right-click menu.

- When you hide an item, AssetMgr also hides its sub-items.
- **Asset → Show Hidden Items** shows hidden items again, dimmed and in italics. Then you can select them and select **Unhide**.
- When you unhide an item, AssetMgr also unhides any hidden parent above it. This makes sure that the item becomes visible.
- **Unhide All** unhides all items.
- AssetMgr saves the hidden flag in the database (`"hidden": true` on the item). It also keeps the *Show Hidden Items* setting between sessions.
- Search and the expiring filter do not show hidden items, unless *Show Hidden Items* is on.
- The status bar shows how many items are hidden.
- Exports include hidden items. In Excel, they are hidden rows that you can unhide.

### Menus, themes and preferences

- **Menus:** the menu bar is inside the window on every operating system, also on macOS. It has three menus:
  - **File:** database, backups and compare, export, import, printing, column definitions, Appearance
  - **Asset:** all item, view and filter commands
  - **Help**
- **Light and dark mode:** use File → Appearance, or the sun/moon button at the right end of the toolbar.
  - Select System, Light or Dark. Ctrl+Shift+D toggles between light and dark.
  - AssetMgr remembers your selection.
  - *System* follows the operating system setting while the app runs.
- **Preferences:** open them with File → Preferences…, Ctrl+, or the theme button menu. AssetMgr saves preferences for each user. It applies them when you click Apply or OK.
  - *Appearance:* theme, accent (selection) color, toolbar style, alternating row colors, and the highlight colors for expired and expiring items.
    - The toolbar styles are: icons only, text beside icons, and text under icons.
    - AssetMgr mutes the highlight colors automatically in dark mode. The Excel export also uses these colors.
  - *Font:* the system font or any installed font, and a size from 7 to 32 pt. A preview shows the result immediately.
    - Toolbar icons and column widths change size with the font.
    - AssetMgr saves column widths at the default font size. Thus a font change does not change the database.
  - *General:*
    - open the last database at startup
    - the number of days that counts as "expiring soon" (default 30)
    - notifications about expired items and overdue loans
    - the autocomplete settings
    - the name in the change history
    - the number of backups to keep when you save
  - *Restore Defaults* resets all preferences.
- **Icons:** the icons come from [Lucide](https://lucide.dev). The ISC license permits any use.
  - The SVG files and the license file are in `assetmgr/resources/icons/`.
  - AssetMgr changes the icon color for each theme.

### About and version information

Help → About AssetMgr shows the author's GitHub picture, the project path ([github.com/briansays/assetmgr](https://github.com/briansays/assetmgr)) and these values:

- **Version:** the version number of AssetMgr, for example `0.1.0`. If the commit has a version tag, for example `v0.1.0`, the tag follows in parentheses.
- **Build:** the short git commit hash, for example `f83bbb1`. If tracked files have changes that are not committed, AssetMgr adds `-dirty`. Without git information, the value is `unknown`.
- **System**, **Python**, **Qt** and **openpyxl:** the versions that AssetMgr runs with.

**Copy** copies the values, for example for a bug report.

AssetMgr gets the build values from the first of these sources that has them:

1. The environment variables `ASSETMGR_BUILD_HASH` and `ASSETMGR_BUILD_TAG`. Use them for a build without the `.git` folder.
2. git, when AssetMgr runs from a git checkout. The values follow each commit.
3. `assetmgr/_build_info.py`. The PyInstaller spec writes this file at each build of the standalone app, because the app has no `.git` folder. git ignores the file.

The smoke test of the build script also shows the build value, for example "AssetMgr 0.1.0 (build f83bbb1) smoke test OK".

### Export

- **CSV:** the export includes `Level` and `Parent UID` columns.
- **Excel:** the export uses Excel row groups, so you can collapse the hierarchy in Excel too. It also includes indentation, date cells, expiry colors, a frozen header row and an autofilter.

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
| Copy / copy rows | Ctrl+C / Ctrl+Alt+C |
| Paste / paste as new items | Ctrl+V / Ctrl+Shift+V |
| Find duplicates | Ctrl+Shift+F |
| Change history (all items) | Ctrl+Shift+Y |
| Print labels | Ctrl+P |
| Lend / return | Ctrl+L / Ctrl+Shift+L |
| Totals | Ctrl+Shift+T |
| Print list | Ctrl+Shift+P |

On macOS, Ctrl means ⌘.

## Standalone app: platform details

[README.md](README.md#build-a-standalone-app) shows the build commands. This section gives the details for each system.

### macOS

- The app registers the `.amdb` file type. To open a database, double-click it or drop it on the Dock icon.
- If the theme is *System*, the app follows macOS light and dark mode.
- Without `--sign`, the build has only an ad-hoc signature. On other Macs, Gatekeeper blocks the app until the user right-clicks the app and selects Open.

To hand out the app, sign and notarize it. You need an Apple Developer ID.

1. Store your notarization credentials in the keychain one time:

   ```bash
   xcrun notarytool store-credentials assetmgr-notary --apple-id <your Apple ID> --team-id <your team ID>
   ```

2. Build, sign and notarize:

   ```bash
   .venv/bin/python packaging/build.py --sign "Developer ID Application: <Name> (<TEAMID>)" --notarize assetmgr-notary
   ```

The build script then does these steps:

1. It signs every binary in the app, from the inside out, with the hardened runtime and `packaging/macos/entitlements.plist`.
2. It verifies the signature and runs the smoke test.
3. It makes the .dmg, signs it, sends it to Apple for notarization, and staples the ticket to it.
4. It asks Gatekeeper to check the app.

You can also set `ASSETMGR_SIGN_IDENTITY` and `ASSETMGR_NOTARY_PROFILE` instead of the two options. To test signing without a Developer ID, use `--sign -`. This makes an ad-hoc signature with the hardened runtime, which works only on your Mac.

### Windows

- The .exe has the AssetMgr icon. Its Properties → Details tab shows the product name and version.
- `--installer` also makes an installer, `dist/AssetMgr-<version>-windows-<arch>-setup.exe`. It needs [Inno Setup](https://jrsoftware.org/isinfo.php) 6.3 or later. The installer script is `packaging/windows/AssetMgr.iss`. The installer:
  - installs AssetMgr for the current user or for all users (the user selects)
  - adds a Start menu shortcut, and a desktop shortcut if the user selects it
  - registers the `.amdb` file type, so a double-click on a database opens it in AssetMgr
  - adds an uninstaller in Settings → Apps
- `packaging/windows/test_installer.ps1` tests an installer. The GitHub Actions workflow runs it after each Windows build. The script does these steps:
  1. It installs AssetMgr silently for the current user.
  2. It checks the files, the shortcuts and the registry entries.
  3. It opens `examples/sample.amdb` in the installed app.
  4. It uninstalls AssetMgr and checks that the uninstaller removed everything.

  You can also run the script on a Windows PC:

  ```bat
  pwsh packaging\windows\test_installer.ps1 -Installer dist\AssetMgr-<version>-windows-x64-setup.exe
  ```

- Without an installer, the build does not register the `.amdb` file type. To open a database, start AssetMgr and use File → Open. You can also drop the `.amdb` file on `AssetMgr.exe`.
- Without `--sign`, the build has no signature. Windows SmartScreen can show a warning the first time a user starts it or the installer. To prevent the warning, sign with a code-signing certificate:

  ```bat
  .venv\Scripts\python packaging\build.py --installer --sign "<certificate subject name>"
  ```

  The build script signs `AssetMgr.exe` and the installer with `signtool` from the Windows SDK. Use `--sign auto` to let `signtool` select the certificate.

### Linux

- The folder or archive contains `install.sh`. This script adds AssetMgr to the application menu and opens `.amdb` files with AssetMgr. It installs for the current user only, and it does not need root.
  - Run `./install.sh` in the folder where you unpacked AssetMgr.
  - If you move the folder, run `install.sh` again from the new place.
  - To remove the menu entry, run `./install.sh --uninstall`.
- Build on the oldest Linux release that you want to support. The app needs a glibc version that is the same as, or newer than, the glibc on the build system.
- Qt needs some system libraries. Most desktop systems already have them. On a minimal Debian or Ubuntu system, install them with this command:

  ```bash
  sudo apt install libegl1 libgl1 libxcb-cursor0 libxcb-icccm4 libxcb-keysyms1 libxcb-shape0 libxcb-xkb1 libxkbcommon-x11-0
  ```

  We tested the build on Debian 12 (arm64), in headless mode and on X11. On a Wayland desktop, Qt uses XWayland.
- On Linux, the folder build is about 150 MB, and each archive is about 58 MB.

### App icon

`packaging/make_icon.py` makes the app icon (Lucide "boxes") for all three systems. To change the icon, edit this script and run it again.

## File format

A database is one JSON file (`.amdb`). It contains the column definitions and a **flat** list of items in tree order. Each item records the UID of its `parent`:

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
                      "sha256": "…", "data": "<base64>"}],
     "history": [{"at": "2026-12-14T21:05:00", "by": "brian", "what": "edit",
                  "field": "status", "old": "Active", "new": "Retired"}]}
  ]
}
```

- The keys in `values` are column keys.
- Dates use the ISO format `YYYY-MM-DD`.
- `history` is optional. Its entries are in time order, oldest first. Each entry has `at` (the time), `by` (the name) and `what` (the type of change), plus the details of the change.
- A save is atomic. AssetMgr writes a temporary file, then renames it.
- Backups are copies of the file in the folder "<name> backups" next to it.

## Layout

```
assetmgr/model.py             Database, Item, ColumnDef, load/save, expiry (no Qt)
assetmgr/exporters.py         CSV / Excel export
assetmgr/importers.py         CSV / Excel import: read, map columns, plan, apply (no Qt)
assetmgr/clipboard.py         copy and paste text: tab-separated cells, header detection (no Qt)
assetmgr/history.py           change history: describe, collect, filter, export (no Qt)
assetmgr/qrcode.py            QR code encoder for labels (no Qt)
assetmgr/loans.py             loan columns and values (no Qt)
assetmgr/totals.py            counts and sums by group (no Qt)
assetmgr/build_info.py        git commit and version tag for About (no Qt)
assetmgr/compare.py           differences between two databases (no Qt)
assetmgr/report.py            HTML for a printed list of items (no Qt)
assetmgr/alerts.py            expired items and overdue loans to notify about (no Qt)
assetmgr/ui/tree_model.py     QAbstractItemModel + search/expiry filter proxy
assetmgr/ui/tree_view.py      tree view with drag-and-drop reorder/nest
assetmgr/ui/undo.py           undo/redo: records the primitive steps of each action
assetmgr/ui/delegate.py       cell editors for each type, sub-item count painting
assetmgr/ui/columns_dialog.py Manage Columns dialog
assetmgr/ui/main_window.py    main window: menus, toolbar, actions
assetmgr/ui/autocomplete.py   column-value suggestions for editors
assetmgr/ui/detail_panel.py   details dock: fields, multi-item edit, notes, attachments
assetmgr/ui/import_dialog.py  column mapping and preview for imports
assetmgr/ui/duplicates_dialog.py  Find Duplicates dialog
assetmgr/ui/history_dialog.py     Change History window
assetmgr/ui/labels.py             label layouts, drawing, Print Labels dialog
assetmgr/ui/backups_dialog.py     Restore Backup dialog
assetmgr/ui/lend_dialog.py        Lend dialog
assetmgr/ui/totals_dialog.py      Totals dialog
assetmgr/ui/compare_dialog.py     Compare Databases window
assetmgr/ui/report_dialog.py      Print List dialog: preview, print, PDF
assetmgr/ui/notifier.py           tray icon and notifications
assetmgr/ui/about_dialog.py       About window: picture, GitHub path, build
assetmgr/ui/theme.py          palettes, fonts, accent/expiry colors, themed SVG icons
assetmgr/ui/settings.py       AppSettings: user preferences saved with QSettings
assetmgr/ui/preferences.py    Preferences window
assetmgr/resources/icons/     Lucide SVGs + LICENSE-lucide.txt
assetmgr/resources/github-avatar.png  the author's GitHub picture for About
packaging/                    PyInstaller spec, build script, signing, icon generator
packaging/windows/            Inno Setup installer script
packaging/macos/              hardened-runtime entitlements
packaging/linux/              install.sh and icon for the Linux menu
```

## Next ideas

- Merge changes from another database: in the Compare window, copy selected differences into this database.
- Remind the borrower: write an email with the overdue items of a person.
- Group the printed list by a column, for example Location, with a subtotal for each group.
