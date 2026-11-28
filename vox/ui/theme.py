"""Colours, fonts and the app-wide stylesheet."""
from PySide6.QtGui import QColor, QFont, QPalette

ACCENT = "#7C5CFF"
ACCENT_HI = "#937BFF"
ACCENT_SOFT = "#2E2560"
REC = "#F0524D"
OK = "#2FBF71"
WARN = "#F5A524"
ERR = "#F0524D"

BG = "#141418"
SIDEBAR = "#101013"
SURFACE = "#1C1C22"
SURFACE2 = "#26262E"
HOVER = "#2F2F39"
BORDER = "#2C2C36"
TEXT = "#ECECF1"
MUTED = "#9494A6"
FAINT = "#5E5E6E"

FONT = "Segoe UI"


def qc(hex_, alpha=255):
    c = QColor(hex_)
    c.setAlpha(alpha)
    return c


def font(size=10, weight=400):
    f = QFont(FONT)
    f.setPointSizeF(size)
    f.setWeight(QFont.Weight(int(weight)))
    return f


QSS = f"""
* {{ outline: none; }}
QToolTip {{ background:{SURFACE2}; color:{TEXT}; border:1px solid {BORDER}; padding:5px 8px; border-radius:6px; }}
QDialog {{ background:{BG}; }}
QWidget#page, QStackedWidget, QScrollArea, QScrollArea > QWidget > QWidget {{ background:{BG}; }}
QLabel {{ background:transparent; color:{TEXT}; }}
QLabel[role="h1"] {{ font-size:16pt; font-weight:600; }}
QLabel[role="h2"] {{ font-size:10.5pt; font-weight:600; }}
QLabel[role="section"] {{ font-size:8.5pt; font-weight:600; color:{MUTED}; letter-spacing:1px; }}
QLabel[role="muted"] {{ color:{MUTED}; }}
QLabel[role="hint"] {{ color:{MUTED}; font-size:8.5pt; }}
QLabel[role="ok"] {{ color:{OK}; }}
QLabel[role="err"] {{ color:{ERR}; }}
QLabel a {{ color:{ACCENT_HI}; }}

QLineEdit, QPlainTextEdit, QTextEdit, QKeySequenceEdit QLineEdit {{
    background:{SURFACE}; color:{TEXT}; border:1px solid {BORDER}; border-radius:8px;
    padding:7px 10px; selection-background-color:{ACCENT}; }}
QKeySequenceEdit {{ background:transparent; border:none; }}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QKeySequenceEdit QLineEdit:focus {{ border:1px solid {ACCENT}; }}
QPlainTextEdit, QTextEdit {{ padding:8px 10px; }}

QPushButton {{ background:{SURFACE2}; color:{TEXT}; border:1px solid {BORDER}; border-radius:8px; padding:7px 15px; }}
QPushButton:hover {{ background:{HOVER}; }}
QPushButton:pressed {{ background:{SURFACE}; }}
QPushButton:disabled {{ color:{FAINT}; }}
QPushButton[kind="primary"] {{ background:{ACCENT}; border:1px solid {ACCENT}; color:white; font-weight:600; }}
QPushButton[kind="primary"]:hover {{ background:{ACCENT_HI}; border-color:{ACCENT_HI}; }}
QPushButton[kind="primary"]:disabled {{ background:{ACCENT_SOFT}; border-color:{ACCENT_SOFT}; color:{MUTED}; }}
QPushButton[kind="ghost"] {{ background:transparent; border:none; color:{MUTED}; padding:5px 8px; }}
QPushButton[kind="ghost"]:hover {{ color:{TEXT}; background:{SURFACE2}; }}
QPushButton[kind="danger"] {{ background:transparent; border:1px solid {BORDER}; color:{ERR}; }}
QPushButton[kind="danger"]:hover {{ background:#2a1a1d; }}
QPushButton[kind="chip"] {{ background:{SURFACE2}; border:1px solid {BORDER}; border-radius:13px; padding:4px 12px; font-size:9pt; color:{MUTED}; }}
QPushButton[kind="chip"]:hover {{ color:{TEXT}; background:{HOVER}; }}
QPushButton[kind="chip"]:checked {{ background:{ACCENT_SOFT}; border:1px solid {ACCENT}; color:white; }}
QPushButton[kind="seg"] {{ background:transparent; border:none; border-radius:6px; padding:6px 14px; color:{MUTED}; }}
QPushButton[kind="seg"]:hover {{ color:{TEXT}; }}
QPushButton[kind="seg"]:checked {{ background:{HOVER}; color:{TEXT}; font-weight:600; }}
QFrame#seg {{ background:{SURFACE}; border:1px solid {BORDER}; border-radius:9px; }}

QListWidget {{ background:{SURFACE}; border:1px solid {BORDER}; border-radius:10px; padding:4px; color:{TEXT}; }}
QListWidget::item {{ padding:8px 10px; border-radius:7px; }}
QListWidget::item:hover {{ background:{SURFACE2}; }}
QListWidget::item:selected {{ background:{HOVER}; color:{TEXT}; }}
QListWidget#nav {{ background:transparent; border:none; padding:0; }}
QListWidget#nav::item {{ padding:9px 12px; margin:1px 0; color:{MUTED}; border-radius:8px; }}
QListWidget#nav::item:hover {{ background:{SURFACE}; color:{TEXT}; }}
QListWidget#nav::item:selected {{ background:{SURFACE2}; color:{TEXT}; }}
QFrame#sidebar {{ background:{SIDEBAR}; border-right:1px solid {BORDER}; }}
QFrame#footer {{ background:{BG}; border-top:1px solid {BORDER}; }}
QFrame#card {{ background:{SURFACE}; border:1px solid {BORDER}; border-radius:14px; }}
QFrame#group {{ background:{SURFACE}; border:1px solid {BORDER}; border-radius:12px; }}
QFrame#divider {{ background:{BORDER}; max-height:1px; min-height:1px; border:none; }}

QScrollBar:vertical {{ background:transparent; width:10px; margin:2px; }}
QScrollBar::handle:vertical {{ background:#3A3A46; border-radius:3px; min-height:28px; }}
QScrollBar::handle:vertical:hover {{ background:#4A4A58; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height:0; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background:transparent; }}
QScrollBar:horizontal {{ height:0; }}

QMenu {{ background:{SURFACE}; border:1px solid {BORDER}; border-radius:10px; padding:5px; color:{TEXT}; }}
QMenu::item {{ padding:7px 30px 7px 28px; border-radius:6px; }}
QMenu::item:selected {{ background:{HOVER}; }}
QMenu::item:disabled {{ color:{FAINT}; }}
QMenu::separator {{ height:1px; background:{BORDER}; margin:5px 8px; }}
QMenu::indicator {{ width:14px; height:14px; left:8px; }}
QMenu::indicator:checked {{ image:none; background:{ACCENT}; border-radius:7px; border:3px solid {SURFACE}; }}
"""


def apply(app):
    app.setStyle("Fusion")
    pal = QPalette()
    for role, col in (
        (QPalette.Window, BG), (QPalette.WindowText, TEXT), (QPalette.Base, SURFACE),
        (QPalette.AlternateBase, SURFACE2), (QPalette.Text, TEXT), (QPalette.Button, SURFACE2),
        (QPalette.ButtonText, TEXT), (QPalette.Highlight, ACCENT), (QPalette.HighlightedText, "#FFFFFF"),
        (QPalette.ToolTipBase, SURFACE2), (QPalette.ToolTipText, TEXT), (QPalette.PlaceholderText, FAINT),
        (QPalette.Link, ACCENT_HI),
    ):
        pal.setColor(role, QColor(col))
    app.setPalette(pal)
    app.setFont(font(10))
    app.setStyleSheet(QSS)
