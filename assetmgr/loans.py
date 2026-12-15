"""Lending items to people: the loan columns and their values (no Qt)."""

from __future__ import annotations

import datetime as dt

from .model import ColumnDef, ColumnType, Database, Item

LOANED_TO = "loaned_to"
LOANED_ON = "loaned_on"
LOAN_DUE = "loan_due"


def loan_columns() -> list[ColumnDef]:
    """The columns that a loan uses. The due date tracks expiry, so an overdue
    loan shows as expired."""
    return [ColumnDef(LOANED_TO, "Loaned To", ColumnType.TEXT, width=140),
            ColumnDef(LOANED_ON, "Loaned On", ColumnType.DATE, width=110),
            ColumnDef(LOAN_DUE, "Loan Due", ColumnType.DATE, width=110, track_expiry=True)]


def missing_loan_columns(db: Database) -> list[ColumnDef]:
    return [c for c in loan_columns() if db.column(c.key) is None]


def is_on_loan(item: Item) -> bool:
    return bool(item.values.get(LOANED_TO))


def borrowers(db: Database) -> list[str]:
    """People who have had items, for suggestions: current loans and the history."""
    names = {str(it.values[LOANED_TO]) for it in db.items.values() if it.values.get(LOANED_TO)}
    for it in db.items.values():
        names.update(str(e["to"]) for e in it.history if e.get("what") == "lend" and e.get("to"))
    return sorted(names, key=str.casefold)


def loan_values(to: str, due: dt.date | None, today: dt.date | None = None) -> dict:
    return {LOANED_TO: to.strip(), LOANED_ON: (today or dt.date.today()).isoformat(),
            LOAN_DUE: due.isoformat() if due else None}
