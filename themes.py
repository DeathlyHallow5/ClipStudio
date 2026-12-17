"""Colour themes. Every theme is a palette; one stylesheet template uses it,
so all themes share the same layout and only colours differ."""
import hashlib
import os
from pathlib import Path
from string import Template

# Near-black ground, warm white ink and one loud accent; the light theme is
# cream and ink. "lit" colours the found moments on the editing timeline.
PALETTES = {
    "Тёмная": dict(bg="#0a0a0c", sidebar="#0a0a0c", surface="#121215", surface2="#1a1a1f",
                   border="#26262d", text="#f3f1ea", muted="#8d8b93", accent="#d7ff3a",
                   accent_hover="#e6ff7a", accent_text="#0a0a0c", danger="#ff5a4e",
                   success="#3be3a0", warning="#ffb547", selection="#25281a", bar="#34343c", lit="#d7ff3a"),
    "Светлая": dict(bg="#f3f1ea", sidebar="#ebe8df", surface="#fbfaf6", surface2="#f0eee6",
                    border="#dcd8cc", text="#111113", muted="#6d6a63", accent="#111113",
                    accent_hover="#2c2c31", accent_text="#f3f1ea", danger="#d93a2b",
                    success="#14864f", warning="#b36b00", selection="#e3dfd2", bar="#d6d2c6", lit="#ff4f1f"),
    "Неон": dict(bg="#06080c", sidebar="#06080c", surface="#0c1118", surface2="#121a24",
                 border="#1c2a38", text="#d9f7ff", muted="#6f8fa3", accent="#00e0ff",
                 accent_hover="#5cefff", accent_text="#00141a", danger="#ff4d8d",
                 success="#39ffb6", warning="#ffd166", selection="#0b2c38", bar="#16222e", lit="#ff3da8"),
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
#brand { font-family: "Bahnschrift"; font-size: 18pt; font-weight: 700; padding: 22px 18px 4px 22px; }
#brandNote { font-family: "Consolas"; font-size: 8pt; color: $muted; padding: 0 22px 18px 23px; }
QPushButton#nav { text-align: left; padding: 10px 16px; margin: 1px 10px; border: none; border-radius: 16px;
                  background: transparent; color: $muted; font-size: 10.5pt; }
QPushButton#nav:hover { color: $text; }
QPushButton#nav:checked { background: transparent; color: $text; font-weight: 600; }
QPushButton#nav:disabled { color: $border; }
#sidebarNote { color: $muted; font-family: "Consolas"; font-size: 8pt; padding: 12px 22px; }

#kicker { font-family: "Consolas"; font-size: 8.5pt; color: $muted; }
#pageSubtitle { color: $muted; font-size: 10.5pt; }
QFrame#card { background: $surface; border: 1px solid $border; border-radius: 18px; }
QFrame#hero { background: $surface; border: 1px solid $border; border-radius: 22px; }
#cardTitle { font-family: "Bahnschrift"; font-size: 13pt; font-weight: 600; }
#muted { color: $muted; }
#notice { background: $surface2; border: 1px solid $border; border-left: 3px solid $warning;
          border-radius: 12px; padding: 10px 14px; color: $muted; }

QLineEdit, QSpinBox, QComboBox, QTimeEdit, QPlainTextEdit {
    background: $surface2; border: 1px solid $border; border-radius: 12px; padding: 7px 12px;
    selection-background-color: $accent; selection-color: $accent_text; min-height: 20px; }
QLineEdit:focus, QSpinBox:focus, QComboBox:focus, QTimeEdit:focus, QPlainTextEdit:focus { border-color: $accent; }
QLineEdit:disabled, QSpinBox:disabled, QComboBox:disabled { color: $muted; }
QComboBox::drop-down { border: none; width: 26px; }
QComboBox::down-arrow { image: url("$down"); width: 12px; height: 12px; }
QComboBox QAbstractItemView { background: $surface; border: 1px solid $border; border-radius: 10px; padding: 4px;
    selection-background-color: $selection; selection-color: $text; outline: 0; }
QSpinBox, QTimeEdit { padding-right: 22px; }
QSpinBox::up-button, QTimeEdit::up-button { subcontrol-origin: border; subcontrol-position: top right;
    width: 20px; border: none; background: transparent; }
QSpinBox::down-button, QTimeEdit::down-button { subcontrol-origin: border; subcontrol-position: bottom right;
    width: 20px; border: none; background: transparent; }
QSpinBox::up-arrow, QTimeEdit::up-arrow { image: url("$up"); width: 10px; height: 10px; }
QSpinBox::down-arrow, QTimeEdit::down-arrow { image: url("$down"); width: 10px; height: 10px; }

QPushButton { background: $surface2; color: $text; border: 1px solid $border; border-radius: 16px; padding: 8px 18px; }
QPushButton:hover { border-color: $text; }
QPushButton:pressed { background: $selection; }
QPushButton:disabled { color: $muted; border-color: $border; background: $surface; }
QPushButton[kind="primary"] { background: $accent; color: $accent_text; border: 1px solid $accent; font-weight: 700;
    padding: 9px 24px; border-radius: 16px; min-height: 16px; }
QPushButton[kind="primary"]:hover { background: $accent_hover; border-color: $accent_hover; }
QPushButton[kind="primary"]:disabled { background: $surface2; color: $muted; border-color: $border; }
QPushButton[kind="danger"]:hover { border-color: $danger; color: $danger; }
QPushButton#segment { border-radius: 0; padding: 9px 22px; background: $surface; color: $muted; font-weight: 600; }
QPushButton#segment:hover { color: $text; border-color: $border; }
QPushButton#segment:checked { background: $text; color: $bg; border-color: $text; }
QPushButton#segment[segpos="first"] { border-top-left-radius: 16px; border-bottom-left-radius: 16px; }
QPushButton#segment[segpos="last"] { border-top-right-radius: 16px; border-bottom-right-radius: 16px; }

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
    padding: 8px; font-family: "Consolas"; font-size: 8.5pt; }
QTableCornerButton::section { background: $surface; border: none; }

QListWidget { background: $surface; border: none; outline: 0; }
QListWidget::item { border-radius: 14px; padding: 6px; color: $text; }
QListWidget::item:hover { background: $surface2; }
QListWidget::item:selected { background: $selection; color: $text; }

QProgressBar { background: $surface2; border: none; border-radius: 3px; max-height: 6px; text-align: center;
    color: transparent; }
QProgressBar::chunk { background: $accent; border-radius: 3px; }
QStatusBar { background: $sidebar; color: $muted; border-top: 1px solid $border; font-family: "Consolas"; font-size: 8.5pt; }
QStatusBar::item { border: none; }
QStatusBar QLabel { color: $muted; padding: 0 6px; }

QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: $border; border-radius: 4px; min-height: 30px; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal { background: $border; border-radius: 4px; min-width: 30px; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QScrollArea { border: none; background: transparent; }
QMenu { background: $surface; border: 1px solid $border; padding: 4px; border-radius: 12px; }
QMenu::item { padding: 6px 18px; border-radius: 6px; }
QMenu::item:selected { background: $selection; }
""")


def palette(name):
    return PALETTES.get(name, PALETTES[DEFAULT])


def stylesheet(name):
    p = palette(name)
    return _QSS.substitute(**p, **_icons(p))
