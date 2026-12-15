"""Compare two databases, for example a backup and the open database (no Qt).

Items match by UID. The result lists the items that one database has and the
other does not, and, for each item that both have, the fields that differ.
The change history of an item does not count as a difference: it records
changes, it is not one.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any

from .model import UID_KEY, Attachment, ColumnDef, Database, format_size

ADDED, REMOVED, CHANGED = "added", "removed", "changed"


@dataclass
class Change:
    """One difference of an item: ``field`` is a column label or, for example,
    "Parent" or "Attachment". ``old`` and ``new`` are display text; "" is empty."""
    field: str
    old: str
    new: str


@dataclass
class ItemDiff:
    kind: str            # ADDED, REMOVED or CHANGED
    uid: str
    name: str            # the description, or the UID if there is none
    where: str           # the descriptions of the parents, "Rack › Shelf"
    changes: list[Change] = field(default_factory=list)


@dataclass
class ColumnDiff:
    kind: str            # ADDED, REMOVED or CHANGED
    key: str
    label: str
    detail: str = ""     # for CHANGED, e.g. "Type: Text → Number"


@dataclass
class Comparison:
    items: list[ItemDiff]
    columns: list[ColumnDiff]

    def of_kind(self, kind: str) -> list[ItemDiff]:
        return [d for d in self.items if d.kind == kind]

    def counts(self) -> dict[str, int]:
        return {k: len(self.of_kind(k)) for k in (ADDED, REMOVED, CHANGED)}

    @property
    def same(self) -> bool:
        return not self.items and not self.columns

    def summary(self) -> str:
        if self.same:
            return "No differences."
        c = self.counts()
        parts = [f"{c[k]} {k}" for k in (ADDED, REMOVED, CHANGED) if c[k]]
        if self.columns:
            n = len(self.columns)
            parts.append(f"{n} column change{'s' if n != 1 else ''}")
        return ", ".join(parts) + "."


def _name(db: Database, uid: str | None) -> str:
    if uid is None:
        return "(top level)"
    it = db.items.get(uid)
    if it is None:
        return uid
    return " ".join(str(it.values.get("description") or "").split()) or uid


def _where(db: Database, uid: str) -> str:
    names, p = [], db.items[uid].parent
    while p is not None:
        names.append(_name(db, p))
        p = db.items[p].parent
    return " › ".join(reversed(names))


def _text(col: ColumnDef | None, value: Any) -> str:
    if value is None or value == "":
        return ""
    return col.format(value) if col else str(value)


def _same_value(a: Any, b: Any) -> bool:
    # 1 and 1.0 are the same number; True and 1 are not the same value.
    return a == b and isinstance(a, bool) == isinstance(b, bool)


def _att_identity(a: Attachment) -> tuple[str, str]:
    """A linked file is the same if it links to the same path; an embedded file
    is the same if its bytes are the same."""
    if a.is_link:
        return ("link", a.link or "")
    return ("data", hashlib.sha256(a.data).hexdigest())


def _att_text(a: Attachment) -> str:
    if a.is_link:
        return f"{a.name} (linked: {a.link})"
    return f"{a.name} ({format_size(len(a.data))})"


def _attachment_changes(old: list[Attachment], new: list[Attachment]) -> list[Change]:
    """Match attachments by identity first, then by name, so a renamed file is
    a rename and a changed file is a change, not a removal and an addition."""
    out: list[Change] = []
    rest_old = list(old)
    rest_new: list[Attachment] = []
    for a in new:
        match = next((o for o in rest_old if _att_identity(o) == _att_identity(a)), None)
        if match is None:
            rest_new.append(a)
            continue
        rest_old.remove(match)
        if match.name != a.name:
            out.append(Change("Attachment renamed", match.name, a.name))
    unmatched_new = []
    for a in rest_new:
        match = next((o for o in rest_old if o.name == a.name), None)
        if match is None:
            unmatched_new.append(a)
            continue
        rest_old.remove(match)
        out.append(Change("Attachment changed", _att_text(match), _att_text(a)))
    out += [Change("Attachment removed", _att_text(o), "") for o in rest_old]
    out += [Change("Attachment added", "", _att_text(a)) for a in unmatched_new]
    return out


def _column_order(old: Database, new: Database) -> list[tuple[str, ColumnDef | None, ColumnDef | None]]:
    """Every column key of both databases: the new order, then the removed ones."""
    out = [(c.key, old.column(c.key), c) for c in new.columns]
    out += [(c.key, c, None) for c in old.columns if new.column(c.key) is None]
    return out


def compare_columns(old: Database, new: Database) -> list[ColumnDiff]:
    out: list[ColumnDiff] = []
    for key, oc, nc in _column_order(old, new):
        if oc is None:
            out.append(ColumnDiff(ADDED, key, nc.label, nc.type.value.capitalize()))
        elif nc is None:
            out.append(ColumnDiff(REMOVED, key, oc.label))
        else:
            details = []
            if oc.label != nc.label:
                details.append(f"Name: {oc.label} → {nc.label}")
            if oc.type is not nc.type:
                details.append(f"Type: {oc.type.value.capitalize()} → "
                               f"{nc.type.value.capitalize()}")
            if oc.choices != nc.choices:
                details.append("Choices changed")
            if oc.track_expiry != nc.track_expiry:
                details.append("Expiration tracking " + ("on" if nc.track_expiry else "off"))
            if details:
                out.append(ColumnDiff(CHANGED, key, nc.label, "; ".join(details)))
    return out


def compare_items(old: Database, new: Database, uid: str) -> list[Change]:
    """The differences of one item that both databases have."""
    a, b = old.items[uid], new.items[uid]
    out: list[Change] = []
    for key, oc, nc in _column_order(old, new):
        if key == UID_KEY:
            continue
        va, vb = a.values.get(key), b.values.get(key)
        if va is None and vb is None or _same_value(va, vb):
            continue
        out.append(Change((nc or oc).label, _text(oc or nc, va), _text(nc or oc, vb)))
    if a.parent != b.parent:
        out.append(Change("Parent", _name(old, a.parent), _name(new, b.parent)))
    if a.hidden != b.hidden:
        out.append(Change("Hidden", "Yes" if a.hidden else "No", "Yes" if b.hidden else "No"))
    out += _attachment_changes(a.attachments, b.attachments)
    return out


def compare(old: Database, new: Database) -> Comparison:
    """What changed from ``old`` to ``new``.

    Added and changed items are in the tree order of ``new``; removed items
    follow, in the tree order of ``old``. A move to another parent is a change;
    a new position under the same parent is not.
    """
    items: list[ItemDiff] = []
    for it, _depth in new.walk():
        if it.uid not in old.items:
            items.append(ItemDiff(ADDED, it.uid, _name(new, it.uid), _where(new, it.uid)))
            continue
        changes = compare_items(old, new, it.uid)
        if changes:
            items.append(ItemDiff(CHANGED, it.uid, _name(new, it.uid), _where(new, it.uid),
                                  changes))
    for it, _depth in old.walk():
        if it.uid not in new.items:
            items.append(ItemDiff(REMOVED, it.uid, _name(old, it.uid), _where(old, it.uid)))
    return Comparison(items, compare_columns(old, new))


def comparison_rows(result: Comparison) -> list[list[str]]:
    """The result as a table with a header row, for the clipboard or a file."""
    rows = [["Change", "UID", "Item", "Where", "Field", "Old Value", "New Value"]]
    for d in result.items:
        if d.kind == CHANGED:
            for c in d.changes:
                rows.append(["Changed", d.uid, d.name, d.where, c.field, c.old, c.new])
        else:
            rows.append([d.kind.capitalize(), d.uid, d.name, d.where, "", "", ""])
    for c in result.columns:
        rows.append([f"Column {c.kind}", "", c.label, "", "", "", c.detail])
    return rows
