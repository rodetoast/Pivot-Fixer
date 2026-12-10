"""Southpaw visual tokens for the optional Qt prototype."""
from functools import lru_cache
from pathlib import Path

from PySide6.QtGui import QColor, QFont, QFontDatabase, QPalette

BG = "#151822"
PANEL = "#202432"
EDGE = "#393E51"
TEXT = "#F5F3FF"
MUTED = "#B7B9CB"
LIGHT_MUTED = "#515B72"
ACCENT = "#7146BD"
FOCUS = "#C5B6FF"
ICONS = Path(__file__).parent / "assets/qt"

SHEET = """
QWidget { color: #F5F3FF; }
QMainWindow, QDialog, QWidget#workspace { background: #151822; }
QFrame[panel="true"], QListWidget, QTreeWidget, QPlainTextEdit { background: #202432; border: 1px solid #393E51; border-radius: 6px; }
QFrame[panel="true"] QListWidget, QFrame[panel="true"] QTreeWidget { border: 0; border-radius: 0; }
QWidget[compactInspector="true"] QFrame[panel="true"] { border: 0; }
QLabel[role="section"] { color: #B7B9CB; font-weight: 650; border-bottom: 1px solid #393E51; padding: 5px 0; }
QLabel[role="optionSection"] { font-weight: 650; border-top: 1px solid #393E51; padding: 5px 0; }
QLabel[role="coordinate"] { color: #7CBCE8; }
QHeaderView::section { background: #202432; border: 0; border-bottom: 1px solid #393E51; padding: 3px 5px; }
QLabel[role="heading"] { font-size: 16px; font-weight: 650; }
QLabel[role="title"] { font-size: 21px; font-weight: 700; }
QLabel[role="muted"] { color: #B7B9CB; }
QLabel[state="warning"] { color: #FFD29B; }
QLabel[state="success"] { color: #8ED4B4; }
QLabel[state="error"] { color: #FFB1B9; }
QPushButton, QToolButton, QSpinBox, QComboBox, QLineEdit {
    background: #202432; border: 1px solid #50566E; border-radius: 6px; padding: 0 8px; min-height: 30px;
}
QToolButton { min-width: 30px; padding: 0; }
QSpinBox, QComboBox { padding-right: 4px; }
QSpinBox QLineEdit { border: 0; padding: 0; min-height: 0; background: transparent; }
QComboBox::drop-down, QSpinBox::up-button, QSpinBox::down-button {
    subcontrol-origin: padding; width: 23px; border: 0; border-left: 1px solid #393E51;
    background: transparent;
}
QComboBox::drop-down { subcontrol-position: center right; }
QSpinBox::up-button { subcontrol-position: top right; border-top-right-radius: 5px; }
QSpinBox::down-button { subcontrol-position: bottom right; border-bottom-right-radius: 5px; }
QComboBox::down-arrow, QSpinBox::down-arrow { image: url("@icons@/down.svg"); width: 13px; height: 13px; }
QSpinBox::up-arrow { image: url("@icons@/up.svg"); width: 13px; height: 13px; }
QComboBox::drop-down:hover, QSpinBox::up-button:hover, QSpinBox::down-button:hover { background: #2B3040; }
QComboBox QAbstractItemView { background: #202432; border: 1px solid #50566E;
    selection-background-color: #302743; selection-color: #F5F3FF; outline: 0; }
QComboBox QAbstractItemView::item { min-height: 27px; padding: 3px 6px; }
QCheckBox { spacing: 6px; border: 1px solid transparent; padding: 2px; }
QCheckBox:focus { border-color: #C5B6FF; border-radius: 4px; }
QCheckBox:disabled { color: #9296AC; }
QCheckBox::indicator, QAbstractItemView::indicator {
    width: 14px; height: 14px; border: 1px solid #9296AC; border-radius: 3px; background: #151822;
}
QCheckBox::indicator:hover, QAbstractItemView::indicator:hover { border-color: #C5B6FF; }
QCheckBox::indicator:checked, QAbstractItemView::indicator:checked {
    image: url("@icons@/check.svg"); background: #7146BD; border-color: #9F87E4;
}
QCheckBox::indicator:disabled, QAbstractItemView::indicator:disabled {
    background: #1B1E2B; border-color: #545A74;
}
QPushButton:hover, QToolButton:hover { background: #2B3040; }
QPushButton:disabled, QToolButton:disabled, QComboBox:disabled, QSpinBox:disabled, QLineEdit:disabled { color: #9296AC; background: #1B1E2B; border-color: #393E51; }
QPushButton[role="danger"]:enabled { color: #FFB1B9; border-color: #FFB1B9; }
QPushButton[role="primary"]:enabled { color: #FFFFFF; background: #7146BD; border-color: #9F87E4; font-weight: 600; }
QPushButton[role="primary"]:enabled:hover { background: #7B50C9; }
QPushButton:checked { background: #302743; border-color: #9F87E4; }
QPushButton:focus, QToolButton:focus, QSpinBox:focus, QComboBox:focus, QListWidget:focus, QTreeWidget:focus, QLineEdit:focus {
    border: 1px solid #C5B6FF;
}
QListWidget::item { min-height: 27px; padding: 4px 5px; }
QListWidget::item:selected { color: #F5F3FF; background: #302743; }
QListWidget::item:hover:!selected { background: #2B3040; }
QTreeWidget::item { padding: 3px 1px; }
QTreeWidget::item:selected { background: #302743; color: #F5F3FF; }
QScrollArea { background: transparent; border: 0; }
QWidget[formPage="true"] { background: #202432; }
QScrollBar:vertical, QScrollBar:horizontal { background: #1B1E2B; border: 0; margin: 0; }
QScrollBar:vertical { width: 9px; }
QScrollBar:horizontal { height: 9px; }
QScrollBar::handle { background: #545A74; border-radius: 4px; }
QScrollBar::handle:vertical { min-height: 26px; }
QScrollBar::handle:horizontal { min-width: 26px; }
QScrollBar::handle:hover { background: #9296AC; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; width: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: none; }
QSplitter::handle { background: #151822; }
QSplitter::handle:hover { background: #50566E; }
QDialog { background: #151822; }
QTabWidget::pane { border: 1px solid #393E51; border-radius: 6px; top: -1px; }
QTabBar::tab { background: #202432; color: #B7B9CB; border: 1px solid #393E51;
    margin-right: 4px; padding: 7px 11px; border-top-left-radius: 5px; border-top-right-radius: 5px; }
QTabBar::tab:selected { background: #302743; color: #F5F3FF; border-color: #9F87E4; }
QProgressBar { border: 0; border-radius: 2px; background: #393E51; }
QProgressBar::chunk { border-radius: 2px; background: #9F87E4; }
QToolTip { color: #F5F3FF; background: #202432; border: 1px solid #50566E; }
"""


