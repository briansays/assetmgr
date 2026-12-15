"""Light/dark theming and themed SVG icons.

Icons are Lucide (https://lucide.dev, ISC license; see
``resources/icons/LICENSE-lucide.txt``).  They are drawn with
``stroke="currentColor"``, so they are re-colored here to match the theme.
"""

from __future__ import annotations

from enum import Enum
from pathlib import Path

from PySide6.QtCore import QByteArray, QObject, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication

from ..model import set_expiry_warning_days
from .settings import AppSettings

ICON_DIR = Path(__file__).resolve().parent.parent / "resources" / "icons"
_ICON_SIZES = (16, 24, 32, 48, 64)


class ThemeMode(str, Enum):
    SYSTEM = "system"
    LIGHT = "light"
    DARK = "dark"


def _light_palette() -> QPalette:
    p = QPalette()
    c = {
        QPalette.ColorRole.Window: "#f3f4f6",
        QPalette.ColorRole.WindowText: "#1f2937",
        QPalette.ColorRole.Base: "#ffffff",
        QPalette.ColorRole.AlternateBase: "#f6f8fb",
        QPalette.ColorRole.ToolTipBase: "#ffffff",
        QPalette.ColorRole.ToolTipText: "#1f2937",
        QPalette.ColorRole.PlaceholderText: "#8a94a3",
        QPalette.ColorRole.Text: "#1f2937",
        QPalette.ColorRole.Button: "#f3f4f6",
        QPalette.ColorRole.ButtonText: "#1f2937",
        QPalette.ColorRole.BrightText: "#dc2626",
        QPalette.ColorRole.Highlight: "#2563eb",
        QPalette.ColorRole.HighlightedText: "#ffffff",
        QPalette.ColorRole.Link: "#2563eb",
        QPalette.ColorRole.Light: "#ffffff",
        QPalette.ColorRole.Midlight: "#e5e7eb",
        QPalette.ColorRole.Mid: "#c4c9d1",
        QPalette.ColorRole.Dark: "#9ca3af",
        QPalette.ColorRole.Shadow: "#6b7280",
    }
    for role, color in c.items():
        p.setColor(role, QColor(color))
    _set_disabled(p, "#9ca3af")
    return p


def _dark_palette() -> QPalette:
    p = QPalette()
    c = {
        QPalette.ColorRole.Window: "#1f2329",
        QPalette.ColorRole.WindowText: "#e5e7eb",
        QPalette.ColorRole.Base: "#16191d",
        QPalette.ColorRole.AlternateBase: "#1c2026",
        QPalette.ColorRole.ToolTipBase: "#2b3038",
        QPalette.ColorRole.ToolTipText: "#e5e7eb",
        QPalette.ColorRole.PlaceholderText: "#7d8794",
        QPalette.ColorRole.Text: "#e5e7eb",
        QPalette.ColorRole.Button: "#2a2f37",
        QPalette.ColorRole.ButtonText: "#e5e7eb",
        QPalette.ColorRole.BrightText: "#f87171",
        QPalette.ColorRole.Highlight: "#3b82f6",
        QPalette.ColorRole.HighlightedText: "#ffffff",
        QPalette.ColorRole.Link: "#60a5fa",
        QPalette.ColorRole.Light: "#3a404a",
        QPalette.ColorRole.Midlight: "#30353e",
        QPalette.ColorRole.Mid: "#262a31",
        QPalette.ColorRole.Dark: "#121418",
        QPalette.ColorRole.Shadow: "#000000",
    }
    for role, color in c.items():
        p.setColor(role, QColor(color))
    _set_disabled(p, "#5f6773")
    return p


def _set_disabled(p: QPalette, color: str) -> None:
    for role in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text,
                 QPalette.ColorRole.ButtonText, QPalette.ColorRole.HighlightedText):
        p.setColor(QPalette.ColorGroup.Disabled, role, QColor(color))


def is_dark() -> bool:
    """True when the active application palette is a dark one."""
    return QApplication.palette().color(QPalette.ColorRole.Base).lightness() < 128


def _system_prefers_dark() -> bool:
    return QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark


# --------------------------------------------------------------------- icons
_svg_cache: dict[str, str] = {}
_icon_cache: dict[tuple[str, str, str, str], QIcon] = {}


def _render(svg: str, color: str, size: int) -> QPixmap:
    renderer = QSvgRenderer(QByteArray(svg.replace("currentColor", color).encode()))
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(painter, QRectF(0, 0, size, size))
    painter.end()
    return pm


