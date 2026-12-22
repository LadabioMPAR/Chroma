"""Cores, fonte, números em pt-BR e folha de estilo da GUI.

Direção visual: papel quadriculado de registrador (fundo verde-claro, grade
verde) com o traço do sinal em azul-tinta; o ajuste em carmim tracejado; cada
analito com uma cor Okabe-Ito. A moldura da janela é cinza neutro, para o
gráfico ser a única área com cor.
"""

import math
import os

CHECK_SVG = os.path.join(os.path.dirname(__file__), "check.svg").replace("\\", "/")

from PySide6.QtGui import QColor, QFont, QFontDatabase

PAPER = "#F3F6F2"
GRID_MINOR = "#DCE6DA"
GRID_MAJOR = "#BFD0BC"
ZERO = "#93A98F"
INK = "#1C2B4A"
FIT = "#C23B5A"
CHROME = "#E8EBEE"
PANEL = "#F7F8F9"
BORDER = "#C9CED4"
ROW_LINE = "#E1E5E9"
TEXT = "#1F2328"
MUTED = "#57606A"
NEUTRAL_PEAK = "#9AA3AD"
SELECTED_ROW = "#E6ECF5"
WARN = "#8A4B00"

GREEK = {"theta": "θ", "sigma": "σ", "tau": "τ", "mu": "μ", "t0": "t₀", "tR": "t_R"}


def ui_font(size=10):
    fams = set(QFontDatabase.families())
    fam = next((f for f in ("IBM Plex Sans", "Segoe UI", "Helvetica Neue", "Arial")
                if f in fams), None)
    f = QFont(fam) if fam else QFont()
    f.setPointSizeF(size)
    try:   # algarismos de mesma largura (Qt >= 6.7)
        f.setFeature(QFont.Tag("tnum"), 1)
    except (AttributeError, TypeError):
        pass
    return f


def alpha(hex_color, a):
    c = QColor(hex_color)
    c.setAlphaF(a)
    return c


# ---------------------------------------------------------------- números
def fmt(v, d):
    """Número com `d` casas, vírgula decimal e ponto de milhar."""
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "—"
    s = f"{v:,.{d}f}"
    s = s.replace(",", "\x00").replace(".", ",").replace("\x00", ".")
    if s.startswith("-") and set(s[1:]) <= set("0,."):
        s = s[1:]              # nada de "-0,000"
    return s


def num(v, digits=4):
    """Número curto, sem zeros à direita: 3 -> "3", 0.75 -> "0,75"."""
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "—"
    s = f"{v:.{digits}g}"
    if "e" in s:
        return s.replace(".", ",")
    return s.replace(".", ",")


def sig(v):
    """Casas decimais conforme a magnitude (≈4 algarismos significativos)."""
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "—"
    a = abs(v)
    return fmt(v, 1 if a >= 100 else 2 if a >= 10 else 3 if a >= 1 else 4 if a >= 0.1 else 5)


def pct(frac, d=1):
    """Fração como porcentagem com sinal: 0.074 -> "+7,4%"."""
    if frac is None or (isinstance(frac, float) and math.isnan(frac)):
        return "—"
    s = fmt(abs(frac) * 100, d)
    if set(s) <= set("0,."):
        return s + "%"
    return ("+" if frac > 0 else "−") + s + "%"


def r2(v):
    return fmt(v, 4)