@lru_cache(maxsize=1)
def bundled_font():
    asset = Path(__file__).parent / "assets/fonts/PretendardVariable.ttf"
    font_id = QFontDatabase.addApplicationFont(str(asset)) if asset.is_file() else -1
    return QFontDatabase.applicationFontFamilies(font_id) if font_id >= 0 else []


def apply_theme(app, *, dark=True):
    app.setStyle("Fusion")
    palette = QPalette()
    for role, value in {
        QPalette.ColorRole.Window: BG, QPalette.ColorRole.Base: PANEL,
        QPalette.ColorRole.AlternateBase: BG, QPalette.ColorRole.Button: PANEL,
        QPalette.ColorRole.WindowText: TEXT, QPalette.ColorRole.Text: TEXT,
        QPalette.ColorRole.ButtonText: TEXT, QPalette.ColorRole.Highlight: "#302743",
        QPalette.ColorRole.HighlightedText: TEXT,
    }.items():
        palette.setColor(role, QColor(value))
    light = {"#151822": "#F4F5FA", "#202432": "#FFFFFF", "#393E51": "#CBD0DC",
             "#50566E": "#8B94AA", "#F5F3FF": "#202435", MUTED: LIGHT_MUTED,
             "#C5B6FF": "#6C43BB", "#302743": "#EDE4FF", "#2B3040": "#E7EBF5",
             "#1B1E2B": "#E6E8EF", "#9296AC": "#606A7F", "#8ED4B4": "#235E4B",
             "#FFD29B": "#78440B", "#FFB1B9": "#9B2535", "#7CBCE8": "#245A85"}
    if not dark:
        for role, value in {
            QPalette.ColorRole.Window: BG, QPalette.ColorRole.Base: PANEL,
            QPalette.ColorRole.AlternateBase: BG, QPalette.ColorRole.Button: PANEL,
            QPalette.ColorRole.WindowText: TEXT, QPalette.ColorRole.Text: TEXT,
            QPalette.ColorRole.ButtonText: TEXT, QPalette.ColorRole.Highlight: "#302743",
            QPalette.ColorRole.HighlightedText: TEXT,
        }.items():
            palette.setColor(role, QColor(light[value]))
    app.setPalette(palette)
    bundled = bundled_font()
    available = set(QFontDatabase.families())
    family = next((name for name in (*bundled, "Pretendard Variable", "Segoe UI Variable",
                                     "Malgun Gothic", "Segoe UI") if name in available), None)
    font = QFont(family) if family else app.font()
    font.setPixelSize(13)
    app.setFont(font)
    sheet = SHEET
    if not dark:
        for before, after in light.items():
            sheet = sheet.replace(before, after)
    app.setStyleSheet(sheet.replace("@icons@", ICONS.as_posix()))
