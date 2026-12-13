"""Instance management through LDPlayer's local console on Windows."""
import csv
import os
from pathlib import Path
import shutil
import sys

from .android import command


class LDPlayer:
    def __init__(self, executable):
        self.executable = executable

    @classmethod
    def discover(cls):
        if sys.platform != "win32":
            return cls(None)
        roots = []
        if configured := os.environ.get("LDPLAYER_HOME"):
            roots.append(Path(configured))
        for parent in (Path(os.environ.get("SystemDrive", "C:") + "\\"), Path("C:/Program Files"),
                       Path("C:/Program Files (x86)")):
            roots.extend(parent / "LDPlayer" / version for version in ("LDPlayer9", "LDPlayer4"))
        for filename in ("ldconsole.exe", "dnconsole.exe"):
            if executable := shutil.which(filename):
                return cls(executable)
            for root in roots:
                if (executable := root / filename).is_file():
                    return cls(str(executable))
        return cls(None)

    def instances(self):
        rows = csv.reader(command(self.executable, "list2").splitlines())
        return [(int(row[0]), row[1], row[4] == "1") for row in rows if len(row) >= 5 and row[0].isdecimal()]

    def control(self, action, index):
        if action not in {"launch", "quit", "reboot"} or not any(row[0] == index for row in self.instances()):
            raise ValueError("Select a valid LDPlayer instance")
        return command(self.executable, action, "--index", str(index))
