"""Discovery and argument-safe Android SDK operations."""
from dataclasses import dataclass
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
from uuid import uuid4


@dataclass(frozen=True)
class Device:
    serial: str
    status: str
    model: str

    @property
    def provider(self):
        if self.serial.startswith("emulator-"):
            return "Android emulator"
        return "Wireless ADB" if ":" in self.serial or self.serial.endswith("._adb-tls-connect._tcp") else "ADB"


@dataclass(frozen=True)
class SDK:
    adb: str | None
    emulator: str | None
    avdmanager: str | None

    @classmethod
    def discover(cls):
        suffix = ".exe" if os.name == "nt" else ""
        roots = [Path(value).expanduser() for key in ("ANDROID_HOME", "ANDROID_SDK_ROOT")
                 if (value := os.environ.get(key))]
        roots.extend((Path.home() / "Library/Android/sdk", Path.home() / "Android/Sdk",
                      Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Android/Sdk"))

        def locate(tool, paths):
            return next((str(path) for path in paths if path.is_file()), shutil.which(tool))

        manager = "avdmanager.bat" if os.name == "nt" else "avdmanager"
        return cls(
            locate("adb", (root / "platform-tools" / ("adb" + suffix) for root in roots)),
            locate("emulator", (root / "emulator" / ("emulator" + suffix) for root in roots)),
            locate(manager, (directory / "bin" / manager for root in roots
                             for directory in sorted((root / "cmdline-tools").glob("*"),
                                                     key=lambda path: path.name != "latest"))),
        )


def command(executable, *args, timeout=15, binary=False, input_data=None):
    if not executable:
        raise RuntimeError("Required Android SDK executable was not found")
    stdin = {'stdin': subprocess.DEVNULL} if input_data is None else {'input': input_data}
    result = subprocess.run([executable, *args], capture_output=True, timeout=timeout, **stdin)
    if result.returncode:
        raise RuntimeError((result.stderr or result.stdout).decode(errors="replace").strip()
                           or f"Command exited with status {result.returncode}")
    return result.stdout if binary else result.stdout.decode(errors="replace").strip()


def parse_devices(output):
    devices = []
    for line in output.splitlines():
        fields = line.split()
        if len(fields) < 2 or fields[0] == "List" or not re.fullmatch(r"[A-Za-z0-9_.:%\[\]-]+", fields[0]):
            continue
        status = "no permissions" if fields[1:3] == ["no", "permissions"] else fields[1]
        model = next((part[6:].replace("_", " ") for part in fields[2:] if part.startswith("model:")), "")
        devices.append(Device(fields[0], status, model))
    return devices


def shared_path(path):
    if (not path.startswith("/sdcard/") and path != "/sdcard") or any(
        part in (".", "..") for part in path.split("/")
    ) or any(ord(character) < 32 for character in path):
        raise ValueError("Choose a path under /sdcard without relative segments")
    return path


class Android:
    def __init__(self, sdk):
        self.sdk = sdk

    def devices(self):
        return parse_devices(command(self.sdk.adb, "devices", "-l"))

    def adb(self, serial, *args, **kwargs):
        if not re.fullmatch(r"[A-Za-z0-9_.:%\[\]-]+", serial):
            raise ValueError("Invalid device serial")
        return command(self.sdk.adb, "-s", serial, *args, **kwargs)

    def shell(self, serial, *args, **kwargs):
        return self.adb(serial, "shell", shlex.join(map(str, args)), **kwargs)

    def avds(self):
        if not self.sdk.emulator:
            return []
        return command(self.sdk.emulator, "-list-avds").splitlines()

    def start(self, name, cold=False):
        if name not in self.avds():
            raise ValueError("Select an installed virtual device")
        args = [self.sdk.emulator, "-avd", name]
        if cold:
            args.append("-no-snapshot-load")
        subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=os.name != "nt")

    def system_images(self):
        if not self.sdk.emulator:
            return []
        images = Path(self.sdk.emulator).resolve().parent.parent / "system-images"
        return sorted(";".join(path.parent.relative_to(images.parent).parts)
                      for path in images.glob("*/*/*/system.img"))

    def create_avd(self, name, image):
        if os.name == "nt":
            raise RuntimeError("Create Android Studio virtual devices from Device Manager on Windows")
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", name) or not name[0].isalnum():
            raise ValueError("Use a name that starts with a letter or digit")
        if image not in self.system_images():
            raise ValueError("Select an installed system image")
        if name in self.avds():
            raise ValueError("A virtual device with this name already exists")
        return command(self.sdk.avdmanager, "create", "avd", "-n", name, "-k", image,
                       timeout=60, input_data=b"no\n")

    def delete_avd(self, name):
        if os.name == "nt":
            raise RuntimeError("Delete Android Studio virtual devices from Device Manager on Windows")
        if name not in self.avds():
            raise ValueError("Select an installed virtual device")
        for device in self.devices():
            if device.serial.startswith("emulator-"):
                running = self.adb(device.serial, "emu", "avd", "name").splitlines()
                if name in running:
                    raise RuntimeError("Stop the virtual device before deleting it")
        return command(self.sdk.avdmanager, "delete", "avd", "-n", name, timeout=60)

    def info(self, serial):
        return {
            "Android": self.shell(serial, "getprop", "ro.build.version.release"),
            "Model": self.shell(serial, "getprop", "ro.product.model"),
            "Boot completed": self.shell(serial, "getprop", "sys.boot_completed") == "1",
            "Display": self.shell(serial, "wm", "size"),
            "Battery": self.shell(serial, "dumpsys", "battery"),
            "Storage": self.shell(serial, "df", "-h", "/data"),
            "Memory": self.shell(serial, "head", "-n", "3", "/proc/meminfo"),
        }

    def frame(self, serial):
        return self.adb(serial, "exec-out", "screencap", "-p", timeout=5, binary=True)

    def hierarchy(self, serial):
        remote = f"/data/local/tmp/shadow-window-{uuid4().hex}.xml"
        try:
            self.shell(serial, "uiautomator", "dump", remote)
            return self.shell(serial, "cat", remote)
        finally:
            try:
                self.shell(serial, "rm", "-f", remote, timeout=3)
            except (OSError, RuntimeError, subprocess.TimeoutExpired):
                pass

    def packages(self, serial, system=False):
        output = self.shell(serial, "pm", "list", "packages", "-s" if system else "-3")
        return sorted(line.removeprefix("package:") for line in output.splitlines() if line.startswith("package:"))

    def package_action(self, serial, package, action):
        if not re.fullmatch(r"[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)+", package):
            raise ValueError("Select a valid application package")
        operations = {
            "launch": ("monkey", "-p", package, "-c", "android.intent.category.LAUNCHER", "1"),
            "stop": ("am", "force-stop", package),
            "inspect": ("dumpsys", "package", package),
            "clear": ("pm", "clear", package),
            "uninstall": ("pm", "uninstall", package),
        }
        result = self.shell(serial, *operations[action], timeout=60)
        if "Failure [" in result or result == "Failed" or "No activities found" in result:
            raise RuntimeError(result)
        return result

    def wireless(self, action, address, code=None):
        if not re.fullmatch(r"(?:[A-Za-z0-9.-]+|\[[0-9A-Fa-f:]+\]):[0-9]{1,5}", address):
            raise ValueError("Enter a wireless debugging address with its port")
        if not 1 <= int(address.rsplit(":", 1)[1]) <= 65535:
            raise ValueError("Invalid port")
        if action == "pair" and not re.fullmatch(r"\d{6}", code or ""):
            raise ValueError("Enter the six-digit Android pairing code")
        args = (action, address, code) if action == "pair" else (action, address)
        try:
            result = command(self.sdk.adb, *args)
        except (RuntimeError, subprocess.TimeoutExpired):
            raise RuntimeError("Wireless ADB command failed. Check the address and Android debugging settings.") from None
        if action == "pair" and not result.startswith("Successfully paired"):
            raise RuntimeError("Pairing failed. Refresh the pairing code on the device.")
        if action == "connect" and not result.startswith(("connected to", "already connected")):
            raise RuntimeError("Connection failed. Check the device's wireless debugging address.")
        return result
