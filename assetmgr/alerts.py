"""What to tell the user about: expired items and overdue loans (no Qt).

An overdue loan is not also an expired item: the loan's due date has its own
line. Hidden items do not count, the same as in the Expiring filter.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

from .loans import LOAN_DUE, is_on_loan
from .model import ColumnType, Database, ExpiryStatus, date_expiry_status

MAX_NAMES = 3


@dataclass
class Alerts:
    expired: list[str] = field(default_factory=list)   # UIDs, in tree order
    soon: list[str] = field(default_factory=list)
    overdue: list[str] = field(default_factory=list)

    def __bool__(self) -> bool:
        return bool(self.expired or self.soon or self.overdue)

    def key(self) -> tuple:
        """Equal keys: nothing new to tell."""
        return (tuple(self.expired), tuple(self.soon), tuple(self.overdue))


def collect_alerts(db: Database, today: dt.date | None = None) -> Alerts:
    today = today or dt.date.today()
    tracked = [c.key for c in db.columns
               if c.type is ColumnType.DATE and c.track_expiry and c.key != LOAN_DUE]
    out = Alerts()
    for item, _depth in db.walk():
        if db.is_effectively_hidden(item.uid):
            continue
        worst = None
        for key in tracked:
            st = date_expiry_status(item.values.get(key), today)
            if st is ExpiryStatus.EXPIRED:
                worst = st
                break
            worst = worst or st
        if worst is ExpiryStatus.EXPIRED:
            out.expired.append(item.uid)
        elif worst is ExpiryStatus.SOON:
            out.soon.append(item.uid)
        if is_on_loan(item) and date_expiry_status(item.values.get(LOAN_DUE), today) \
                is ExpiryStatus.EXPIRED:
            out.overdue.append(item.uid)
    return out


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _names(db: Database, uids: list[str]) -> str:
    names = [str(db.items[u].values.get("description") or u) for u in uids[:MAX_NAMES]]
    more = len(uids) - len(names)
    return ", ".join(names) + (f" and {more} more" if more else "")


def alert_message(db: Database, alerts: Alerts, warning_days: int) -> tuple[str, str]:
    """A short title and body for a notification, e.g.
    ("2 expired, 1 overdue loan", "Expired: RHEL subscription, MATLAB. ...")."""
    head, body = [], []
    if alerts.expired:
        head.append(f"{len(alerts.expired)} expired")
        body.append(f"Expired: {_names(db, alerts.expired)}.")
    if alerts.overdue:
        head.append(_plural(len(alerts.overdue), "overdue loan", "overdue loans"))
        who = []
        for u in alerts.overdue[:MAX_NAMES]:
            it = db.items[u]
            who.append(f"{it.values.get('description') or u} ({it.values.get('loaned_to')})")
        more = len(alerts.overdue) - len(who)
        body.append("Overdue: " + ", ".join(who) + (f" and {more} more" if more else "") + ".")
    if alerts.soon:
        head.append(f"{len(alerts.soon)} expiring within {warning_days} days")
        body.append(f"Expiring: {_names(db, alerts.soon)}.")
    return ", ".join(head), " ".join(body)
