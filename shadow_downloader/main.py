"""Start the Shadow desktop application."""
import logging
import sys

from PySide6.QtWidgets import QApplication, QMessageBox

from app.main_window import MainWindow


def report_exception(kind, error, trace):
    logging.critical("Unhandled Shadow error", exc_info=(kind, error, trace))
    QApplication.beep()
    QMessageBox.critical(None, "Shadow error", str(error))


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("Shadow")
    sys.excepthook = report_exception
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
