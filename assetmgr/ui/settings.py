"""User preferences, persisted with QSettings.

Each field is stored under ``prefs/<field>``, except ``theme``, which keeps its
original top-level key so earlier saved choices still load.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, fields, replace

from PySide6.QtCore import QSettings

TOOLBAR_STYLES = {
    "icons": "Icons only",
    "text_beside": "Text beside icons",
    "text_under": "Text under icons",
}

FONT_SIZE_RANGE = (7, 32)
WARNING_DAYS_RANGE = (1, 365)
BACKUPS_RANGE = (0, 100)


@dataclass
class AppSettings:
    # Appearance
    theme: str = "system"            # system | light | dark
    accent_color: str = ""           # "" = the theme's default blue
    alternating_rows: bool = True
    toolbar_style: str = "text_beside"
    # Font
    font_family: str = ""            # "" = system default
    font_size: int = 0               # 0 = system default, otherwise points
    # Expiration
    expiry_warning_days: int = 30
    expired_color: str = "#f8cbad"
    expiring_color: str = "#ffe699"
    # General
    reopen_last_file: bool = True
    # Autocomplete
    autocomplete: bool = True           # suggest values already used in a column
    autocomplete_anywhere: bool = False  # match inside the text, not only its start
    # Change history
    history_name: str = ""  # who made a change; "" = the login name
    backups_keep: int = 10  # backups of a database kept on save; 0 = off
    notify: bool = True     # desktop notifications: expired items, overdue loans

    def copy(self, **changes) -> "AppSettings":
        return replace(self, **changes)

    @staticmethod
    def _key(name: str) -> str:
        return "theme" if name == "theme" else f"prefs/{name}"

    @classmethod
    def load(cls, qs: QSettings | None = None) -> "AppSettings":
        qs = qs or QSettings()
        s = cls()
        for f in fields(cls):
            default = getattr(s, f.name)
            raw = qs.value(cls._key(f.name), None)
            if raw is None:
                continue
            try:
                if isinstance(default, bool):
                    val = raw if isinstance(raw, bool) else str(raw).lower() in ("true", "1")
                elif isinstance(default, int):
                    val = int(raw)
                else:
                    val = str(raw)
            except (TypeError, ValueError):
                continue
            setattr(s, f.name, val)
        return s.validated()

    def save(self, qs: QSettings | None = None) -> None:
        qs = qs or QSettings()
        for name, value in asdict(self).items():
            qs.setValue(self._key(name), value)
        qs.sync()

    def validated(self) -> "AppSettings":
        """Clamp out-of-range values (e.g. from a hand-edited settings file)."""
        d = AppSettings()
        s = self.copy()
        if s.theme not in ("system", "light", "dark"):
            s.theme = d.theme
        if s.toolbar_style not in TOOLBAR_STYLES:
            s.toolbar_style = d.toolbar_style
        if s.font_size:
            s.font_size = max(FONT_SIZE_RANGE[0], min(FONT_SIZE_RANGE[1], s.font_size))
        s.history_name = str(s.history_name).strip()[:80]
        s.backups_keep = max(BACKUPS_RANGE[0], min(BACKUPS_RANGE[1], int(s.backups_keep)))
        s.expiry_warning_days = max(WARNING_DAYS_RANGE[0],
                                    min(WARNING_DAYS_RANGE[1], s.expiry_warning_days))
        return s
