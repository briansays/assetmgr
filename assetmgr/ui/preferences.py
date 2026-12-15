"""Application Preferences window."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QFontInfo, QIcon, QPixmap
from PySide6.QtWidgets import (
    QLineEdit,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFontComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .tree_model import _login_name
from .settings import (
    BACKUPS_RANGE,
    FONT_SIZE_RANGE,
    TOOLBAR_STYLES,
    WARNING_DAYS_RANGE,
    AppSettings,
)
from .theme import system_font

_FALLBACK_FAMILIES = ("SF Pro Text", "SF Pro", "Helvetica Neue", "Segoe UI", "Noto Sans",
                     "Cantarell", "DejaVu Sans", "Arial")


def _system_family_label() -> str:
    """A readable name for the system font (macOS reports a hidden '.Apple…' name)."""
    fam = QFontInfo(system_font()).family()
    return "System UI" if fam.startswith(".") else fam


def _closest_listed_family() -> str:
    """The system font's family if the font list shows it, else a similar listed one."""
    families = set(QFontDatabase.families())
    fam = QFontInfo(system_font()).family()
    if fam in families and not fam.startswith("."):
        return fam
    return next((f for f in _FALLBACK_FAMILIES if f in families), fam)


_THEMES = {"system": "Match system", "light": "Light", "dark": "Dark"}


class ColorButton(QWidget):
    """A swatch button that opens a color picker, with an optional reset."""

    changed = Signal()

    def __init__(self, color: str, default: str, default_label: str = "Default",
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._color = color
        self._default = default
        self._default_label = default_label
        self.button = QPushButton()
        self.button.clicked.connect(self._pick)
        self.reset = QPushButton("Reset")
        self.reset.clicked.connect(lambda: self.set_color(self._default))
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.button)
        lay.addWidget(self.reset)
        lay.addStretch(1)
        self._refresh()

    def color(self) -> str:
        return self._color

    def set_color(self, color: str) -> None:
        if color != self._color:
            self._color = color
            self._refresh()
            self.changed.emit()

    def _refresh(self) -> None:
        if self._color:
            pm = QPixmap(28, 14)
            pm.fill(QColor(self._color))
            self.button.setIcon(QIcon(pm))
            self.button.setText(self._color.upper())
        else:
            self.button.setIcon(QIcon())
            self.button.setText(self._default_label)
        self.reset.setEnabled(self._color != self._default)

    def _pick(self) -> None:
        start = QColor(self._color) if self._color else self.palette().highlight().color()
        c = QColorDialog.getColor(start, self, "Choose Color")
        if c.isValid():
            self.set_color(c.name())


