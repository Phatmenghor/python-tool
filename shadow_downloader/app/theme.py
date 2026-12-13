from PySide6.QtWidgets import QProgressBar

DARK_THEME = """
QWidget { background: #121417; color: #edf0f7; font-size: 13px; }
QLabel { background: transparent; }
QLabel#brand { font-size: 28px; font-weight: 750; color: #c5b4ff; }
QLabel#profileTitle { font-size: 20px; font-weight: 650; color: #d9caff; }
QLabel#muted { color: #aab4c6; }
QLabel#selectionCount { color: #d9caff; background: #262039; border: 1px solid #41345d;
    border-radius: 6px; padding: 5px 8px; }
QPushButton#selection { background: #29233b; border-color: #51436d; color: #e9deff; }
QPushButton#selection:hover, QPushButton#selection:focus { border-color: #b29aff; background: #393052; }
QPushButton#selection:disabled { background: #20242d; border-color: #353c4c; color: #8d96a8; }
QFrame#card, QTableWidget, QPlainTextEdit, QTextEdit { background: #1a1d23; border: 1px solid #2a2f3a; border-radius: 8px; }
QPushButton, QToolButton, QComboBox, QLineEdit, QDateEdit, QSpinBox {
    background: #20242d; border: 1px solid #353c4c; border-radius: 6px; padding: 5px 8px; min-height: 20px;
}
QPushButton:hover, QToolButton:hover, QComboBox:hover { border-color: #a68aff; }
QComboBox { combobox-popup: 0; padding-right: 22px; }
QComboBox::drop-down { width: 22px; border-left: 1px solid #353c4c; }
QComboBox QAbstractItemView { background: #20242d; color: #edf0f7; border: 1px solid #62548e;
    selection-background-color: #514078; selection-color: #ffffff; outline: 0; padding: 4px; }
QComboBox QAbstractItemView::item { padding: 6px 10px; min-height: 21px; }
QComboBox QAbstractItemView::item:hover { background: #3a3152; }
QComboBox QAbstractItemView::item:disabled { color: #8d96a8; }
QPushButton:disabled { color: #717989; }
QPushButton#primary { background: #6646da; border-color: #8469f2; font-weight: 650; }
QPushButton#primary:hover { background: #7456e9; }
QLineEdit:focus, QDateEdit:focus, QComboBox:focus, QComboBox:on { border-color: #9e83ff; }
QTabWidget::pane { border-top: 1px solid #34394a; }
QTabBar::tab { background: #1a1d23; color: #aab4c6; padding: 8px 13px; margin-right: 3px; }
QTabBar::tab:selected { color: #ece6ff; border-bottom: 2px solid #a68aff; }
QTableWidget { alternate-background-color: #20242b; selection-background-color: #403366; gridline-color: #2a2f3a; }
QHeaderView::section { background: #222632; color: #c7d2e5; border: 0; padding: 6px; }
QProgressBar { background: #2a2f3a; border: 0; border-radius: 5px; text-align: center; min-height: 17px; }
QProgressBar::chunk { background: #216c81; border-radius: 5px; }
QToolTip { background: #272c38; color: #ffffff; border: 1px solid #555f75; }
"""

STATUS_COLORS = {
    "Ready": "#b3bfd3", "Queued": "#c4acff", "Downloading": "#7eddf1",
    "Merging": "#d0baff", "Completed": "#87e3af", "Skipped (Exists)": "#c5d48d",
    "Failed": "#ff9fa9", "Cancelled": "#c0c5d1",
}


def progress_bar(value=0):
    bar = QProgressBar()
    bar.setRange(0, 100)
    bar.setValue(value)
    return bar
