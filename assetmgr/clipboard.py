"""Clipboard text for copy and paste (no Qt).

AssetMgr copies cells as tab-separated text, which every spreadsheet reads.
A cell that contains a tab, a line break or a double quote is quoted, the way
Excel and Google Sheets copy such cells, so multi-line notes survive.
"""

from __future__ import annotations

import csv
import io
from typing import Any

from .model import UID_KEY, ColumnDef, ColumnType


def cell_text(col: ColumnDef, value: Any) -> str:
    """Text for one cell. Unlike ``ColumnDef.format``, numbers keep every digit."""
    if value is None:
        return ""
    if col.type is ColumnType.NUMBER and isinstance(value, (int, float)) \
            and not isinstance(value, bool):
        return str(value)  # the shortest text that reads back as the same number
    return col.format(value)


def to_tsv(rows: list[list[str]]) -> str:
    buf = io.StringIO()
    csv.writer(buf, delimiter="\t", lineterminator="\n").writerows(rows)
    return buf.getvalue()


def parse_tsv(text: str) -> list[list[str]]:
    """Rows of cells from clipboard text.

    Only the final line break is dropped: an empty last cell, as in
    "5\\n\\n", is still a cell.
    """
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if text == "":
        return []
    if "\t" not in text and '"' not in text:
        if text.endswith("\n"):
            text = text[:-1]
        return [[line] for line in text.split("\n")]  # one column: a cell per line
    return [row or [""] for row in csv.reader(io.StringIO(text), delimiter="\t")]


def parse_cell(col: ColumnDef, text: str) -> Any:
    """The stored value for pasted ``text``. Raises ValueError if it does not fit."""
    if col.type is ColumnType.NUMBER:
        from .importers import _number_text  # accepts "1,200.50"
        return col.coerce(_number_text(text) if text.strip() else text)
    return col.coerce(text)


def header_mapping(row: list[str], columns: list[ColumnDef]) -> dict[int, str] | None:
    """If ``row`` looks like a header row, map its positions to column keys.

    A row is a header when at least half of its non-empty cells name a column
    (by label or key, case ignored) and at least one does.
    """
    names: dict[str, str] = {}
    for c in columns:
        names.setdefault(c.label.strip().casefold(), c.key)
        names.setdefault(c.key.casefold(), c.key)
    filled = [(i, cell.strip().casefold()) for i, cell in enumerate(row) if cell.strip()]
    hits = {i: names[name] for i, name in filled if name in names}
    if not hits or len(hits) * 2 < len(filled):
        return None
    return hits


def is_writable(col: ColumnDef | None) -> bool:
    return col is not None and col.key != UID_KEY
