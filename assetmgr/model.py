"""Core data model for AssetMgr (no GUI dependencies).

A database is a single flat JSON file (``.amdb``).  Items are stored as a flat
list in tree (pre-order) order; each item names its parent by UID, so the
hierarchy is rebuilt on load while the file itself stays flat and diff-friendly.
"""

from __future__ import annotations

import base64
import copy
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
from collections import Counter
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Iterator

DB_FORMAT = "assetmgr-db"
COLUMNS_FORMAT = "assetmgr-columns"
FORMAT_VERSION = 1

DB_SUFFIX = ".amdb"
COLUMNS_SUFFIX = ".amcols"

UID_KEY = "uid"
EXPIRY_WARNING_DAYS = 30


class ColumnType(str, Enum):
    TEXT = "text"
    NUMBER = "number"
    DATE = "date"
    CHOICE = "choice"
    BOOL = "bool"


class ExpiryStatus(str, Enum):
    EXPIRED = "expired"
    SOON = "soon"


@dataclass
class ColumnDef:
    key: str
    label: str
    type: ColumnType = ColumnType.TEXT
    choices: list[str] = field(default_factory=list)
    width: int = 140
    visible: bool = True
    builtin: bool = False
    track_expiry: bool = False  # only meaningful for DATE columns
    multiline: bool = False     # only meaningful for TEXT columns (e.g. Notes)

    def __setattr__(self, name: str, value: Any) -> None:
        # Always hold a ColumnType, even when given its string value
        # (e.g. from a Qt combo box), so `col.type is ColumnType.X` stays reliable.
        if name == "type" and not isinstance(value, ColumnType):
            value = ColumnType(value)
        super().__setattr__(name, value)

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "key": self.key,
            "label": self.label,
            "type": self.type.value,
            "width": self.width,
            "visible": self.visible,
        }
        if self.choices:
            d["choices"] = list(self.choices)
        if self.builtin:
            d["builtin"] = True
        if self.track_expiry:
            d["track_expiry"] = True
        if self.multiline:
            d["multiline"] = True
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "ColumnDef":
        return cls(
            key=str(d["key"]),
            label=str(d.get("label", d["key"])),
            type=ColumnType(d.get("type", "text")),
            choices=[str(c) for c in d.get("choices", [])],
            width=int(d.get("width", 140)),
            visible=bool(d.get("visible", True)),
            builtin=bool(d.get("builtin", False)),
            track_expiry=bool(d.get("track_expiry", False)),
            # Files from before the flag existed: the built-in Notes was multi-line.
            multiline=bool(d.get("multiline", d.get("key") == "notes" and d.get("builtin"))),
        )

    def coerce(self, value: Any) -> Any:
        """Convert user/import input into the stored JSON-native form.

        Empty input becomes ``None``.  Raises ``ValueError`` on bad input.
        """
        if value is None:
            return None
        if isinstance(value, str):
            value = value.strip()
            if value == "":
                return None
        t = self.type
        if t is ColumnType.TEXT or t is ColumnType.CHOICE:
            return str(value)
        if t is ColumnType.NUMBER:
            if isinstance(value, bool):
                raise ValueError("not a number")
            n = float(value)
            return int(n) if n.is_integer() else n
        if t is ColumnType.DATE:
            if isinstance(value, dt.datetime):
                return value.date().isoformat()
            if isinstance(value, dt.date):
                return value.isoformat()
            return dt.date.fromisoformat(str(value)).isoformat()
        if t is ColumnType.BOOL:
            if isinstance(value, bool):
                return value
            s = str(value).lower()
            if s in ("1", "true", "yes", "y", "x"):
                return True
            if s in ("0", "false", "no", "n"):
                return False
            raise ValueError(f"not a yes/no value: {value!r}")
        raise ValueError(f"unknown column type {t}")

    def format(self, value: Any) -> str:
        """Human readable text for a stored value."""
        if value is None:
            return ""
        if self.type is ColumnType.BOOL:
            return "Yes" if value else "No"
        if self.type is ColumnType.NUMBER and isinstance(value, float):
            return f"{value:g}"
        return str(value)


