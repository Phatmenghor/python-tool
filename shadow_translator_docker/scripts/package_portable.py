"""Refresh the standalone source distribution without copying machine data."""
from pathlib import Path
from shutil import copyfile

worker = Path(__file__).resolve().parents[1]
desktop = worker.parent / "shadow_translator"
bundle = worker.parent / "Shadow-Translator-Portable"


def refresh():
    files = [(worker, Path("requirements.txt")), (desktop, Path("main.py"))]
    for root in [worker, desktop]:
        files.extend((root, path.relative_to(root)) for path in (root / "app").rglob("*.py"))
    files.extend((worker, Path("scripts") / name) for name in
                 ("cache_khmer_tts.py", "desktop_fonts.py", "verify_subtitle_render.py", "pull-model.sh"))
    for root, rel in files:
        target = bundle / ("ui" if root == desktop else "worker") / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        copyfile(root / rel, target)


if __name__ == "__main__":
    refresh()
