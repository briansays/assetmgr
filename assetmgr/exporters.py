"""CSV and Excel export of an AssetMgr database."""

from __future__ import annotations

import csv
import datetime as dt
import os
from pathlib import Path

from .model import ColumnDef, ColumnType, Database, ExpiryStatus

LEVEL_HEADER = "Level"
PARENT_HEADER = "Parent UID"
ATTACHMENTS_HEADER = "Attachments"


def _has_attachments(db: Database) -> bool:
    return any(it.attachments for it in db.items.values())


def _attachment_names(item) -> str:
    return "; ".join(a.name for a in item.attachments)


def _columns(db: Database, visible_only: bool) -> list[ColumnDef]:
    return db.visible_columns() if visible_only else list(db.columns)


def export_csv(db: Database, path: str | os.PathLike[str], visible_only: bool = False) -> int:
    """Write every item as one row, in tree order.  Returns the row count.

    ``Level`` (0 = top level) and ``Parent UID`` columns keep the hierarchy.
    """
    cols = _columns(db, visible_only)
    atts = _has_attachments(db)
    rows = 0
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow([LEVEL_HEADER, PARENT_HEADER] + [c.label for c in cols]
                   + ([ATTACHMENTS_HEADER] if atts else []))
        for item, depth in db.walk():
            w.writerow(
                [depth, item.parent or ""]
                + [c.format(db.get_value(item, c.key)) for c in cols]
                + ([_attachment_names(item)] if atts else [])
            )
            rows += 1
    return rows


def export_xlsx(db: Database, path: str | os.PathLike[str], visible_only: bool = False,
                expired_color: str = "#F8CBAD", expiring_color: str = "#FFE699") -> int:
    """Write an .xlsx workbook with Excel row grouping mirroring the hierarchy.

    Colors are ``#RRGGBB`` strings for highlighting expired / expiring dates.
    """
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    cols = _columns(db, visible_only)
    wb = Workbook()
    ws = wb.active
    ws.title = "Assets"
    ws.sheet_properties.outlinePr.summaryBelow = False  # parent row sits above its group

    atts = _has_attachments(db)
    headers = [LEVEL_HEADER, PARENT_HEADER] + [c.label for c in cols] \
        + ([ATTACHMENTS_HEADER] if atts else [])
    ws.append(headers)
    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill("solid", fgColor="305496")
    for cell in ws[1]:
        cell.font = header_font
        cell.fill = header_fill
    ws.freeze_panes = "C2"

    expired_fill = PatternFill("solid", fgColor=expired_color.lstrip("#").upper())
    soon_fill = PatternFill("solid", fgColor=expiring_color.lstrip("#").upper())
    first_data_col = 3
    widths = [len(h) for h in headers]

    rows = 0
    for item, depth in db.walk():
        r = ws.max_row + 1
        ws.cell(r, 1, depth)
        ws.cell(r, 2, item.parent or None)
        status = db.expiry_status(item)
        for i, col in enumerate(cols):
            v = db.get_value(item, col.key)
            if col.type is ColumnType.DATE and v:
                try:
                    v = dt.date.fromisoformat(v)
                except ValueError:
                    pass
            elif col.type is ColumnType.BOOL and v is not None:
                v = "Yes" if v else "No"
            cell = ws.cell(r, first_data_col + i, v)
            if isinstance(v, dt.date):
                cell.number_format = "yyyy-mm-dd"
            if i == 0 and depth:
                cell.alignment = Alignment(indent=min(depth * 2, 15))
            elif col.multiline and isinstance(v, str) and "\n" in v:
                cell.alignment = Alignment(wrap_text=True, vertical="top")
            if col.track_expiry and status is not None and v:
                cell.fill = expired_fill if status is ExpiryStatus.EXPIRED else soon_fill
            text_len = len(str(v)) if v is not None else 0
            if i == 0:
                text_len += depth * 2
            widths[first_data_col - 1 + i] = max(widths[first_data_col - 1 + i], text_len)
        if atts and item.attachments:
            ws.cell(r, first_data_col + len(cols), _attachment_names(item))
        if depth:
            ws.row_dimensions[r].outline_level = min(depth, 7)  # Excel max is 7
        if db.is_effectively_hidden(item.uid):
            ws.row_dimensions[r].hidden = True  # still exported; unhide in Excel
        if db.child_count(item.uid):
            ws.cell(r, first_data_col).font = Font(bold=True)
        rows += 1

    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = min(max(w + 2, 8), 60)
    ws.auto_filter.ref = ws.dimensions

    Path(path).parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return rows
