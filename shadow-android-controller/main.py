"""Desktop application entry point."""
import argparse
from pathlib import Path
import sys

from PySide6.QtCore import QStandardPaths, QTimer
from PySide6.QtWidgets import QApplication

from app.desktop import Window


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", type=Path)
    parser.add_argument("--smoke", action="store_true", help="Open and close the application")
    options = parser.parse_args()
    app = QApplication([sys.argv[0]])
    app.setApplicationName("Shadow Android Controller")
    app.setOrganizationName("Shadow")
    root = options.data_dir or Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation))
    root = root.expanduser().resolve()
    for folder in ("screenshots", "recordings"):
        (root / folder).mkdir(parents=True, exist_ok=True)
    window = Window(root)
    window.show()
    if options.smoke:
        QTimer.singleShot(1000, window.close)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
