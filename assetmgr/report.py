"""A printable list of items, as HTML for a QTextDocument (no Qt).

QTextDocument paginates the HTML, repeats the table's header row on each page
and adds page numbers when it prints (see ``ui/report_dialog.py``).
"""

from __future__ import annotations

import datetime as dt
from html import escape
from typing import Iterable

from .model import ColumnType, Database, ExpiryStatus, date_expiry_status

INDENT_PX = 14  # left padding of the first cell, for each level of the tree


def _cell(text: str) -> str:
    return escape(text).replace("\n", "<br>")


def report_html(db: Database, entries: Iterable[tuple[str, int]], keys: list[str],
                title: str, notes: list[str] | None = None, today: dt.date | None = None,
                expired_color: str = "#f8cbad", expiring_color: str = "#ffe699",
                warning_days: int | None = None) -> str:
    """``entries``: ``(uid, depth)`` in the order to print. ``keys``: the columns.

    The first column is indented by depth. A date in a column that tracks
    expiration gets the expired or expiring color. ``notes`` are short lines
    under the title, for example the search text.
    """
    today = today or dt.date.today()
    entries = list(entries)
    cols = [c for c in (db.column(k) for k in keys) if c is not None]
    # The table sizes the columns to fit; short values (dates, numbers,
    # choices) never wrap, so a date does not break in two.
    nowrap = {c.key for c in cols if c.type is not ColumnType.TEXT}
    # The first column (usually Description) gets a fair share of the width.
    first_w = f" width='{min(30, max(12, 200 // len(cols)))}%'" if len(cols) > 2 else ""
    head = "".join(f"<th align='left'{first_w if i == 0 else ''}>{escape(c.label)}</th>"
                   for i, c in enumerate(cols))
    rows, colored = [], set()
    for uid, depth in entries:
        item = db.items[uid]
        cells = []
        for i, c in enumerate(cols):
            v = db.get_value(item, c.key)
            text = c.format(v)
            attrs, styles = "", []
            if c.key in nowrap:
                styles.append("white-space:nowrap")
            if c.type is ColumnType.NUMBER:
                attrs += " align='right'"
            if c.track_expiry and v:
                st = date_expiry_status(v, today)
                if st is not None:
                    colored.add(st)
                    color = expired_color if st is ExpiryStatus.EXPIRED else expiring_color
                    attrs += f" bgcolor='{escape(color)}'"
            body = _cell(text)
            if i == 0 and depth:
                styles.append(f"padding-left:{3 + INDENT_PX * depth}px")
            if styles:
                attrs += f" style='{'; '.join(styles)}'"
            if item.hidden and i == 0:
                body = f"<i>{body}</i>"
            cells.append(f"<td valign='top'{attrs}>{body}</td>")
        rows.append("<tr>" + "".join(cells) + "</tr>")

    n = len(entries)
    lines = [f"Printed {today.isoformat()}", f"{n} item{'s' if n != 1 else ''}"]
    lines += notes or []
    legend = []
    if ExpiryStatus.EXPIRED in colored:
        legend.append(f"<span style='background-color:{escape(expired_color)}'>"
                      "&nbsp;expired&nbsp;</span>")
    if ExpiryStatus.SOON in colored:
        within = f" within {warning_days} days" if warning_days is not None else " soon"
        legend.append(f"<span style='background-color:{escape(expiring_color)}'>"
                      f"&nbsp;expires{within}&nbsp;</span>")
    sub = " · ".join(escape(s) for s in lines)
    if legend:
        sub += " · " + " ".join(legend)
    if not rows:
        table = "<p>There are no items to print.</p>"
    else:
        table = ("<table width='100%' border='1' cellspacing='0' cellpadding='3' "
                 "style='border-collapse:collapse; border-color:#999999'>"
                 f"<thead><tr bgcolor='#e8e8e8'>{head}</tr></thead>"
                 f"<tbody>{''.join(rows)}</tbody></table>")
    return ("<html><body>"
            f"<h2 style='margin-bottom:2px'>{escape(title)}</h2>"
            f"<p style='color:#555555; margin-top:0'>{sub}</p>"
            f"{table}</body></html>")