ITEM_TYPES = ["Hardware", "Software", "License", "Network", "Configuration", "Other"]
STATUSES = ["Active", "Spare", "Ordered", "In Repair", "Retired"]


def default_columns() -> list[ColumnDef]:
    return [
        ColumnDef("description", "Description", width=280, builtin=True),
        ColumnDef(UID_KEY, "UID", width=90, builtin=True),
        ColumnDef("item_type", "Type", ColumnType.CHOICE, list(ITEM_TYPES), width=110, builtin=True),
        ColumnDef("vendor", "Vendor", builtin=True),
        ColumnDef("part_number", "Part Number", builtin=True),
        ColumnDef("serial_number", "Serial Number", builtin=True),
        ColumnDef("version", "Version", width=100, builtin=True),
        ColumnDef("status", "Status", ColumnType.CHOICE, list(STATUSES), width=100, builtin=True),
        ColumnDef("location", "Location", builtin=True),
        ColumnDef("expiration", "Expiration", ColumnType.DATE, width=110, builtin=True, track_expiry=True),
        ColumnDef("notes", "Notes", width=240, builtin=True, multiline=True),
    ]


def slugify(label: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", label.strip().lower()).strip("_")
    return s or "column"


@dataclass
class Attachment:
    """A file attached to an item.

    An *embedded* attachment keeps the file's bytes in ``data``, inside the
    database, so the database stays one portable file.  A *linked* attachment
    stores only the file's path in ``link``; the file stays where it is, and
    reading the attachment reads that file.
    """

    name: str
    data: bytes = b""
    added: str = ""  # ISO timestamp
    link: str | None = None  # absolute path, for a linked attachment

    @property
    def is_link(self) -> bool:
        return self.link is not None

    @property
    def exists(self) -> bool:
        """False for a linked file that is no longer there."""
        return not self.is_link or Path(self.link).is_file()

    def read(self) -> bytes:
        """The file's bytes. Raises OSError if a linked file cannot be read."""
        return Path(self.link).read_bytes() if self.is_link else self.data

    @property
    def size(self) -> int:
        if not self.is_link:
            return len(self.data)
        try:
            return Path(self.link).stat().st_size
        except OSError:
            return 0

    @property
    def sha256(self) -> str:
        try:
            return hashlib.sha256(self.read()).hexdigest()
        except OSError:
            return ""

    def text(self, limit: int = 2_000_000) -> str | None:
        """The content as text, or None if it looks binary, is too large or is missing."""
        if self.size > limit:
            return None
        try:
            data = self.read()
        except OSError:
            return None
        if b"\x00" in data[:8192]:
            return None
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError:
            return None

    @classmethod
    def from_file(cls, path: str | os.PathLike[str], link: bool = False) -> "Attachment":
        """Embed the file's bytes or, with ``link=True``, link to the file."""
        p = Path(path)
        added = dt.datetime.now().replace(microsecond=0).isoformat()
        if link:
            if not p.is_file():
                raise FileNotFoundError(f"No such file: {p}")
            return cls(name=p.name, added=added, link=str(p.resolve()))
        return cls(name=p.name, data=p.read_bytes(), added=added)

    def to_dict(self, base: Path | None = None) -> dict[str, Any]:
        """``base`` is the database file's folder: a link also stores its path
        relative to that folder, so the folder can move with its files."""
        if self.is_link:
            d = {"name": self.name, "added": self.added, "link": self.link}
            if base is not None:
                try:
                    d["link_rel"] = Path(os.path.relpath(self.link, base)).as_posix()
                except ValueError:
                    pass  # Windows: a different drive has no relative path
            return d
        return {"name": self.name, "added": self.added, "size": self.size,
                "sha256": self.sha256, "data": base64.b64encode(self.data).decode("ascii")}

    @classmethod
    def from_dict(cls, d: dict[str, Any], base: Path | None = None) -> "Attachment":
        name, added = str(d.get("name", "attachment")), str(d.get("added", ""))
        if d.get("link"):
            link = str(d["link"])
            # Prefer the path relative to the database's folder when that file
            # exists: the database and its files moved together. Otherwise
            # keep the absolute path (the database moved on its own).
            if base is not None and d.get("link_rel"):
                rel = (base / d["link_rel"]).resolve()
                if rel.is_file():
                    link = str(rel)
            return cls(name=name, added=added, link=link)
        data = base64.b64decode(d.get("data", ""))
        if d.get("sha256") and hashlib.sha256(data).hexdigest() != d["sha256"]:
            raise DatabaseError(f"attachment {d.get('name')!r} is corrupted (checksum mismatch)")
        return cls(name=name, data=data, added=added)


def format_size(n: int) -> str:
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n} {unit}" if unit == "bytes" else f"{n:.1f} {unit}"
        n /= 1024
    return str(n)


