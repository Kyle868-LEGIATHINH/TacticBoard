"""Original QSS themes for the Neon Chess desktop application."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class BoardPalette:
    name: str
    label: str
    light: str
    dark: str
    light_active: str
    dark_active: str
    border: str


BOARD_PALETTES: dict[str, BoardPalette] = {
    "ocean": BoardPalette("ocean", "Đại dương", "#edf1f6", "#6f9bd1", "#f7ee86", "#d9c247", "#2f4662"),
    "forest": BoardPalette("forest", "Rừng xanh", "#eeeed2", "#769656", "#f6f669", "#baca44", "#3f5632"),
    "walnut": BoardPalette("walnut", "Gỗ óc chó", "#f0d9b5", "#b58863", "#f6e36b", "#c9a84a", "#6f4e32"),
    "neon": BoardPalette("neon", "Neon", "#d9f7e2", "#245b3c", "#e8ff87", "#3f8c55", "#1c4a2f"),
    "midnight": BoardPalette("midnight", "Nửa đêm", "#cfd8e8", "#3b4a68", "#f0dc78", "#827645", "#26324a"),
}

PIECE_SETS = {
    "classic": "Cổ điển",
    "neon": "Neon",
}

THEME_OPTIONS = {
    "neon": "Neon xanh",
    "amber": "Hổ phách",
    "ice": "Băng lam",
    "magenta": "Hồng tím",
}


def build_stylesheet(*, dark: bool = True, accent_theme: str = "neon") -> str:
    """Return a complete QSS stylesheet for the current visual mode."""
    accents = {
        "neon": ("#7ee787", "#57d66b", "rgba(126, 231, 135, 0.14)", "#0c1b10"),
        "amber": ("#f2c94c", "#d9ad2f", "rgba(242, 201, 76, 0.14)", "#1d1707"),
        "ice": ("#7cc8ff", "#4fa8e8", "rgba(124, 200, 255, 0.14)", "#081722"),
        "magenta": ("#e58cff", "#c86be8", "rgba(229, 140, 255, 0.14)", "#1a0a20"),
    }
    accent, accent_strong, accent_soft, accent_ink = accents.get(accent_theme, accents["neon"])

    if dark:
        bg0, bg1, bg2, bg3 = "#0d1210", "#111814", "#151e19", "#1b2721"
        panel, panel2 = "#17211c", "#1d2a23"
        line, line_soft = "#2b3a31", "rgba(126, 231, 135, 0.18)"
        text, text2, text_dim, text_faint = "#eef6f0", "#c2d2c7", "#8ea397", "#5d7064"
        blue, blue_soft = "#4f9cf9", "rgba(79, 156, 249, 0.16)"
        yellow, orange, red, purple = "#f2c94c", "#f2994a", "#eb5757", "#b99cff"
        disabled_bg, disabled_text = "#121a16", "#4e6255"
    else:
        bg0, bg1, bg2, bg3 = "#eef2ef", "#f7faf8", "#ffffff", "#e6ece8"
        panel, panel2 = "#ffffff", "#f2f6f3"
        line, line_soft = "#d5dfd8", "rgba(23, 110, 56, 0.18)"
        text, text2, text_dim, text_faint = "#15231a", "#2f4237", "#5c7264", "#8ba095"
        blue, blue_soft = "#2f7fd6", "rgba(47, 127, 214, 0.13)"
        yellow, orange, red, purple = "#b98916", "#c46a20", "#c53f3f", "#7d5bd6"
        disabled_bg, disabled_text = "#e3e9e5", "#9aaca1"

    return f"""
