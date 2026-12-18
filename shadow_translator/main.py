"""Start Shadow Translator."""
import logging
import sys

from PySide6.QtWidgets import QApplication, QMessageBox

from app.docker_worker import DOCKER_PROJECT
from app.fonts import register_fonts
from app.main_window import MainWindow


def report_exception(kind, error, trace):
    logging.critical("Unhandled Shadow Translator error", exc_info=(kind, error, trace))
    QMessageBox.critical(None, "Shadow Translator error", str(error))


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("Shadow Translator")
    sys.excepthook = report_exception
    register_fonts(DOCKER_PROJECT)
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