STYLESHEET = f"""
QMainWindow, QWidget#root {{ background: {CHROME}; }}
QWidget {{ color: {TEXT}; }}
QLabel[muted="true"] {{ color: {MUTED}; }}
QLabel[role="h1"] {{ font-size: 15pt; font-weight: 600; color: {INK}; }}
QLabel[role="h2"] {{ font-size: 11pt; font-weight: 600; color: {TEXT}; }}
QLabel[role="h3"] {{ font-weight: 600; color: {TEXT}; }}
QLabel[role="warn"] {{ color: {WARN}; }}

QFrame[panel="true"] {{
    background: {PANEL}; border: 1px solid {BORDER}; border-radius: 8px;
}}
QFrame[panel="true"] QLabel {{ background: transparent; border: 0; }}

QPushButton {{
    background: #FFFFFF; border: 1px solid {BORDER}; border-radius: 6px;
    padding: 6px 12px; min-height: 22px;
}}
QPushButton:hover {{ background: #F0F3F6; }}
QPushButton:focus {{ border: 2px solid {INK}; }}
QPushButton:disabled {{ color: #9AA3AD; background: transparent; }}
QPushButton[primary="true"] {{
    background: {INK}; color: #FFFFFF; border: 1px solid {INK}; font-weight: 600;
}}
QPushButton[primary="true"]:hover {{ background: #2A3D63; }}
QPushButton[primary="true"]:disabled {{ background: #8B95A8; border-color: #8B95A8; }}

QFrame[segmented="true"] {{
    background: #E1E5E9; border-radius: 7px;
}}
QPushButton[seg="true"] {{
    background: transparent; border: 0; border-radius: 5px; padding: 5px 10px;
    color: #3D4650;
}}
QPushButton[seg="true"]:hover {{ background: #EEF1F4; }}
QPushButton[seg="true"]:checked {{
    background: #FFFFFF; color: {INK}; font-weight: 600; border: 1px solid {BORDER};
}}
QPushButton[seg="true"]:focus {{ border: 2px solid {INK}; }}

QPushButton[step="true"] {{
    background: transparent; border: 0; border-radius: 16px; padding: 6px 14px;
    color: {MUTED};
}}
QPushButton[step="true"]:checked {{
    background: #FFFFFF; color: {INK}; font-weight: 600; border: 1px solid {BORDER};
}}
QPushButton[step="true"]:disabled {{ color: #8C949C; }}

QDoubleSpinBox, QSpinBox {{
    background: #FFFFFF; border: 1px solid {BORDER}; border-radius: 5px;
    padding: 3px 6px; min-height: 22px;
}}
QDoubleSpinBox:focus, QSpinBox:focus {{ border: 2px solid {INK}; }}

QComboBox {{
    background: #FFFFFF; border: 1px solid {BORDER}; border-radius: 5px;
    padding: 3px 8px; min-height: 22px; color: {TEXT};
}}
QComboBox:focus {{ border: 2px solid {INK}; }}
QComboBox QAbstractItemView {{
    background: #FFFFFF; color: {TEXT}; border: 1px solid {BORDER};
    selection-background-color: {SELECTED_ROW}; selection-color: {TEXT};
}}
QTableWidget::indicator, QCheckBox::indicator {{
    width: 14px; height: 14px; border: 1px solid #8C949C; border-radius: 3px;
    background: #FFFFFF;
}}
QTableWidget::indicator:checked, QCheckBox::indicator:checked {{
    background: {INK}; border-color: {INK}; image: url({CHECK_SVG});
}}
QListWidget {{
    background: transparent; border: 0; outline: 0;
}}
QListWidget::item {{ border-radius: 6px; }}

QTableWidget {{
    background: transparent; border: 0; outline: 0;
    gridline-color: {ROW_LINE}; selection-background-color: {SELECTED_ROW};
    selection-color: {TEXT};
}}
QTableWidget::item {{ border-bottom: 1px solid {ROW_LINE}; padding: 2px 4px; }}
QHeaderView {{ background: {PANEL}; border: 0; }}
QHeaderView::section {{
    background: {PANEL}; border: 0; border-bottom: 1px solid {BORDER};
    color: {MUTED}; padding: 4px 4px; font-weight: 500;
}}
QScrollArea {{ background: transparent; border: 0; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #B5BCC4; border-radius: 3px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: #8C949C; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QToolTip {{ background: #FFFFFF; color: {TEXT}; border: 1px solid {BORDER}; }}
"""
