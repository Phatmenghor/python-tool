# Shadow Android Controller

Python and PySide6 desktop controller for ADB-authorized devices. Includes Android Studio AVD management, live screen polling and input, package management, a UI hierarchy inspector, bounded app-testing workflows, shared storage transfers, screenshots, recordings and local SQLite history.

## Run from source

Use Python 3.10 or later. Install Android SDK Platform-Tools through Android Studio. For emulator management also install Android Emulator and Android SDK Command-line Tools. For a physical device, enable USB debugging and approve the workstation on the device. For wireless debugging, pair using the pairing address and code, then connect using the separate debugging address shown by Android.

On macOS, run `./start.sh` from this folder. The launcher sets up the Python environment on first run. To set it up manually:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python main.py
```

Windows PowerShell:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

SDK discovery checks `ANDROID_HOME`, `ANDROID_SDK_ROOT`, standard installation directories and PATH. The Settings page displays discovered paths. LDPlayer console controls appear on Windows when `ldconsole.exe` or `dnconsole.exe` is discovered. Put the console on PATH or set `LDPLAYER_HOME` to its installation directory before opening the controller. Select live Android sessions separately in the authorized ADB device picker. Use Android Studio Device Manager for AVD creation and deletion on Windows.

The live viewer polls PNG frames and scales pointers to the original screen resolution. Click to tap, hold to long-press, or drag to swipe. Screen recording uses Android's screenrecord utility with a 120-second limit. Recordings and screenshots can be opened with the host's default media viewer. Device information, UI hierarchies and screen images can contain private data. Exports and captures are initiated locally.

## Automation

Select an ADB session, enter the package you own or have authorization to test, and enter a JSON array of steps. Supported actions are `launch`, `tap`, `swipe`, `text`, `wait`, `key`, `verify`, and `screenshot`. Input actions require the selected test app on the screen. The text action accepts printable ASCII. Timeouts and a 100-step limit bound execution. Cancel from Automation or Task Manager.

```json
[
  {"action": "launch"},
  {"action": "wait", "value": 2},
  {"action": "verify", "value": "Welcome"},
  {"action": "screenshot"}
]
```

Use an authorized local test app for registration or login. Third-party registration, identity verification and CAPTCHA interactions are manual.

## Tests and native build

Install pytest, pytest-qt and PyInstaller into the same virtual environment used to run the controller.

```bash
python -m pip install pytest pytest-qt pyinstaller
python -m pytest -q
python main.py --smoke
python build_app.py
```

Run the build on each target platform. PyInstaller writes the macOS application bundle or Windows executable distribution under `dist`. Keep the Windows application directory together when copying it. Android SDK tools remain separately installed.

Run ADB integration tests from a terminal with permission to start ADB. Start a dedicated Android Studio emulator, wait until Android is fully booted, and set `SHADOW_TEST_SERIAL` to its serial from `adb devices -l`.

```bash
SHADOW_TEST_SERIAL=emulator-5554 python -m pytest -q tests/test_device_integration.py
```

The app stores preferences, history and captures under the platform's local application data directory. A separate directory can be selected with `--data-dir`. Activity records include operation names and status, with bounded history. Full host metrics require psutil.
