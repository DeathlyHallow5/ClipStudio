"""Colour themes. Every theme is a palette; one stylesheet template uses it,
so all themes share the same layout and only colours differ."""
import hashlib
import os
from pathlib import Path
from string import Template

PALETTES = {
    "Тёмная": dict(bg="#0f1115", sidebar="#0b0d11", surface="#171a21", surface2="#1f232c",
                   border="#2a303c", text="#e8eaf0", muted="#8b93a7", accent="#5b8cff",
                   accent_hover="#7aa2ff", accent_text="#ffffff", danger="#ff5c6c",
                   success="#3ecf8e", warning="#f5b84b", selection="#26324d"),
    "Светлая": dict(bg="#f3f5f9", sidebar="#e8ecf3", surface="#ffffff", surface2="#f5f7fb",
                    border="#dce1ea", text="#1b1f27", muted="#667085", accent="#3b6cf6",
                    accent_hover="#2f5be0", accent_text="#ffffff", danger="#e5484d",
                    success="#16a34a", warning="#c27c0e", selection="#dde6ff"),
    "Неон": dict(bg="#07090d", sidebar="#05070a", surface="#0e131b", surface2="#131b26",
                 border="#1d2c3b", text="#d6f6ff", muted="#6f8fa3", accent="#00e0ff",
                 accent_hover="#5cefff", accent_text="#00141a", danger="#ff4d8d",
                 success="#39ffb6", warning="#ffd166", selection="#0d3340"),
}
DEFAULT = "Тёмная"
THEMES = PALETTES  # names for the settings list

_ICON_DIR = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "ClipStudio" / "ui"
_SVG = {
    "check": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><path d="M3.5 8.5l3 3 6-7" '
             'fill="none" stroke="{c}" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    "down": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 12 12"><path d="M2.5 4.5l3.5 3.5 3.5-3.5" '
            'fill="none" stroke="{c}" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    "up": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 12 12"><path d="M2.5 7.5l3.5-3.5 3.5 3.5" '
          'fill="none" stroke="{c}" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>',
}


def _icons(p):
    """Small SVG files for check marks and arrows in the theme colours
    (Qt stylesheets can only take images from files)."""
    paths = {}
    for name, svg in _SVG.items():
        colour = p["accent_text"] if name == "check" else p["muted"]
        text = svg.format(c=colour)
        path = _ICON_DIR / f"{name}-{hashlib.md5(text.encode()).hexdigest()[:8]}.svg"
        try:
            if not path.exists():
                _ICON_DIR.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
            paths[name] = path.as_posix()
        except OSError:
            paths[name] = ""
    return paths