@dataclass
class Item:
    uid: str
    parent: str | None = None
    values: dict[str, Any] = field(default_factory=dict)
    hidden: bool = False  # hidden rows are left out of the view unless "show hidden" is on
    attachments: list[Attachment] = field(default_factory=list)
    # Change history, oldest first: {"at", "by", "what", ...details}. See
    # AssetTreeModel._note for the kinds of entry.
    history: list[dict[str, Any]] = field(default_factory=list)


class DatabaseError(Exception):
    pass


class Database:
    """In-memory asset database: column definitions plus a tree of items."""

    def __init__(self, columns: list[ColumnDef] | None = None) -> None:
        self.columns: list[ColumnDef] = columns if columns is not None else default_columns()
        self.items: dict[str, Item] = {}
        self._children: dict[str | None, list[str]] = {None: []}
        self.uid_prefix = "AM-"
        self.next_uid = 1

    # ------------------------------------------------------------------ columns
    def column(self, key: str) -> ColumnDef | None:
        for c in self.columns:
            if c.key == key:
                return c
        return None

    def visible_columns(self) -> list[ColumnDef]:
        return [c for c in self.columns if c.visible]

    def unique_column_key(self, label: str) -> str:
        base = slugify(label)
        key, n = base, 2
        existing = {c.key for c in self.columns}
        while key in existing:
            key, n = f"{base}_{n}", n + 1
        return key

    def add_column(self, col: ColumnDef, index: int | None = None) -> ColumnDef:
        if self.column(col.key) is not None:
            raise DatabaseError(f"column key {col.key!r} already exists")
        if index is None:
            self.columns.append(col)
        else:
            self.columns.insert(index, col)
        return col

    @staticmethod
    def check_columns(columns: list[ColumnDef]) -> None:
        """Raise DatabaseError if ``columns`` is not a valid column set."""
        keys = [c.key for c in columns]
        if len(set(keys)) != len(keys):
            raise DatabaseError("duplicate column keys")
        if UID_KEY not in keys:
            raise DatabaseError("the UID column cannot be removed")

    def set_columns(self, columns: list[ColumnDef]) -> None:
        """Replace the column list; values for removed columns are dropped."""
        self.check_columns(columns)
        self.columns = list(columns)
        by_key = {c.key: c for c in self.columns}
        for item in self.items.values():
            for k in list(item.values):
                col = by_key.get(k)
                if col is None:
                    del item.values[k]
                    continue
                # Re-coerce so a changed column type converts existing values
                # (a no-op when the type is unchanged); drop what cannot fit.
                v = item.values[k]
                raw = ("Yes" if v else "No") if isinstance(v, bool) else v
                try:
                    new = col.coerce(raw)
                except (ValueError, TypeError):
                    new = None
                if new is None:
                    del item.values[k]
                else:
                    item.values[k] = new

    def export_columns(self, path: str | os.PathLike[str]) -> None:
        payload = {
            "format": COLUMNS_FORMAT,
            "version": FORMAT_VERSION,
            "columns": [c.to_dict() for c in self.columns],
        }
        _atomic_write_json(Path(path), payload)

    @staticmethod
    def read_column_file(path: str | os.PathLike[str]) -> list[ColumnDef]:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if data.get("format") != COLUMNS_FORMAT:
            raise DatabaseError("not an AssetMgr column definition file")
        return [ColumnDef.from_dict(c) for c in data.get("columns", [])]

    def import_columns(self, path: str | os.PathLike[str]) -> tuple[int, int]:
        """Merge column definitions from a file.

        New keys are appended; existing keys take the imported label, type,
        choices and expiry flag.  Returns ``(added, updated)``.
        """
        return self.merge_columns(self.read_column_file(path))

    def merge_columns(self, imported: list[ColumnDef]) -> tuple[int, int]:
        """Merge column definitions (see :meth:`import_columns`)."""
        added = updated = 0
        new_cols = [copy.deepcopy(c) for c in self.columns]
        by_key = {c.key: c for c in new_cols}
        for imp in (copy.deepcopy(c) for c in imported):
            cur = by_key.get(imp.key)
            if cur is None:
                imp.builtin = False
                new_cols.append(imp)
                by_key[imp.key] = imp
                added += 1
            else:
                cur.label, cur.type = imp.label, imp.type
                cur.choices, cur.track_expiry = imp.choices, imp.track_expiry
                updated += 1
        self.set_columns(new_cols)
        return added, updated

    # -------------------------------------------------------------------- items
    def new_uid(self) -> str:
        while True:
            uid = f"{self.uid_prefix}{self.next_uid:05d}"
            self.next_uid += 1
            if uid not in self.items:
                return uid

    def children(self, parent: str | None) -> list[str]:
        """UIDs of the direct children of ``parent`` (``None`` = top level)."""
        return self._children.get(parent, [])

    def child_count(self, uid: str | None) -> int:
        return len(self._children.get(uid, []))

    def descendant_count(self, uid: str) -> int:
        return sum(1 + self.descendant_count(c) for c in self.children(uid))

    def row_of(self, uid: str) -> int:
        return self.children(self.items[uid].parent).index(uid)

    def depth(self, uid: str) -> int:
        d, p = 0, self.items[uid].parent
        while p is not None:
            d, p = d + 1, self.items[p].parent
        return d

    def is_ancestor(self, ancestor: str, uid: str | None) -> bool:
        while uid is not None:
            if uid == ancestor:
                return True
            uid = self.items[uid].parent
        return False

    def walk(self, parent: str | None = None, depth: int = 0) -> Iterator[tuple[Item, int]]:
        """Pre-order traversal yielding ``(item, depth)``."""
        for uid in self.children(parent):
            yield self.items[uid], depth
            yield from self.walk(uid, depth + 1)

    def add_item(
        self,
        parent: str | None = None,
        index: int | None = None,
        values: dict[str, Any] | None = None,
        uid: str | None = None,
    ) -> Item:
        if parent is not None and parent not in self.items:
            raise DatabaseError(f"unknown parent {parent!r}")
        if uid is None:
            uid = self.new_uid()
        elif uid in self.items:
            raise DatabaseError(f"duplicate UID {uid!r}")
        item = Item(uid=uid, parent=parent)
        for k, v in (values or {}).items():
            self.set_value(item, k, v)
        siblings = self._children.setdefault(parent, [])
        siblings.insert(len(siblings) if index is None else index, uid)
        self.items[uid] = item
        return item

    def remove_item(self, uid: str) -> list[str]:
        """Remove an item and all its descendants; returns the removed UIDs."""
        removed: list[str] = []

        def _drop(u: str) -> None:
            for c in list(self.children(u)):
                _drop(c)
            self._children.pop(u, None)
            del self.items[u]
            removed.append(u)

        self.children(self.items[uid].parent).remove(uid)
        _drop(uid)
        return removed

    def move_item(self, uid: str, new_parent: str | None, index: int) -> None:
        """Move ``uid`` so it ends up at ``index`` among ``new_parent``'s children."""
        if new_parent is not None and self.is_ancestor(uid, new_parent):
            raise DatabaseError("cannot move an item into itself")
        item = self.items[uid]
        self.children(item.parent).remove(uid)
        siblings = self._children.setdefault(new_parent, [])
        index = max(0, min(index, len(siblings)))
        siblings.insert(index, uid)
        item.parent = new_parent

    def duplicate_item(self, uid: str) -> Item:
        """Deep-copy an item (with its sub-items) directly after the original."""
        src = self.items[uid]

        def _copy(s: Item, parent: str | None, index: int | None) -> Item:
            new = self.add_item(parent, index, copy.deepcopy(s.values))
            new.hidden = s.hidden
            new.attachments = copy.deepcopy(s.attachments)
            for c in self.children(s.uid):
                _copy(self.items[c], new.uid, None)
            return new

        return _copy(src, src.parent, self.row_of(uid) + 1)

    def get_value(self, item: Item, key: str) -> Any:
        if key == UID_KEY:
            return item.uid
        return item.values.get(key)

    def set_value(self, item: Item, key: str, value: Any) -> None:
        if key == UID_KEY:
            raise DatabaseError("UID is read-only")
        col = self.column(key)
        if col is None:
            raise DatabaseError(f"unknown column {key!r}")
        value = col.coerce(value)
        if value is None:
            item.values.pop(key, None)
        else:
            item.values[key] = value

    # -------------------------------------------------------------- attachments
    def add_attachment(self, uid: str, att: Attachment, index: int | None = None) -> int:
        atts = self.items[uid].attachments
        index = len(atts) if index is None else max(0, min(index, len(atts)))
        atts.insert(index, att)
        return index

    def remove_attachment(self, uid: str, index: int) -> Attachment:
        return self.items[uid].attachments.pop(index)

    # ------------------------------------------------------------------- hiding
    def set_hidden(self, uids: list[str], hidden: bool) -> list[str]:
        """Hide or unhide items; returns the UIDs whose flag actually changed."""
        changed = []
        for uid in uids:
            item = self.items[uid]
            if item.hidden != hidden:
                item.hidden = hidden
                changed.append(uid)
        return changed

    def is_effectively_hidden(self, uid: str) -> bool:
        """True if the item or any of its ancestors is hidden."""
        u: str | None = uid
        while u is not None:
            item = self.items[u]
            if item.hidden:
                return True
            u = item.parent
        return False

    def hidden_uids(self) -> list[str]:
        """Items hidden directly (not counting the sub-items of hidden items)."""
        return [it.uid for it, _ in self.walk() if it.hidden]

    # ------------------------------------------------------------- suggestions
    def common_values(self, key: str, limit: int = 500) -> list[str]:
        """Distinct values used in column ``key``, most frequent first.

        Ties are in natural order.  Spelling variants that differ only in case
        count together and are shown in their most common spelling.  Used to
        suggest values while typing.
        """
        col = self.column(key)
        if col is None or key == UID_KEY:
            return []
        counts: Counter[str] = Counter()
        spellings: dict[str, Counter[str]] = {}
        for item in self.items.values():
            v = item.values.get(key)
            if v is None:
                continue
            text = col.format(v).strip()
            if not text or "\n" in text:
                continue
            folded = text.casefold()
            counts[folded] += 1
            spellings.setdefault(folded, Counter())[text] += 1
        ranked = sorted(counts, key=lambda f: (-counts[f], natural_key(f)))
        return [spellings[f].most_common(1)[0][0] for f in ranked[:limit]]

    # ------------------------------------------------------------------- expiry
    def expiry_status(self, item: Item, today: dt.date | None = None) -> ExpiryStatus | None:
        today = today or dt.date.today()
        worst: ExpiryStatus | None = None
        for col in self.columns:
            if col.type is not ColumnType.DATE or not col.track_expiry:
                continue
            st = date_expiry_status(item.values.get(col.key), today)
            if st is ExpiryStatus.EXPIRED:
                return st
            worst = worst or st
        return worst

    def expiry_summary(self, today: dt.date | None = None) -> tuple[int, int]:
        """Return ``(expired, expiring_soon)`` counts over all items."""
        expired = soon = 0
        for item in self.items.values():
            st = self.expiry_status(item, today)
            expired += st is ExpiryStatus.EXPIRED
            soon += st is ExpiryStatus.SOON
        return expired, soon

    # -------------------------------------------------------------- persistence
    def to_dict(self, base: Path | None = None) -> dict[str, Any]:
        """``base``: the folder of the file being written (for relative links)."""
        return {
            "format": DB_FORMAT,
            "version": FORMAT_VERSION,
            "uid_prefix": self.uid_prefix,
            "next_uid": self.next_uid,
            "columns": [c.to_dict() for c in self.columns],
            "items": [
                {"uid": it.uid, "parent": it.parent, "values": dict(it.values),
                 **({"hidden": True} if it.hidden else {}),
                 **({"attachments": [a.to_dict(base) for a in it.attachments]}
                    if it.attachments else {}),
                 **({"history": copy.deepcopy(it.history)} if it.history else {})}
                for it, _ in self.walk()
            ],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any], base: Path | None = None) -> "Database":
        if data.get("format") != DB_FORMAT:
            raise DatabaseError("not an AssetMgr database file")
        if int(data.get("version", 0)) > FORMAT_VERSION:
            raise DatabaseError("database was written by a newer version of AssetMgr")
        db = cls([ColumnDef.from_dict(c) for c in data.get("columns", [])])
        if db.column(UID_KEY) is None:
            db.columns.insert(0, ColumnDef(UID_KEY, "UID", builtin=True))
        db.uid_prefix = data.get("uid_prefix", "AM-")
        db.next_uid = int(data.get("next_uid", 1))
        records = data.get("items", [])
        known = {r["uid"] for r in records}
        # Parents normally precede children, but tolerate any order.
        pending = list(records)
        while pending:
            progressed, rest = False, []
            for r in pending:
                parent = r.get("parent")
                if parent is not None and parent not in known:
                    parent = None  # orphan: promote to top level
                if parent is None or parent in db.items:
                    item = db.add_item(parent, uid=r["uid"])
                    item.values = dict(r.get("values", {}))
                    item.hidden = bool(r.get("hidden", False))
                    item.attachments = [Attachment.from_dict(a, base)
                                        for a in r.get("attachments", [])]
                    item.history = [dict(h) for h in r.get("history", [])
                                    if isinstance(h, dict)]
                    progressed = True
                else:
                    rest.append(r)
            if not progressed:
                raise DatabaseError("cycle in item parent references")
            pending = rest
        return db

    def save(self, path: str | os.PathLike[str]) -> None:
        path = Path(path)
        _atomic_write_json(path, self.to_dict(path.resolve().parent))

    @classmethod
    def load(cls, path: str | os.PathLike[str]) -> "Database":
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            raise DatabaseError(f"file is not valid JSON: {e}") from e
        return cls.from_dict(data, Path(path).resolve().parent)


