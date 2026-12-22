"""Visual theme: Persian font loading, RTL direction and dark/gold stylesheet."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QFontDatabase

FONT_DIR = Path(__file__).resolve().parents[1] / "resources" / "fonts"

GOLD = "#e3b341"
GOLD_SOFT = "#f0c35a"
BG = "#0f1216"
PANEL = "#151a21"
BORDER = "#232a34"
TEXT = "#e8ecf1"
MUTED = "#8b97a8"
GREEN = "#4fd168"
RED = "#ff6b6b"
AMBER = "#e3b341"
BLUE = "#5aa9e6"

STYLESHEET = """
QMainWindow, QDialog { background-color: #0f1216; }
QWidget { color: #e8ecf1; font-size: 13px; }
QLabel { background: transparent; }
QLabel#AppTitle { font-size: 24px; font-weight: 800; color: #e3b341; }
QLabel#AppSubtitle { color: #8b97a8; font-size: 12px; }
QLabel#Muted { color: #8b97a8; font-size: 11px; }
QLabel#SectionTitle { font-size: 14px; font-weight: 700; color: #cfd6e0; }
QLabel#MarketBadge { padding: 6px 14px; border-radius: 13px; font-weight: 700; background-color: #1b222c;
    color: #cfd6e0; border: 1px solid #2a313c; }
QLabel#BigValue { font-size: 19px; font-weight: 800; color: #e8ecf1; }
QLabel#MetricValue { font-size: 15px; font-weight: 700; color: #e8ecf1; }
QLabel#MetricTitle { font-size: 11px; color: #8b97a8; }
QLabel#SignalBuy { background-color: #12301c; color: #4fd168; border-radius: 12px; padding: 10px 22px;
    font-size: 22px; font-weight: 800; border: 1px solid #1f5c32; }
QLabel#SignalSell { background-color: #3a1519; color: #ff6b6b; border-radius: 12px; padding: 10px 22px;
    font-size: 22px; font-weight: 800; border: 1px solid #6b2630; }
QLabel#SignalHold { background-color: #2c2718; color: #e3b341; border-radius: 12px; padding: 10px 22px;
    font-size: 22px; font-weight: 800; border: 1px solid #5a4a22; }
QFrame#Card { background-color: #151a21; border: 1px solid #232a34; border-radius: 10px; }
QFrame#SignalPanel { background-color: #141920; border: 1px solid #2a3340; border-radius: 12px; }
QTabWidget::pane { border: 1px solid #232a34; border-radius: 10px; top: -1px; background-color: #12161c; }
QTabBar::tab { background: transparent; color: #8b97a8; padding: 10px 24px; font-weight: 700;
    border-bottom: 2px solid transparent; font-size: 13px; }
QTabBar::tab:selected { color: #e3b341; border-bottom: 2px solid #e3b341; }
QTabBar::tab:hover { color: #e8ecf1; }
QTableWidget { background-color: #12161c; alternate-background-color: #151a21; gridline-color: #1d242e;
    border: 1px solid #232a34; border-radius: 8px; selection-background-color: #243041; selection-color: #ffffff; }
QTableWidget::item { padding: 5px 4px; }
QHeaderView::section { background-color: #171d26; color: #9aa6b8; border: none;
    border-bottom: 1px solid #232a34; padding: 8px 6px; font-weight: 700; }
QTableCornerButton::section { background-color: #171d26; border: none; }
QPushButton { background-color: #1d2530; color: #e8ecf1; border: 1px solid #2d3745; border-radius: 8px;
    padding: 8px 16px; font-weight: 700; }
QPushButton:hover { background-color: #263140; border-color: #3d4a5c; }
QPushButton:pressed { background-color: #18202a; }
QPushButton:disabled { color: #5d6877; background-color: #161b22; border-color: #1d242e; }
QPushButton#PrimaryButton { background-color: #e3b341; color: #17130a; border: 1px solid #e3b341; }
QPushButton#PrimaryButton:hover { background-color: #f0c35a; }
QPushButton#PrimaryButton:disabled { background-color: #5a4a22; color: #9c9070; border-color: #5a4a22; }
QListWidget { background-color: #12161c; border: 1px solid #232a34; border-radius: 8px; padding: 2px; }
QTextBrowser { background-color: #12161c; border: 1px solid #232a34; border-radius: 8px; padding: 4px; color: #cfd6e0; }
QTableWidget { font-size: 12px; }
QListWidget::item { padding: 7px 6px; border-bottom: 1px solid #1b222b; }
QListWidget::item:last { border-bottom: none; }
QComboBox, QSpinBox, QDoubleSpinBox { background-color: #12161c; border: 1px solid #2d3745; border-radius: 7px;
    padding: 6px 8px; color: #e8ecf1; min-height: 20px; }
QComboBox::drop-down { border: none; width: 24px; }
QComboBox QAbstractItemView { background-color: #171d26; color: #e8ecf1; selection-background-color: #243041;
    border: 1px solid #2d3745; }
QCheckBox { color: #cfd6e0; spacing: 8px; }
QCheckBox::indicator { width: 15px; height: 15px; border: 1px solid #3d4a5c; border-radius: 4px; background-color: #12161c; }
QCheckBox::indicator:checked { background-color: #e3b341; border-color: #e3b341; }
QScrollArea { border: none; background: transparent; }
QSplitter::handle { background-color: #1b222b; }
QStatusBar { color: #8b97a8; background-color: #0d1014; }
QGroupBox { border: 1px solid #232a34; border-radius: 10px; margin-top: 22px; padding: 16px 10px 10px 10px;
    font-weight: 700; color: #e3b341; background-color: #151a21; }
QGroupBox::title { subcontrol-origin: margin; subcontrol-position: top right; right: 14px; padding: 0 6px; }
QToolTip { background-color: #1d2530; color: #e8ecf1; border: 1px solid #2d3745; padding: 4px 6px; }
"""


def load_fonts() -> str:
    """Register bundled Vazirmatn fonts and return the family name."""
    family = "Vazirmatn"
    for name in ("Vazirmatn-Regular.ttf", "Vazirmatn-Medium.ttf", "Vazirmatn-Bold.ttf"):
        path = FONT_DIR / name
        if not path.exists():
            continue
        font_id = QFontDatabase.addApplicationFont(str(path))
        if font_id >= 0:
            families = QFontDatabase.applicationFontFamilies(font_id)
            if families:
                family = families[0]
    return family


def apply_theme(app) -> str:
    """Apply RTL layout, Persian font and stylesheet to the QApplication."""
    family = load_fonts()
    app.setLayoutDirection(Qt.RightToLeft)
    font = QFont(family, 10)
    app.setFont(font)
    app.setStyleSheet(STYLESHEET)
    return family
