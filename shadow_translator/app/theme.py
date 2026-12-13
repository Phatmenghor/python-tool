from PySide6.QtWidgets import QLabel, QPushButton

QSS = """
QWidget {
    background: #121417; color: #eef1f6; font-size: 13px;
    font-family: "Inter", "Segoe UI", "SF Pro Display", "Noto Sans Khmer", "Kantumruy Pro", sans-serif;
}
QLabel { background: transparent; }
QLabel#brand { color: #ddd3ff; font-size: 28px; font-weight: 730; }
QLabel#muted { color: #aeb9cb; }
QGroupBox, QTableWidget, QPlainTextEdit, QFrame#card {
    background: #1a1d23; border: 1px solid #2a2f3a; border-radius: 8px;
}
QGroupBox { margin-top: 10px; padding-top: 8px; font-weight: 650; }
QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; }
QPushButton, QToolButton, QLineEdit, QComboBox, QSpinBox {
    background: #222733; border: 1px solid #373e50; border-radius: 6px; padding: 5px 8px; min-height: 20px;
}
QPushButton:hover, QToolButton:hover, QLineEdit:focus { border-color: #a58bff; }
QPushButton:disabled, QToolButton:disabled { color: #737e90; }
QPushButton#primary { background: #6947d6; border-color: #a18afa; font-weight: 650; }
QPushButton#primary:disabled { background: #343049; border-color: #443a65; }
QTabWidget::pane { border-top: 1px solid #303648; }
QTabBar::tab { background: #1a1d23; color: #b4bfd0; padding: 8px 13px; margin-right: 3px; }
QTabBar::tab:selected { color: #efe7ff; border-bottom: 2px solid #a78bfa; }
QTableWidget { alternate-background-color: #20252e; selection-background-color: #403361; }
QHeaderView::section { background: #262c38; border: 0; padding: 6px; color: #d2d9e7; }
QProgressBar { border: 0; background: #2a2f3a; border-radius: 6px; text-align: center; min-height: 18px; }
QProgressBar::chunk { background: #246a80; border-radius: 6px; }
QToolTip { background: #252a37; color: #ffffff; border: 1px solid #4e586e; }
"""

STAGE_COLORS = {"Completed": "#8ce6b4", "Failed": "#ff9ead", "Cancelled": "#aab6c9",
                "Queued": "#d1baff", "Transcribing ZH": "#94dced", "Translating → KM": "#b6a5ff",
                "Rendering Video": "#94dced", "Synthesizing Khmer Voice": "#94dced"}


def button(title, run, primary=False):
    widget = QPushButton(title)
    widget.clicked.connect(lambda: run())
    if primary:
        widget.setObjectName("primary")
    return widget


def muted(text=""):
    widget = QLabel(text)
    widget.setObjectName("muted")
    return widget