def _match_text(col: ColumnDef, value: Any) -> str:
    """Text for duplicate matching: case and extra spaces do not count."""
    return " ".join(col.format(value).split()).casefold()


def find_duplicates(db: Database, keys: list[str]) -> list[list[str]]:
    """Groups of two or more items with the same values in all ``keys``.

    An item with an empty value in any of the keys is in no group. Groups,
    and the items in each group, are in tree order.
    """
    cols = [db.column(k) for k in keys]
    if not cols or any(c is None for c in cols):
        return []
    groups: dict[tuple, list[str]] = {}
    for item, _depth in db.walk():
        parts = []
        for c in cols:
            v = db.get_value(item, c.key)
            text = "" if v is None else _match_text(c, v)
            if not text:
                break
            parts.append(text)
        else:
            groups.setdefault(tuple(parts), []).append(item.uid)
    return [uids for uids in groups.values() if len(uids) > 1]


_NUM_RE = re.compile(r"(\d+)")


def natural_key(text: str) -> tuple:
    """Sort key that orders "AM-2" before "AM-10" and ignores case."""
    return tuple((0, int(p), "") if p.isdigit() else (1, 0, p.lower())
                 for p in _NUM_RE.split(text) if p)


def sort_key(col: ColumnDef, value: Any) -> Any:
    """Comparable key for a non-empty value of ``col``."""
    if col.type is ColumnType.NUMBER:
        try:
            return float(value)
        except (TypeError, ValueError):
            return float("inf")
    if col.type is ColumnType.BOOL:
        return int(bool(value))
    if col.type is ColumnType.DATE:
        return str(value)  # ISO dates sort correctly as text
    return natural_key(col.format(value))


