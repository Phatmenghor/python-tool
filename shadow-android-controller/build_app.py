"""Build a host-native desktop distribution."""
from pathlib import Path
import subprocess
import sys


def main():
    if sys.platform not in {"darwin", "win32"}:
        raise SystemExit("Build on macOS or Windows for the corresponding native distribution")
    root = Path(__file__).resolve().parent
    command = [
        sys.executable, "-m", "PyInstaller", "--windowed", "--onedir", "--noconfirm",
        "--name", "Shadow Android Controller", "--distpath", str(root / "dist"),
        "--workpath", str(root / "build"), "--specpath", str(root / "build"),
    ]
    if sys.platform == "darwin":
        command.extend(("--osx-bundle-identifier", "com.shadow.androidcontroller"))
    subprocess.run([*command, str(root / "main.py")], cwd=root, check=True)


if __name__ == "__main__":
    main()