* {{
    font-family: "Inter", "Segoe UI", "SF Pro Display", system-ui, sans-serif;
    font-size: 13px;
    color: {text};
    outline: none;
}}
QMainWindow, QWidget#Root {{
    background: {bg0};
}}
QWidget#Sidebar {{
    background: {bg1};
    border-right: 1px solid {line};
}}
QLabel#BrandTitle {{
    font-family: "JetBrains Mono", "Menlo", "Consolas", monospace;
    font-size: 18px;
    font-weight: 800;
    color: {text};
}}
QLabel#BrandSub {{
    color: {text_faint};
    font-size: 10px;
    letter-spacing: 1px;
}}
QLabel#PageTitle {{
    font-size: 22px;
    font-weight: 750;
    color: {text};
}}
QLabel#PageSubtitle {{
    color: {text_dim};
    font-size: 12px;
}}
QLabel#SectionTitle {{
    font-size: 11px;
    font-weight: 750;
    color: {text_dim};
    letter-spacing: 1px;
}}
QLabel#Muted {{ color: {text_dim}; }}
QLabel#Faint {{ color: {text_faint}; font-size: 11px; }}
QLabel#DangerText {{ color: {red}; font-size: 12px; font-weight: 600; }}
QLabel#Toast {{
    background: {panel2};
    border-bottom: 1px solid {line};
    color: {text};
    padding: 7px 14px;
    font-weight: 600;
}}
QLabel#Toast[level="success"] {{
    background: {accent_soft};
    color: {accent};
}}
QLabel#Toast[level="error"] {{
    background: rgba(235, 87, 87, 0.16);
    color: {red};
}}
QLabel#EngineBadge {{
    background: {accent_soft};
    border: 1px solid {line_soft};
    border-radius: 8px;
    padding: 2px 8px;
    color: {accent};
    font-size: 10px;
    font-weight: 700;
}}
QLabel#Accent {{ color: {accent}; font-weight: 700; }}
QLabel#Mono {{
    font-family: "JetBrains Mono", "Menlo", "Consolas", monospace;
}}
QLabel#CardTitle {{
    font-weight: 700;
    color: {text};
}}
QFrame#Panel, QFrame#Card, QFrame#Topbar {{
    background: {panel};
    border: 1px solid {line};
    border-radius: 14px;
}}
QFrame#Topbar {{
    border-radius: 0px;
    border-left: 0;
    border-right: 0;
    border-top: 0;
}}
QFrame#CardFlat {{
    background: {bg2};
    border: 1px solid {line};
    border-radius: 10px;
}}
QFrame#CoachBox {{
    background: {bg2};
    border: 1px solid {line};
    border-left: 3px solid {accent};
    border-radius: 10px;
}}
QFrame#SidebarEngine {{
    background: {bg2};
    border: 1px solid {line};
    border-radius: 10px;
}}
QPushButton {{
    background: {bg2};
    border: 1px solid {line};
    border-radius: 9px;
    padding: 8px 13px;
    color: {text2};
    font-weight: 600;
}}
QPushButton:hover {{
    background: {bg3};
    color: {text};
    border-color: {accent_strong};
}}
QPushButton:pressed {{
    background: {accent_soft};
}}
QPushButton:disabled {{
    background: {disabled_bg};
    color: {disabled_text};
    border-color: {line};
}}
QPushButton#Primary {{
    background: {accent};
    color: {accent_ink};
    border: 1px solid {accent_strong};
}}
QPushButton#Primary:hover {{
    background: {accent_strong};
}}
QPushButton#Danger {{
    color: {red};
    border-color: rgba(235, 87, 87, 0.35);
}}
QPushButton#Danger:hover {{
    background: rgba(235, 87, 87, 0.15);
    border-color: {red};
}}
QPushButton#Blue {{
    color: {blue};
    border-color: rgba(79, 156, 249, 0.35);
}}
QPushButton#Blue:hover {{
    background: {blue_soft};
    border-color: {blue};
}}
QPushButton#NavItem {{
    text-align: left;
    padding: 10px 12px;
    border: 0;
    border-radius: 10px;
    background: transparent;
    color: {text_dim};
    font-weight: 650;
}}
QPushButton#NavItem:hover {{
    background: {bg3};
    color: {text};
}}
QPushButton#NavItem:checked {{
    background: {accent_soft};
    color: {accent};
    border-left: 3px solid {accent};
}}
QPushButton#PillTab {{
    padding: 6px 12px;
    border-radius: 8px;
    background: transparent;
    color: {text_dim};
    border: 1px solid transparent;
}}
QPushButton#PillTab:checked {{
    background: {accent_soft};
    color: {accent};
    border-color: {line_soft};
}}
QPushButton#MoveCell {{
    background: transparent;
    border: 0;
    border-radius: 6px;
    padding: 4px 6px;
    text-align: left;
    font-family: "JetBrains Mono", "Menlo", monospace;
    font-size: 12px;
    color: {text2};
}}
QPushButton#MoveCell:hover {{
    background: {bg3};
}}
QPushButton#MoveCell[active="true"] {{
    background: {accent_soft};
    color: {accent};
    font-weight: 700;
}}
QPushButton#IconButton {{
    padding: 6px;
    min-width: 30px;
    min-height: 30px;
    border-radius: 8px;
    background: transparent;
    border: 1px solid transparent;
}}
QPushButton#IconButton:hover {{
    background: {bg3};
    border-color: {line};
}}
QPushButton#LessonCard, QPushButton#PuzzleRow, QPushButton#MomentItem {{
    text-align: left;
    background: {bg2};
    border: 1px solid {line};
    border-radius: 10px;
    padding: 11px;
}}
QPushButton#LessonCard:hover, QPushButton#PuzzleRow:hover, QPushButton#MomentItem:hover {{
    border-color: {accent};
    background: {bg3};
}}
QPushButton#PuzzleRow[active="true"] {{
    border-color: {accent};
    background: {accent_soft};
}}
QPushButton#ChoiceCard {{
    text-align: left;
    padding: 12px;
    border-radius: 10px;
    background: {bg2};
    border: 1px solid {line};
}}
QPushButton#ChoiceCard:checked {{
    background: {accent_soft};
    border-color: {accent};
}}
QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
    background: {bg2};
    border: 1px solid {line};
    border-radius: 9px;
    padding: 7px 10px;
    color: {text};
    selection-background-color: {accent_soft};
    selection-color: {accent};
}}
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QComboBox:focus {{
    border-color: {accent};
}}
QComboBox::drop-down {{
    border: 0;
    width: 22px;
}}
QComboBox QAbstractItemView {{
    background: {panel};
    border: 1px solid {line};
    selection-background-color: {accent_soft};
    selection-color: {accent};
    outline: none;
}}
QCheckBox {{
    spacing: 8px;
    color: {text2};
}}
QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid {line};
    background: {bg2};
}}
QCheckBox::indicator:checked {{
    background: {accent};
    border-color: {accent_strong};
}}
QScrollArea {{
    background: transparent;
    border: 0;
}}
QScrollArea > QWidget > QWidget {{
    background: transparent;
}}
QAbstractScrollArea::corner {{
    background: transparent;
}}
QListWidget, QListView {{
    background: {bg2};
    border: 1px solid {line};
    border-radius: 10px;
    color: {text};
    padding: 4px;
}}
QListWidget::item, QListView::item {{
    padding: 8px 6px;
    border-radius: 7px;
    color: {text};
}}
QListWidget::item:hover, QListView::item:hover {{
    background: {bg3};
}}
QListWidget::item:selected, QListView::item:selected {{
    background: {accent_soft};
    color: {accent};
}}
QScrollBar:vertical {{
    width: 8px;
    background: transparent;
}}
QScrollBar::handle:vertical {{
    background: {line};
    border-radius: 4px;
    min-height: 24px;
}}
QScrollBar::handle:vertical:hover {{
    background: {text_faint};
}}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QProgressBar {{
    background: {bg2};
    border: 1px solid {line};
    border-radius: 6px;
    text-align: center;
    color: {text2};
    height: 14px;
}}
QProgressBar::chunk {{
    background: {accent};
    border-radius: 5px;
}}
QTableWidget {{
    background: {bg2};
    alternate-background-color: {bg1};
    border: 1px solid {line};
    border-radius: 10px;
    gridline-color: {line};
    selection-background-color: {accent_soft};
    selection-color: {accent};
}}
QHeaderView::section {{
    background: {bg3};
    color: {text_dim};
    border: 0;
    border-bottom: 1px solid {line};
    padding: 7px;
    font-size: 11px;
    font-weight: 700;
}}
QTabWidget::pane {{
    border: 1px solid {line};
    border-radius: 10px;
    background: {panel};
}}
QTabBar::tab {{
    background: transparent;
    color: {text_dim};
    padding: 8px 14px;
    border-bottom: 2px solid transparent;
}}
QTabBar::tab:selected {{
    color: {accent};
    border-bottom: 2px solid {accent};
}}
QDialog {{
    background: {bg0};
}}
QToolTip {{
    background: {panel2};
    color: {text};
    border: 1px solid {accent};
    padding: 5px;
    border-radius: 6px;
}}
QMessageBox {{
    background: {bg1};
}}
QLabel#Badge {{
    background: {bg3};
    border: 1px solid {line};
    border-radius: 8px;
    padding: 3px 8px;
    color: {text_dim};
    font-size: 11px;
    font-weight: 650;
}}
QLabel#BadgeAccent {{
    background: {accent_soft};
    border: 1px solid {line_soft};
    border-radius: 8px;
    padding: 3px 8px;
    color: {accent};
    font-size: 11px;
    font-weight: 700;
}}
QLabel#BadgeBlue {{
    background: {blue_soft};
    border: 1px solid rgba(79, 156, 249, 0.35);
    border-radius: 8px;
    padding: 3px 8px;
    color: {blue};
    font-size: 11px;
    font-weight: 700;
}}
QLabel#BadgeDanger {{
    background: rgba(235, 87, 87, 0.16);
    border: 1px solid rgba(235, 87, 87, 0.35);
    border-radius: 8px;
    padding: 3px 8px;
    color: {red};
    font-size: 11px;
    font-weight: 700;
}}
QLabel#BadgeWarn {{
    background: rgba(242, 201, 76, 0.14);
    border: 1px solid rgba(242, 201, 76, 0.35);
    border-radius: 8px;
    padding: 3px 8px;
    color: {yellow};
    font-size: 11px;
    font-weight: 700;
}}
QToolButton {{
    background: transparent;
    border: 0;
}}
QMenu {{
    background: {panel};
    border: 1px solid {line};
    border-radius: 8px;
    padding: 5px;
}}
QMenu::item {{
    padding: 7px 18px;
    border-radius: 6px;
}}
QMenu::item:selected {{
    background: {accent_soft};
    color: {accent};
}}
"""


__all__ = [
    "BoardPalette",
    "BOARD_PALETTES",
    "PIECE_SETS",
    "THEME_OPTIONS",
    "build_stylesheet",
]