def sorted_uids(db: "Database", uids: list[str], key: str, descending: bool = False) -> list[str]:
    """``uids`` ordered by column ``key``; empty values always go last; stable."""
    col = db.column(key)
    if col is None:
        return list(uids)
    filled = [u for u in uids if db.get_value(db.items[u], key) is not None]
    empty = [u for u in uids if db.get_value(db.items[u], key) is None]
    filled.sort(key=lambda u: sort_key(col, db.get_value(db.items[u], key)), reverse=descending)
    return filled + empty


def set_expiry_warning_days(days: int) -> None:
    """Set how many days ahead an expiration counts as "expiring soon"."""
    global EXPIRY_WARNING_DAYS
    EXPIRY_WARNING_DAYS = max(0, int(days))


def date_expiry_status(value: Any, today: dt.date | None = None) -> ExpiryStatus | None:
    if not value:
        return None
    try:
        d = dt.date.fromisoformat(str(value))
    except ValueError:
        return None
    today = today or dt.date.today()
    if d < today:
        return ExpiryStatus.EXPIRED
    if (d - today).days <= EXPIRY_WARNING_DAYS:
        return ExpiryStatus.SOON
    return None


def _file_mode(path: Path) -> int:
    try:
        return stat.S_IMODE(path.stat().st_mode)
    except OSError:
        mask = os.umask(0)
        os.umask(mask)
        return 0o666 & ~mask


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name, suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, ensure_ascii=False)
            f.write("\n")
        # mkstemp makes the file readable by its owner only. Keep the
        # permissions of the file being replaced, or use the normal default
        # (0666 less the umask) for a new file.
        os.chmod(tmp, _file_mode(path))
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise


