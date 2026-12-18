"""Share the worker's installed Noto faces with the native Qt process."""
from pathlib import Path
import shutil
import subprocess
from tempfile import NamedTemporaryFile

REQUIRED = {"Noto Sans", "Noto Sans Khmer", "Noto Sans Thai",
            "Noto Sans CJK SC", "Noto Sans CJK JP", "Noto Sans CJK KR"}


def main():
    folder = Path("/data/desktop-fonts")
    folder.mkdir(parents=True, exist_ok=True)
    rows = subprocess.check_output(["fc-list", "-f", "%{family[0]}\t%{file}\t%{style[0]}\n"], text=True)
    regular = set()
    files = set()
    for row in rows.splitlines():
        family, path, style = row.split("\t")
        if family.startswith("Noto ") and Path(path).name.startswith("Noto"):
            files.add(Path(path))
            if style == "Regular":
                regular.add(family)
    if REQUIRED - regular:
        raise SystemExit(f"Missing Docker fonts {sorted(REQUIRED - regular)}")
    for src in sorted(files):
        dest = folder / src.name
        if dest.exists() and dest.read_bytes() == src.read_bytes():
            continue
        with NamedTemporaryFile(dir=folder, delete=False) as tmp:
            with src.open("rb") as stream:
                shutil.copyfileobj(stream, tmp)
        Path(tmp.name).chmod(0o644)
        Path(tmp.name).replace(dest)
    print(f"Desktop fonts ready — {len(files)} files, {len(regular)} regular families", flush=True)


if __name__ == "__main__":
    main()
