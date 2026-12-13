def style(dark):
    background, panel, text, border, accent = (
        ("#121417", "#1a1d23", "#edf0f7", "#353c4c", "#c5b4ff") if dark else
        ("#f5f4f9", "#ffffff", "#231d31", "#d9d2e7", "#5438a0")
    )
    return f"""
        QWidget {{ background: {background}; color: {text}; }}
        QLabel#brand {{ color: {accent}; font-size: 26px; font-weight: 700; }}
        QLabel#section {{ font-size: 19px; font-weight: 650; }}
        QTableWidget, QTreeWidget, QListWidget, QPlainTextEdit {{
            background: {panel}; border: 1px solid {border}; border-radius: 8px;
        }}
        QPushButton, QComboBox, QLineEdit, QSpinBox {{
            background: {panel}; border: 1px solid {border}; border-radius: 6px;
            padding: 5px 9px; min-height: 20px;
        }}
        QPushButton:hover, QLineEdit:focus {{ border-color: {accent}; }}
        QPushButton:disabled {{ color: #7d8490; }}
        QPushButton#primary {{ color: white; background: #6646da; border-color: #8469f2; }}
        QListWidget::item {{ padding: 9px; }}
        QListWidget::item:selected, QTableWidget::item:selected {{ background: #6646da; color: white; }}
        QHeaderView::section {{ background: {panel}; color: {text}; padding: 7px; border: 1px solid {border}; }}
    """