# --------------------------------------------------------------------- backups
def backup_dir(path: str | os.PathLike[str]) -> Path:
    """The folder next to a database that holds its backups: "<name> backups"."""
    path = Path(path)
    return path.parent / f"{path.stem} backups"


def list_backups(path: str | os.PathLike[str]) -> list[Path]:
    """Backups of ``path``, newest first."""
    d = backup_dir(path)
    stem = Path(path).stem
    if not d.is_dir():
        return []
    found = [p for p in d.iterdir()
             if p.is_file() and p.suffix == Path(path).suffix and p.name.startswith(stem + " ")]
    return sorted(found, key=lambda p: p.name, reverse=True)


def make_backup(path: str | os.PathLike[str], keep: int) -> Path | None:
    """Copy the database file at ``path`` into its backup folder before a save.

    The backup's name has the time that the file was saved, so it tells you
    which version it holds. A file that is the same as the newest backup is
    not copied again. Only the newest ``keep`` backups stay; ``keep`` 0 turns
    backups off. Returns the new backup, or None.
    """
    path = Path(path)
    if keep <= 0 or not path.is_file():
        return None
    data = path.read_bytes()
    existing = list_backups(path)
    made = None
    if not existing or existing[0].read_bytes() != data:
        stamp = dt.datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H-%M-%S")
        d = backup_dir(path)
        d.mkdir(exist_ok=True)
        target = d / f"{path.stem} {stamp}{path.suffix}"
        n = 2
        while target.exists():
            target = d / f"{path.stem} {stamp}_{n}{path.suffix}"
            n += 1
        tmp = target.with_name(target.name + ".tmp")
        tmp.write_bytes(data)
        shutil.copystat(path, tmp)
        os.replace(tmp, target)
        made = target
    for old in list_backups(path)[keep:]:
        try:
            old.unlink()
        except OSError:
            pass
    return made


def backup_time(backup: Path) -> dt.datetime | None:
    """The save time in a backup's name."""
    m = re.search(r"(\d{4}-\d\d-\d\d \d\d-\d\d-\d\d)(?:_\d+)?$", backup.stem)
    if not m:
        return None
    try:
        return dt.datetime.strptime(m.group(1), "%Y-%m-%d %H-%M-%S")
    except ValueError:
        return None
