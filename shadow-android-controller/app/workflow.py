"""Bounded UI tests for a developer-selected application on an authorized device."""
import re
import time
from xml.etree import ElementTree

ACTIONS = {"tap", "text", "launch", "screenshot", "verify", "wait", "swipe", "key"}
KEYS = {"KEYCODE_BACK", "KEYCODE_ENTER", "KEYCODE_DEL", "KEYCODE_TAB"}


def validate(steps):
    if not isinstance(steps, list) or not 1 <= len(steps) <= 100:
        raise ValueError("Provide 1 to 100 steps")
    for number, step in enumerate(steps, 1):
        if not isinstance(step, dict) or not isinstance(step.get("action"), str) or step["action"] not in ACTIONS:
            raise ValueError(f"Unknown action at step {number}")
        action, value = step["action"], step.get("value")
        valid = {
            "tap": lambda: coordinates(value, 2),
            "swipe": lambda: coordinates(value, 4),
            "text": lambda: isinstance(value, str) and 0 < len(value) <= 500 and value.isascii() and value.isprintable(),
            "verify": lambda: isinstance(value, str) and 0 < len(value) <= 500,
            "wait": lambda: type(value) in (float, int) and 0 <= value <= 15,
            "key": lambda: isinstance(value, str) and value in KEYS,
            "launch": lambda: value is None,
            "screenshot": lambda: value is None,
        }[action]()
        if not valid:
            raise ValueError(f"Invalid value at step {number} ({action})")
    return steps


def coordinates(value, count):
    return isinstance(value, list) and len(value) == count and all(type(i) is int and 0 <= i <= 10000 for i in value)


def run(android, serial, package, steps, cancel, screenshot):
    validate(steps)
    if not re.fullmatch(r"[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)+", package):
        raise ValueError("Select a valid test package")
    deadline = time.monotonic() + 300
    for number, step in enumerate(steps, 1):
        if cancel.is_set():
            return f"Cancelled before step {number}"
        if time.monotonic() > deadline:
            raise TimeoutError("Workflow exceeded its time limit")
        action, value = step["action"], step.get("value")
        if action == "launch":
            android.package_action(serial, package, "launch")
        elif action == "wait":
            if cancel.wait(value):
                return f"Cancelled at step {number}"
        else:
            root = ElementTree.fromstring(android.hierarchy(serial))
            owned = [node for node in root.iter("node") if node.get("package") == package]
            windows = root.findall("node")
            if not owned or not windows or any(node.get("package") != package for node in windows):
                raise RuntimeError(f"Step {number} requires the selected test app in the foreground")
            if action in {"tap", "swipe"}:
                regions = [tuple(map(int, re.findall(r"-?\d+", node.get("bounds", "")))) for node in windows]
                points = list(zip(value[::2], value[1::2]))
                if not any(len(region) == 4 and all(region[0] <= x < region[2] and region[1] <= y < region[3]
                                                   for x, y in points) for region in regions):
                    raise RuntimeError(f"Step {number} would leave the selected test app's window")
                android.shell(serial, "input", action, *value)
            elif action == "text":
                android.shell(serial, "input", "text", value.replace(" ", "%s"))
            elif action == "key":
                android.shell(serial, "input", "keyevent", value)
            elif action == "verify":
                if not any(value in node.get("text", "") for node in owned):
                    raise RuntimeError(f"Text verification failed at step {number}")
            elif action == "screenshot":
                screenshot()
    return f"Completed {len(steps)} steps"