def icon(name: str, color: str | QColor | None = None) -> QIcon:
    """A Lucide icon tinted ``color`` (default: the theme's text color)."""
    pal = QApplication.palette()
    normal = QColor(color) if color is not None else pal.color(QPalette.ColorRole.WindowText)
    disabled = pal.color(QPalette.ColorGroup.Disabled, QPalette.ColorRole.WindowText)
    selected = pal.color(QPalette.ColorRole.HighlightedText)  # icons on selected rows
    key = (name, normal.name(), disabled.name(), selected.name())
    cached = _icon_cache.get(key)
    if cached is not None:
        return cached
    svg = _svg_cache.get(name)
    if svg is None:
        svg = (ICON_DIR / f"{name}.svg").read_text(encoding="utf-8")
        _svg_cache[name] = svg
    ic = QIcon()
    for s in _ICON_SIZES:
        ic.addPixmap(_render(svg, normal.name(), s), QIcon.Mode.Normal)
        ic.addPixmap(_render(svg, disabled.name(), s), QIcon.Mode.Disabled)
        ic.addPixmap(_render(svg, selected.name(), s), QIcon.Mode.Selected)
    _icon_cache[key] = ic
    return ic


# ------------------------------------------------------------ colors
_settings = AppSettings()  # what is currently applied; read by expiry_colors()


def current_settings() -> AppSettings:
    """The preferences currently in effect."""
    return _settings


def _readable_text(bg: QColor) -> QColor:
    return QColor("#1f2937") if bg.lightnessF() > 0.55 else QColor("#f9fafb")


def _blend(a: QColor, b: QColor, t: float) -> QColor:
    """Mix ``t`` of ``a`` into ``b``."""
    return QColor.fromRgbF(a.redF() * t + b.redF() * (1 - t),
                           a.greenF() * t + b.greenF() * (1 - t),
                           a.blueF() * t + b.blueF() * (1 - t))


def expiry_colors(expired: bool) -> tuple[QColor, QColor]:
    """(background, text) for an expired or expiring-soon cell in the current theme.

    The user picks one color per state; in dark mode it is muted toward the
    background so it does not glare.
    """
    c = QColor(_settings.expired_color if expired else _settings.expiring_color)
    if not c.isValid():
        c = QColor("#f8cbad" if expired else "#ffe699")
    if is_dark():
        base = QApplication.palette().color(QPalette.ColorRole.Base)
        c = _blend(c, base, 0.45)
    return c, _readable_text(c)


# --------------------------------------------------------------- manager
_system_font: QFont | None = None


def system_font() -> QFont:
    """The application font as it was before any user preference was applied."""
    global _system_font
    if _system_font is None:
        _system_font = QFont(QApplication.font())
    return QFont(_system_font)


class ThemeManager(QObject):
    """Applies and persists the user's appearance settings."""

    changed = Signal()

    def __init__(self, app: QApplication, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._app = app
        system_font()  # capture before we change it
        app.setStyle("Fusion")  # renders custom palettes the same on every OS
        self._settings = AppSettings.load()
        QGuiApplication.styleHints().colorSchemeChanged.connect(self._system_changed)
        self._apply()

    @property
    def settings(self) -> AppSettings:
        return self._settings.copy()

    @property
    def mode(self) -> ThemeMode:
        return ThemeMode(self._settings.theme)

    @property
    def dark(self) -> bool:
        if self.mode is ThemeMode.SYSTEM:
            return _system_prefers_dark()
        return self.mode is ThemeMode.DARK

    def set_mode(self, mode: ThemeMode) -> None:
        mode = ThemeMode(mode)
        if mode is not self.mode:
            self.apply_settings(self._settings.copy(theme=mode.value))

    def apply_settings(self, settings: AppSettings) -> None:
        """Apply, save and announce new settings."""
        self._settings = settings.validated()
        self._settings.save()
        self._apply()

    def _system_changed(self, *_) -> None:
        if self.mode is ThemeMode.SYSTEM:
            self._apply()

    def _apply(self) -> None:
        global _settings
        s = self._settings
        _settings = s
        set_expiry_warning_days(s.expiry_warning_days)

        pal = _dark_palette() if self.dark else _light_palette()
        accent = QColor(s.accent_color)
        if s.accent_color and accent.isValid():
            for group in (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive):
                pal.setColor(group, QPalette.ColorRole.Highlight, accent)
                pal.setColor(group, QPalette.ColorRole.Link, accent)
                pal.setColor(group, QPalette.ColorRole.HighlightedText, _readable_text(accent))
        self._app.setPalette(pal)

        font = system_font()
        if s.font_family:
            font.setFamily(s.font_family)
        if s.font_size:
            font.setPointSize(s.font_size)
        self._app.setFont(font)
        self.changed.emit()
