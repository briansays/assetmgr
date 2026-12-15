"""Import items from CSV or Excel files.

Reading (:func:`read_table`), deciding what goes where (:func:`suggest_mapping`,
:func:`build_plan`) and applying (:func:`apply_plan`) are separate, so the
UI can preview a plan before anything changes, and apply it as one undoable step.

Files written by AssetMgr's own CSV/Excel export round-trip: their ``UID``,
``Level`` and ``Parent UID`` columns rebuild the hierarchy.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import re
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable

from .exporters import ATTACHMENTS_HEADER, LEVEL_HEADER, PARENT_HEADER
from .model import UID_KEY, ColumnDef, ColumnType, Database
MAX_WARNINGS = 200


class ImportError_(Exception):
    """A file that cannot be read as a table."""


@dataclass
class Table:
    headers: list[str]
    rows: list[list[Any]]
    sheet: str | None = None
    sheets: list[str] = field(default_factory=list)

    def column(self, i: int) -> list[Any]:
        return [r[i] if i < len(r) else None for r in self.rows]


# --------------------------------------------------------------------- reading
def read_table(path: str | Path, sheet: str | None = None) -> Table:
    p = Path(path)
    if p.suffix.lower() in (".xlsx", ".xlsm"):
        return _read_xlsx(p, sheet)
    return _read_csv(p)


def _read_csv(path: Path) -> Table:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    try:
        dialect = csv.Sniffer().sniff(text[:8192], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    rows = [r for r in csv.reader(io.StringIO(text), dialect)]
    return _to_table(rows)


def _read_xlsx(path: Path, sheet: str | None) -> Table:
    from openpyxl import load_workbook

    try:
        wb = load_workbook(path, read_only=True, data_only=True)
    except Exception as e:  # openpyxl raises many types for bad files
        raise ImportError_(f"not a readable Excel workbook: {e}") from e
    try:
        names = wb.sheetnames
        ws = wb[sheet] if sheet in names else wb.active
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
        table = _to_table(rows)
        table.sheet, table.sheets = ws.title, names
        return table
    finally:
        wb.close()


def _blank(v: Any) -> bool:
    return v is None or (isinstance(v, str) and not v.strip())


def _to_table(rows: list[list[Any]]) -> Table:
    rows = [r for r in rows if not all(_blank(v) for v in r)]
    if not rows:
        raise ImportError_("the file has no data")
    header_row, data = rows[0], rows[1:]
    width = max(len(r) for r in rows)
    headers, seen = [], set()
    for i in range(width):
        h = header_row[i] if i < len(header_row) else None
        h = str(h).strip() if not _blank(h) else f"Column {i + 1}"
        base, n = h, 2
        while h.lower() in seen:
            h, n = f"{base} ({n})", n + 1
        seen.add(h.lower())
        headers.append(h)
    data = [list(r) + [None] * (width - len(r)) for r in data]
    # Drop columns that are empty and have no real header.
    keep = [i for i in range(width)
            if not headers[i].startswith("Column ") or any(not _blank(r[i]) for r in data)]
    return Table([headers[i] for i in keep], [[r[i] for i in keep] for r in data])


# --------------------------------------------------------------------- mapping
class Target(str, Enum):
    IGNORE = "ignore"
    UID = "uid"
    LEVEL = "level"
    PARENT = "parent"
    COLUMN = "column"   # an existing column (see ColumnMapping.key)
    NEW = "new"         # a new column (see ColumnMapping.new_label / new_type)


@dataclass
class ColumnMapping:
    target: Target
    key: str | None = None            # for COLUMN
    new_label: str = ""               # for NEW
    new_type: ColumnType = ColumnType.TEXT
    new_multiline: bool = False


def _cell_text(v: Any) -> str:
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    if isinstance(v, dt.datetime):
        return v.date().isoformat() if v.time() == dt.time() else v.isoformat(" ")
    if isinstance(v, dt.date):
        return v.isoformat()
    return str(v).strip()


def detect_type(values: list[Any]) -> tuple[ColumnType, bool]:
    """Guess a column type (and whether text is multi-line) from sample values."""
    vals = [v for v in values if not _blank(v)]
    if not vals:
        return ColumnType.TEXT, False
    if all(isinstance(v, (int, float)) and not isinstance(v, bool) or _is_number(v) for v in vals):
        return ColumnType.NUMBER, False
    if all(isinstance(v, (dt.date, dt.datetime)) or _is_iso_date(v) for v in vals):
        return ColumnType.DATE, False
    multiline = any("\n" in str(v) for v in vals)
    return ColumnType.TEXT, multiline


_THOUSANDS = re.compile(r"^[+-]?\d{1,3}(,\d{3})+(\.\d+)?$")


def _number_text(s: str) -> str:
    """Drop thousands separators ("1,234.5" -> "1234.5"); leave anything else as is."""
    s = s.strip()
    return s.replace(",", "") if _THOUSANDS.match(s) else s


def _is_number(v: Any) -> bool:
    if not isinstance(v, str):
        return False
    try:
        float(_number_text(v))
        return True
    except ValueError:
        return False


def _is_iso_date(v: Any) -> bool:
    if not isinstance(v, str):
        return False
    try:
        dt.date.fromisoformat(v.strip())
        return True
    except ValueError:
        return False


# Common spreadsheet headers for the default columns (matched case-insensitively).
SYNONYMS = {
    "description": ["name", "item", "asset", "asset name", "item name", "title", "desc"],
    "item_type": ["type", "category", "kind", "class"],
    "vendor": ["manufacturer", "make", "brand", "supplier", "mfr"],
    "part_number": ["part", "part no", "part #", "p/n", "pn", "model", "model number", "sku"],
    "serial_number": ["serial", "serial no", "serial #", "s/n", "sn"],
    "version": ["firmware", "release", "ver"],
    "status": ["state", "condition"],
    "location": ["site", "room", "rack", "where"],
    "expiration": ["expires", "expiry", "expiration date", "expiry date", "end date",
                   "renewal date", "valid until"],
    "notes": ["note", "comments", "comment", "remarks"],
    UID_KEY: ["id", "asset id", "asset tag"],
}


def suggest_mapping(db: Database, table: Table) -> list[ColumnMapping]:
    by_name: dict[str, str] = {}
    for c in db.columns:
        by_name.setdefault(c.label.strip().lower(), c.key)
        by_name.setdefault(c.key.lower(), c.key)
    for key, names in SYNONYMS.items():  # exact labels above take precedence
        if db.column(key) is not None:
            for n in names:
                by_name.setdefault(n, key)
    out = []
    for i, h in enumerate(table.headers):
        name = h.strip().lower()
        if name == LEVEL_HEADER.lower():
            out.append(ColumnMapping(Target.LEVEL))
        elif name == PARENT_HEADER.lower():
            out.append(ColumnMapping(Target.PARENT))
        elif name == ATTACHMENTS_HEADER.lower():
            out.append(ColumnMapping(Target.IGNORE))  # names only; files are not in exports
        elif by_name.get(name) == UID_KEY:
            out.append(ColumnMapping(Target.UID))
        elif name in by_name:
            out.append(ColumnMapping(Target.COLUMN, key=by_name[name]))
        else:
            t, multi = detect_type(table.column(i)[:500])
            out.append(ColumnMapping(Target.NEW, new_label=h, new_type=t, new_multiline=multi))
    return out


# ------------------------------------------------------------------------ plan
@dataclass
class PlannedRow:
    key: int                 # row number in the file (1 = first data row)
    parent_key: int | None   # key of the parent row, or None for top level
    uid: str | None          # UID to keep, or None for a new one
    values: dict[str, Any]


@dataclass
class ImportPlan:
    new_columns: list[ColumnDef]
    rows: list[PlannedRow]
    warnings: list[str]
    hierarchy: str           # "parent", "level" or "flat"
    skipped_warnings: int = 0

    @property
    def nested(self) -> int:
        return sum(1 for r in self.rows if r.parent_key is not None)


def build_plan(db: Database, table: Table, mapping: list[ColumnMapping],
               keep_uids: bool = True) -> ImportPlan:
    warnings: list[str] = []
    skipped = 0

    def warn(msg: str) -> None:
        nonlocal skipped
        if len(warnings) < MAX_WARNINGS:
            warnings.append(msg)
        else:
            skipped += 1

    # Columns: existing ones, and new ones with unique keys.
    taken = {c.key for c in db.columns}
    new_columns: list[ColumnDef] = []
    targets: dict[int, ColumnDef] = {}
    for i, m in enumerate(mapping):
        if m.target is Target.COLUMN and m.key and db.column(m.key):
            targets[i] = db.column(m.key)
        elif m.target is Target.NEW:
            label = (m.new_label or table.headers[i]).strip() or table.headers[i]
            base = db.unique_column_key(label)
            key, n = base, 2
            while key in taken:
                key, n = f"{base}_{n}", n + 1
            taken.add(key)
            col = ColumnDef(key, label, m.new_type,
                            multiline=m.new_multiline and m.new_type is ColumnType.TEXT)
            new_columns.append(col)
            targets[i] = col
    uid_i = next((i for i, m in enumerate(mapping) if m.target is Target.UID), None)
    level_i = next((i for i, m in enumerate(mapping) if m.target is Target.LEVEL), None)
    parent_i = next((i for i, m in enumerate(mapping) if m.target is Target.PARENT), None)
    hierarchy = ("parent" if parent_i is not None and uid_i is not None
                 else "level" if level_i is not None else "flat")

    rows: list[PlannedRow] = []
    file_uid_to_key: dict[str, int] = {}
    used_uids: set[str] = set()
    level_stack: list[int] = []  # key of the last row seen at each depth

    for n, raw in enumerate(table.rows, start=1):
        values: dict[str, Any] = {}
        for i, col in targets.items():
            v = raw[i]
            if _blank(v):
                continue
            src = v if col.type in (ColumnType.NUMBER, ColumnType.DATE) and \
                not isinstance(v, str) else _cell_text(v)
            if col.type is ColumnType.NUMBER and isinstance(src, str):
                src = _number_text(src)
            try:
                values[col.key] = col.coerce(src)
            except (ValueError, TypeError):
                warn(f"Row {n}, {col.label}: “{_cell_text(v)}” is not a valid "
                     f"{col.type.value}; left empty.")
        file_uid = _cell_text(raw[uid_i]) if uid_i is not None and not _blank(raw[uid_i]) else None
        if not values and file_uid is None:
            continue  # nothing to import on this row

        parent_key: int | None = None
        if hierarchy == "parent":
            p = raw[parent_i]
            if not _blank(p):
                pk = file_uid_to_key.get(_cell_text(p))
                if pk is None:
                    warn(f"Row {n}: parent “{_cell_text(p)}” is not an earlier row; "
                         "imported at the top level.")
                else:
                    parent_key = pk
        elif hierarchy == "level":
            lv_raw = raw[level_i]
            try:
                level = max(0, int(float(lv_raw))) if not _blank(lv_raw) else 0
            except (TypeError, ValueError):
                warn(f"Row {n}: level “{_cell_text(lv_raw)}” is not a number; using 0.")
                level = 0
            if level > len(level_stack):
                warn(f"Row {n}: level {level} skips a level; placed at {len(level_stack)}.")
                level = len(level_stack)
            del level_stack[level:]
            parent_key = level_stack[-1] if level_stack else None
            level_stack.append(n)

        keep = None
        if file_uid is not None:
            if file_uid in file_uid_to_key:
                warn(f"Row {n}: UID “{file_uid}” appears more than once; given a new UID.")
            else:
                file_uid_to_key[file_uid] = n
                if keep_uids and file_uid not in db.items and file_uid not in used_uids:
                    keep = file_uid
                    used_uids.add(file_uid)
        rows.append(PlannedRow(n, parent_key, keep, values))

    return ImportPlan(new_columns, rows, warnings, hierarchy, skipped)


def apply_plan(plan: ImportPlan,
               add_columns: Callable[[list[ColumnDef]], None],
               add_item: Callable[[str | None, dict[str, Any], str | None], str],
               root: str | None = None) -> list[str]:
    """Create the plan's columns and items; returns the UIDs of all new items.

    ``add_item(parent_uid, values, uid)`` must return the new item's UID.
    ``root`` is the item to import under (``None`` = top level).
    """
    if plan.new_columns:
        add_columns(plan.new_columns)
    uid_for_key: dict[int, str] = {}
    created = []
    for r in plan.rows:
        parent = uid_for_key.get(r.parent_key, root) if r.parent_key is not None else root
        uid = add_item(parent, r.values, r.uid)
        uid_for_key[r.key] = uid
        created.append(uid)
    return created


def import_into(db: Database, path: str | Path, keep_uids: bool = True) -> ImportPlan:
    """Non-interactive import with the suggested mapping (used by tests/scripts)."""
    table = read_table(path)
    plan = build_plan(db, table, suggest_mapping(db, table), keep_uids)
    apply_plan(plan,
               lambda cols: [db.add_column(c) for c in cols],
               lambda parent, values, uid: db.add_item(parent, None, values, uid=uid).uid)
    return plan
