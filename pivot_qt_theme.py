"""Southpaw visual tokens for the optional Qt prototype."""
from pathlib import Path

from PySide6.QtGui import QColor, QFont, QFontDatabase, QPalette

BG = "#151822"
PANEL = "#202432"
EDGE = "#393E51"
TEXT = "#F5F3FF"
MUTED = "#B7B9CB"
ACCENT = "#7146BD"
FOCUS = "#C5B6FF"

SHEET = """
QWidget { color: #F5F3FF; }
QMainWindow, QDialog, QWidget#workspace { background: #151822; }
QFrame[panel="true"], QListWidget, QTreeWidget, QPlainTextEdit, QLineEdit { background: #202432; border: 1px solid #393E51; border-radius: 6px; }
QLineEdit { padding: 4px 6px; }
QHeaderView::section { background: #202432; border: 0; border-bottom: 1px solid #393E51; padding: 3px 5px; }
QLabel[role="heading"] { font-size: 16px; font-weight: 650; }
QLabel[role="title"] { font-size: 21px; font-weight: 700; }
QLabel[role="muted"] { color: #B7B9CB; }
QLabel[state="warning"] { color: #FFD29B; }
QLabel[state="success"] { color: #8ED4B4; }
QLabel[state="error"] { color: #FFB1B9; }
QPushButton, QToolButton, QSpinBox, QComboBox {
    background: #202432; border: 1px solid #50566E; border-radius: 5px; padding: 5px 8px;
}
QSpinBox { padding-right: 18px; }
QSpinBox::up-button, QSpinBox::down-button { width: 16px; }
QPushButton:hover, QToolButton:hover { background: #2B3040; }
QPushButton:disabled, QToolButton:disabled { color: #9296AC; background: #1B1E2B; border-color: #393E51; }
QPushButton[role="primary"]:enabled { background: #7146BD; border-color: #9F87E4; font-weight: 600; }
QPushButton[role="primary"]:enabled:hover { background: #7B50C9; }
QPushButton:checked { background: #302743; border-color: #9F87E4; }
QPushButton:focus, QToolButton:focus, QSpinBox:focus, QComboBox:focus, QListWidget:focus, QTreeWidget:focus, QLineEdit:focus {
    border: 1px solid #C5B6FF;
}
QListWidget::item { min-height: 27px; padding: 4px 5px; }
QListWidget::item:selected { color: #F5F3FF; background: #302743; }
QListWidget::item:hover:!selected { background: #2B3040; }
QScrollArea { background: transparent; border: 0; }
QSplitter::handle { background: #151822; }
QToolTip { color: #F5F3FF; background: #202432; border: 1px solid #50566E; }
"""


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
             "#50566E": "#8B94AA", "#F5F3FF": "#202435", "#B7B9CB": "#515B72",
             "#C5B6FF": "#6C43BB", "#302743": "#EDE4FF", "#2B3040": "#E7EBF5",
             "#1B1E2B": "#E6E8EF", "#9296AC": "#606A7F", "#8ED4B4": "#235E4B",
             "#FFD29B": "#78440B", "#FFB1B9": "#9B2535"}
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
    asset = Path(__file__).parent / "assets/fonts/PretendardVariable.ttf"
    font_id = QFontDatabase.addApplicationFont(str(asset)) if asset.is_file() else -1
    bundled = QFontDatabase.applicationFontFamilies(font_id) if font_id >= 0 else []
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
    app.setStyleSheet(sheet)
