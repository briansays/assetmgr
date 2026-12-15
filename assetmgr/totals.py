"""Counts and sums of items, grouped by the value of a column (no Qt)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable

from .model import ColumnType, Database

EMPTY = "(empty)"
ALL, TOP_LEVEL, NO_SUB_ITEMS = "all", "top", "leaves"


@dataclass
class TotalRow:
    group: str
    count: int = 0
    sums: dict[str, float] = field(default_factory=dict)


def items_in_scope(db: Database, scope: str = ALL, only: Iterable[str] | None = None) -> list[str]:
    """UIDs in tree order. ``scope``: ALL, TOP_LEVEL or NO_SUB_ITEMS (avoids
    counting a parent and its parts twice). ``only`` limits it to those UIDs."""
    keep = set(only) if only is not None else None
    out = []
    for item, _depth in db.walk():
        if keep is not None and item.uid not in keep:
            continue
        if scope == TOP_LEVEL and item.parent is not None:
            continue
        if scope == NO_SUB_ITEMS and db.child_count(item.uid):
            continue
        out.append(item.uid)
    return out


def number_columns(db: Database) -> list[str]:
    return [c.key for c in db.columns if c.type is ColumnType.NUMBER]


def compute_totals(db: Database, uids: Iterable[str], group_key: str | None,
                   sum_keys: list[str]) -> tuple[list[TotalRow], TotalRow]:
    """One row per value of ``group_key`` (None: no groups), and the grand total.

    Groups are sorted by name, with the empty group last. Text that differs
    only in case or spaces is one group, shown as it is first written.
    """
    col = db.column(group_key) if group_key else None
    groups: dict[str, TotalRow] = {}
    total = TotalRow("Total", 0, {k: 0.0 for k in sum_keys})
    for uid in uids:
        item = db.items[uid]
        if col is None:
            label = "All items"
        else:
            v = db.get_value(item, col.key)
            label = EMPTY if v in (None, "") else " ".join(col.format(v).split())
        key = label.casefold()
        row = groups.get(key)
        if row is None:
            row = groups[key] = TotalRow(label, 0, {k: 0.0 for k in sum_keys})
        row.count += 1
        total.count += 1
        for k in sum_keys:
            v = item.values.get(k)
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                row.sums[k] += v
                total.sums[k] += v
    rows = sorted(groups.values(), key=lambda r: (r.group == EMPTY, r.group.casefold()))
    return rows, total
