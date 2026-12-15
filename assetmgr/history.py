"""Change history across items: describe, collect, filter and export (no Qt).

Each item keeps its own history (``Item.history``, oldest first). The entries
are written by ``AssetTreeModel._note``. An entry is a dict with ``at`` (ISO
time, seconds), ``by`` (a name), ``what`` (the kind of change) and details.
"""

from __future__ import annotations

import csv
import datetime as dt
import os
from dataclasses import dataclass
from typing import Any, Iterable

from .model import ColumnDef, Database

HISTORY_HEADERS = ["When", "Who", "UID", "Item", "Change", "Kind", "Field", "Old Value",
                   "New Value"]


def _short(col: ColumnDef | None, value: Any) -> str:
    if value is None or value == "":
        return "(empty)"
    text = col.format(value) if col else str(value)
    first = text.split("\n", 1)[0]
    if len(first) > 60:
        first = first[:57] + "…"
    elif first != text:
        first += " …"
    return f"“{first}”"


def describe_change(db, e: dict[str, Any]) -> str:
    """One history entry in words, e.g. 'Vendor: “HPE” → “Dell”'."""
    what = e.get("what")

    def name_of(uid: str | None) -> str:
        if uid is None:
            return "the top level"
        it = db.items.get(uid)
        return (it.values.get("description") or uid) if it else f"{uid} (deleted)"

    if what == "edit":
        col = db.column(e.get("field", ""))
        label = col.label if col else f"{e.get('field')} (removed column)"
        return f"{label}: {_short(col, e.get('old'))} → {_short(col, e.get('new'))}"
    if what == "create":
        src = e.get("source")
        return f"Created as a copy of {name_of(src)}" if src else "Created"
    if what == "move":
        if e.get("from_parent") == e.get("to_parent"):
            return "Moved to a new position in the same parent"
        return f"Moved from {name_of(e.get('from_parent'))} to {name_of(e.get('to_parent'))}"
    simple = {"hide": "Hidden", "unhide": "Unhidden"}
    if what in simple:
        return simple[what]
    name = f"“{e.get('name', '')}”"
    files = {"attach": f"Attached {name}", "link": f"Linked {name}",
             "detach": f"Removed attachment {name}", "update": f"Updated attachment {name}",
             "embed": f"Embedded a copy of {name}"}
    if what in files:
        return files[what]
    if what == "lend":
        text = f"Lent to {e.get('to')}"
        if e.get("due"):
            text += f", due {e.get('due')}"
        if e.get("note"):
            text += f" ({e.get('note')})"
        return text
    if what == "return":
        text = f"Returned by {e.get('by_person')}" if e.get("by_person") else "Returned"
        if e.get("note"):
            text += f" ({e.get('note')})"
        return text
    if what == "merge":
        src = f"{e.get('source')} “{e.get('source_name')}”" if e.get("source_name") \
            else str(e.get("source"))
        text = f"Merged {src} into this item"
        kept = e.get("kept") or {}
        if kept:
            parts = []
            for key, value in kept.items():
                col = db.column(key)
                parts.append(f"{col.label if col else key} {_short(col, value)}")
            text += "; kept this item's value instead of " + ", ".join(parts)
        return text
    if what == "rename":
        return f"Renamed attachment “{e.get('old')}” to “{e.get('new')}”"
    return str(what)


@dataclass
class HistoryRow:
    at: str          # ISO time
    by: str
    uid: str
    item: str        # the item's description, or its UID
    change: str      # describe_change() text
    entry: dict[str, Any]

    @property
    def date(self) -> dt.date | None:
        try:
            return dt.date.fromisoformat(self.at[:10])
        except ValueError:
            return None


def collect(db: Database, uids: Iterable[str] | None = None) -> list[HistoryRow]:
    """History rows of ``uids`` (default: all items), newest first.

    Deleted items take their history with them, so they are not included.
    """
    rows = []
    for uid in (db.items if uids is None else uids):
        item = db.items.get(uid)
        if item is None:
            continue
        name = item.values.get("description") or uid
        for e in item.history:
            rows.append(HistoryRow(str(e.get("at", "")), str(e.get("by", "")), uid, name,
                                   describe_change(db, e), e))
    # Same second: keep the order in which the changes happened.
    order = {id(r.entry): i for i, r in enumerate(rows)}
    rows.sort(key=lambda r: (r.at, order[id(r.entry)]), reverse=True)
    return rows


def people(rows: Iterable[HistoryRow]) -> list[str]:
    return sorted({r.by for r in rows if r.by}, key=str.casefold)


def filter_rows(rows: Iterable[HistoryRow], person: str = "", start: dt.date | None = None,
                end: dt.date | None = None, text: str = "") -> list[HistoryRow]:
    """Rows by ``person`` ("" = anyone), dated ``start``..``end`` (both included,
    None = open), whose who, UID, item or change text contains ``text``."""
    needle = " ".join(text.split()).casefold()
    out = []
    for r in rows:
        if person and r.by != person:
            continue
        d = r.date
        if (start or end) and d is None:
            continue
        if start and d < start or end and d > end:
            continue
        if needle and needle not in f"{r.by}\n{r.uid}\n{r.item}\n{r.change}".casefold():
            continue
        out.append(r)
    return out


def _cells(db: Database, r: HistoryRow) -> list[Any]:
    e = r.entry
    field, old, new = "", "", ""
    if e.get("what") == "edit":
        col = db.column(e.get("field", ""))
        field = col.label if col else str(e.get("field", ""))
        old = "" if e.get("old") is None else (col.format(e["old"]) if col else str(e["old"]))
        new = "" if e.get("new") is None else (col.format(e["new"]) if col else str(e["new"]))
    elif e.get("what") == "rename":
        old, new = str(e.get("old", "")), str(e.get("new", ""))
    return [r.at.replace("T", " "), r.by, r.uid, r.item, r.change, str(e.get("what", "")),
            field, old, new]


def export_history_csv(db: Database, rows: list[HistoryRow],
                       path: str | os.PathLike[str]) -> int:
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(HISTORY_HEADERS)
        for r in rows:
            w.writerow(_cells(db, r))
    return len(rows)


def export_history_xlsx(db: Database, rows: list[HistoryRow],
                        path: str | os.PathLike[str]) -> int:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    wb = Workbook()
    ws = wb.active
    ws.title = "History"
    ws.append(HISTORY_HEADERS)
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="305496")
    ws.freeze_panes = "A2"
    widths = [len(h) for h in HISTORY_HEADERS]
    for r in rows:
        cells = _cells(db, r)
        try:
            cells[0] = dt.datetime.fromisoformat(r.at)
        except ValueError:
            pass
        ws.append(cells)
        if isinstance(cells[0], dt.datetime):
            ws.cell(ws.max_row, 1).number_format = "yyyy-mm-dd hh:mm:ss"
        for i, v in enumerate(cells):
            widths[i] = max(widths[i], 19 if i == 0 else min(60, len(str(v))))
    from openpyxl.utils import get_column_letter
    for i, wdt in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = wdt + 2
    if rows:
        ws.auto_filter.ref = ws.dimensions
    wb.save(path)
    return len(rows)