_QSS = Template("""
QWidget { background: $bg; color: $text; font-family: "Segoe UI"; font-size: 10pt; }
QLabel, QCheckBox, QRadioButton { background: transparent; }
QToolTip { background: $surface; color: $text; border: 1px solid $border; padding: 6px; border-radius: 6px; }

#sidebar { background: $sidebar; border-right: 1px solid $border; }
#brand { font-size: 15pt; font-weight: 700; padding: 20px 18px 18px 20px; }
QPushButton#nav { text-align: left; padding: 10px 14px; margin: 1px 10px; border: none; border-radius: 8px;
                  background: transparent; color: $muted; font-size: 10.5pt; }
QPushButton#nav:hover { background: $surface2; color: $text; }
QPushButton#nav:checked { background: $selection; color: $text; font-weight: 600; }
QPushButton#nav:disabled { color: $border; }
#sidebarNote { color: $muted; font-size: 8.5pt; padding: 12px 20px; }

#pageTitle { font-size: 19pt; font-weight: 700; }
#pageSubtitle { color: $muted; font-size: 10pt; }
QFrame#card { background: $surface; border: 1px solid $border; border-radius: 12px; }
#cardTitle { font-size: 11pt; font-weight: 600; }
#muted { color: $muted; }
#notice { background: $surface2; border: 1px solid $border; border-left: 3px solid $warning;
          border-radius: 8px; padding: 10px 12px; color: $muted; }

QLineEdit, QSpinBox, QComboBox, QTimeEdit, QPlainTextEdit {
    background: $surface2; border: 1px solid $border; border-radius: 8px; padding: 6px 10px;
    selection-background-color: $accent; selection-color: $accent_text; min-height: 20px; }
QLineEdit:focus, QSpinBox:focus, QComboBox:focus, QTimeEdit:focus, QPlainTextEdit:focus { border-color: $accent; }
QLineEdit:disabled, QSpinBox:disabled, QComboBox:disabled { color: $muted; }
QComboBox::drop-down { border: none; width: 26px; }
QComboBox::down-arrow { image: url("$down"); width: 12px; height: 12px; }
QComboBox QAbstractItemView { background: $surface; border: 1px solid $border; border-radius: 6px; padding: 4px;
    selection-background-color: $selection; selection-color: $text; outline: 0; }
QSpinBox, QTimeEdit { padding-right: 22px; }
QSpinBox::up-button, QTimeEdit::up-button { subcontrol-origin: border; subcontrol-position: top right;
    width: 20px; border: none; background: transparent; }
QSpinBox::down-button, QTimeEdit::down-button { subcontrol-origin: border; subcontrol-position: bottom right;
    width: 20px; border: none; background: transparent; }
QSpinBox::up-arrow, QTimeEdit::up-arrow { image: url("$up"); width: 10px; height: 10px; }
QSpinBox::down-arrow, QTimeEdit::down-arrow { image: url("$down"); width: 10px; height: 10px; }

QPushButton { background: $surface2; color: $text; border: 1px solid $border; border-radius: 8px; padding: 7px 14px; }
QPushButton:hover { border-color: $accent; }
QPushButton:pressed { background: $selection; }
QPushButton:disabled { color: $muted; border-color: $border; background: $surface; }
QPushButton[kind="primary"] { background: $accent; color: $accent_text; border: 1px solid $accent; font-weight: 600; padding: 9px 20px; }
QPushButton[kind="primary"]:hover { background: $accent_hover; border-color: $accent_hover; }
QPushButton[kind="primary"]:disabled { background: $surface2; color: $muted; border-color: $border; }
QPushButton[kind="danger"]:hover { border-color: $danger; color: $danger; }
QPushButton#segment { border-radius: 0; padding: 8px 20px; background: $surface; color: $muted; }
QPushButton#segment:checked { background: $accent; color: $accent_text; border-color: $accent; }
QPushButton#segment[segpos="first"] { border-top-left-radius: 8px; border-bottom-left-radius: 8px; }
QPushButton#segment[segpos="last"] { border-top-right-radius: 8px; border-bottom-right-radius: 8px; }

QCheckBox { spacing: 8px; }
QCheckBox::indicator { width: 18px; height: 18px; border-radius: 5px; border: 1px solid $border; background: $surface2; }
QCheckBox::indicator:hover { border-color: $accent; }
QCheckBox::indicator:checked { background: $accent; border-color: $accent; image: url("$check"); }
QCheckBox:disabled { color: $muted; }

QTableWidget { background: $surface; alternate-background-color: $surface2; border: none; gridline-color: transparent;
    selection-background-color: $selection; selection-color: $text; outline: 0; }
QTableWidget::item { padding: 4px 8px; border: none; }
QHeaderView { background: $surface; }
QHeaderView::section { background: $surface; color: $muted; border: none; border-bottom: 1px solid $border;
    padding: 8px; font-weight: 600; }
QTableCornerButton::section { background: $surface; border: none; }

QListWidget { background: $surface; border: none; outline: 0; }
QListWidget::item { border-radius: 10px; padding: 6px; color: $text; }
QListWidget::item:hover { background: $surface2; }
QListWidget::item:selected { background: $selection; color: $text; }

QProgressBar { background: $surface2; border: none; border-radius: 5px; max-height: 10px; text-align: center;
    color: transparent; }
QProgressBar::chunk { background: $accent; border-radius: 5px; }
QStatusBar { background: $sidebar; color: $muted; border-top: 1px solid $border; }
QStatusBar::item { border: none; }
QStatusBar QLabel { color: $muted; padding: 0 6px; }

QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: $border; border-radius: 4px; min-height: 30px; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal { background: $border; border-radius: 4px; min-width: 30px; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QScrollArea { border: none; background: transparent; }
QMenu { background: $surface; border: 1px solid $border; padding: 4px; border-radius: 8px; }
QMenu::item { padding: 6px 18px; border-radius: 6px; }
QMenu::item:selected { background: $selection; }
""")


def palette(name):
    return PALETTES.get(name, PALETTES[DEFAULT])


def stylesheet(name):
    p = palette(name)
    return _QSS.substitute(**p, **_icons(p))