class PreferencesDialog(QDialog):
    """Edits a copy of :class:`AppSettings`.

    ``applied`` is emitted with the new settings on Apply and on OK.
    """

    applied = Signal(object)

    def __init__(self, settings: AppSettings, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Preferences")
        self._initial = settings.copy()

        tabs = QTabWidget()
        tabs.addTab(self._appearance_tab(), "Appearance")
        tabs.addTab(self._font_tab(), "Font")
        tabs.addTab(self._general_tab(), "General")

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
            | QDialogButtonBox.StandardButton.Apply
            | QDialogButtonBox.StandardButton.RestoreDefaults)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.buttons.button(QDialogButtonBox.StandardButton.Apply).clicked.connect(self.apply)
        self.buttons.button(QDialogButtonBox.StandardButton.RestoreDefaults).clicked.connect(
            lambda: self._load(AppSettings()))

        lay = QVBoxLayout(self)
        lay.addWidget(tabs)
        lay.addWidget(self.buttons)

        self._load(settings)
        self.resize(480, self.sizeHint().height())

    # ----------------------------------------------------------------- tabs
    def _appearance_tab(self) -> QWidget:
        self.theme_combo = QComboBox()
        for key, label in _THEMES.items():
            self.theme_combo.addItem(label, key)
        self.accent = ColorButton("", "", "Theme default")
        self.alt_rows = QCheckBox("Alternate row background colors")
        self.toolbar_combo = QComboBox()
        for key, label in TOOLBAR_STYLES.items():
            self.toolbar_combo.addItem(label, key)

        form = QFormLayout()
        form.addRow("Theme:", self.theme_combo)
        form.addRow("Accent color:", self.accent)
        form.addRow("Toolbar buttons:", self.toolbar_combo)
        form.addRow("", self.alt_rows)

        d = AppSettings()
        self.expired_color = ColorButton(d.expired_color, d.expired_color)
        self.expiring_color = ColorButton(d.expiring_color, d.expiring_color)
        exp_form = QFormLayout()
        exp_form.addRow("Expired:", self.expired_color)
        exp_form.addRow("Expiring soon:", self.expiring_color)
        note = QLabel("In dark mode these colors are muted automatically.")
        note.setEnabled(False)
        exp_form.addRow("", note)
        exp_box = QGroupBox("Expiration highlight colors")
        exp_box.setLayout(exp_form)

        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addLayout(form)
        lay.addWidget(exp_box)
        lay.addStretch(1)
        return w

    def _font_tab(self) -> QWidget:
        sysf = system_font()
        self.system_font_check = QCheckBox(
            f"Use the system font ({_system_family_label()})")
        self.system_font_check.toggled.connect(self._update_font_enabled)
        self.font_combo = QFontComboBox()
        self.size_spin = QSpinBox()
        self.size_spin.setRange(*FONT_SIZE_RANGE)
        self.size_spin.setSuffix(" pt")
        self.size_reset = QPushButton(f"Default ({sysf.pointSize()} pt)")
        self.size_reset.clicked.connect(lambda: self.size_spin.setValue(sysf.pointSize()))
        size_row = QHBoxLayout()
        size_row.addWidget(self.size_spin)
        size_row.addWidget(self.size_reset)
        size_row.addStretch(1)

        self.preview = QLabel("Compute Node 01  ·  AM-00002  ·  R760  ·  2027-01-04")
        self.preview.setMinimumHeight(48)
        self.preview.setFrameShape(QLabel.Shape.StyledPanel)
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)

        for sig in (self.system_font_check.toggled, self.font_combo.currentFontChanged,
                    self.size_spin.valueChanged):
            sig.connect(self._update_preview)

        form = QFormLayout()
        form.addRow("", self.system_font_check)
        form.addRow("Font:", self.font_combo)
        form.addRow("Size:", size_row)
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addLayout(form)
        lay.addWidget(QLabel("Preview:"))
        lay.addWidget(self.preview)
        lay.addStretch(1)
        return w

    def _general_tab(self) -> QWidget:
        self.reopen_check = QCheckBox("Reopen the last database on startup")
        self.autocomplete_check = QCheckBox("Suggest values already used in a column while typing")
        self.anywhere_check = QCheckBox("Match anywhere in the text, not just the beginning")
        self.autocomplete_check.toggled.connect(self.anywhere_check.setEnabled)
        self.history_name_edit = QLineEdit()
        self.history_name_edit.setPlaceholderText(_login_name() or "Your name")
        self.history_name_edit.setToolTip(
            "The name that the change history shows for your changes. "
            "Leave it empty to use your login name.")
        self.backups_spin = QSpinBox()
        self.backups_spin.setRange(*BACKUPS_RANGE)
        self.backups_spin.setSpecialValueText("Off")
        self.backups_spin.setSuffix(" backups")
        self.backups_spin.setMaximumWidth(140)
        self.backups_spin.setToolTip(
            "Before each save, copy the file into a \u201c<name> backups\u201d folder next "
            "to it, and keep this many of the newest copies")
        self.notify_check = QCheckBox("Notify me about expired items and overdue loans")
        self.notify_check.setToolTip(
            "Once a day for each database: when it opens, and when the date changes while "
            "it is open. An icon in the system tray (the menu bar on macOS) shows while "
            "items need attention.")
        self.warning_spin = QSpinBox()
        self.warning_spin.setRange(*WARNING_DAYS_RANGE)
        self.warning_spin.setSuffix(" days")
        self.warning_spin.setMaximumWidth(140)
        form = QFormLayout()
        form.addRow("", self.reopen_check)
        form.addRow("Autocomplete:", self.autocomplete_check)
        form.addRow("", self.anywhere_check)
        form.addRow("Warn before expiration:", self.warning_spin)
        form.addRow("", self.notify_check)
        form.addRow("Name in change history:", self.history_name_edit)
        form.addRow("Keep when saving:", self.backups_spin)
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addLayout(form)
        lay.addStretch(1)
        return w

    # -------------------------------------------------------------- values
    def _load(self, s: AppSettings) -> None:
        self.theme_combo.setCurrentIndex(max(0, self.theme_combo.findData(s.theme)))
        self.accent.set_color(s.accent_color)
        self.alt_rows.setChecked(s.alternating_rows)
        self.toolbar_combo.setCurrentIndex(max(0, self.toolbar_combo.findData(s.toolbar_style)))
        self.expired_color.set_color(s.expired_color)
        self.expiring_color.set_color(s.expiring_color)
        sysf = system_font()
        self.system_font_check.setChecked(not s.font_family)
        self.font_combo.setCurrentFont(QFont(s.font_family or _closest_listed_family()))
        self.size_spin.setValue(s.font_size or sysf.pointSize())
        self.reopen_check.setChecked(s.reopen_last_file)
        self.autocomplete_check.setChecked(s.autocomplete)
        self.anywhere_check.setChecked(s.autocomplete_anywhere)
        self.history_name_edit.setText(s.history_name)
        self.backups_spin.setValue(s.backups_keep)
        self.anywhere_check.setEnabled(s.autocomplete)
        self.warning_spin.setValue(s.expiry_warning_days)
        self.notify_check.setChecked(s.notify)
        self._update_font_enabled()
        self._update_preview()

    def settings(self) -> AppSettings:
        sysf = system_font()
        size = self.size_spin.value()
        return AppSettings(
            theme=self.theme_combo.currentData(),
            accent_color=self.accent.color(),
            alternating_rows=self.alt_rows.isChecked(),
            toolbar_style=self.toolbar_combo.currentData(),
            font_family="" if self.system_font_check.isChecked()
            else self.font_combo.currentFont().family(),
            font_size=0 if size == sysf.pointSize() else size,
            expiry_warning_days=self.warning_spin.value(),
            expired_color=self.expired_color.color(),
            expiring_color=self.expiring_color.color(),
            reopen_last_file=self.reopen_check.isChecked(),
            autocomplete=self.autocomplete_check.isChecked(),
            autocomplete_anywhere=self.anywhere_check.isChecked(),
            history_name=self.history_name_edit.text().strip(),
            backups_keep=self.backups_spin.value(),
            notify=self.notify_check.isChecked(),
        )

    def _update_font_enabled(self) -> None:
        self.font_combo.setEnabled(not self.system_font_check.isChecked())

    def _update_preview(self, *_) -> None:
        f = system_font() if self.system_font_check.isChecked() else QFont(
            self.font_combo.currentFont())
        f.setPointSize(self.size_spin.value())
        self.preview.setFont(f)
        self.size_reset.setEnabled(self.size_spin.value() != system_font().pointSize())

    # ------------------------------------------------------------- buttons
    def apply(self) -> None:
        self.applied.emit(self.settings())

    def accept(self) -> None:
        self.apply()
        super().accept()
