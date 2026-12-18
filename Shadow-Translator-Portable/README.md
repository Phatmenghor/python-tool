# Shadow Translator Portable

Copy **this entire folder** to an Intel/AMD 64-bit or ARM64 computer. Keep the hidden files. Install and start Docker Desktop with Linux containers, or Docker Engine with the Compose v2 plugin on Linux. A local browser displays the PySide6 desktop. You do not need host Python, Qt, Ollama, FFmpeg, a VNC client or additional system fonts.

## Start

| Computer | Action |
| --- | --- |
| Mac | Double-click `Start.command` or run `sh start.sh` |
| Windows | Double-click `Start.cmd` |
| Linux | Run `sh start.sh` from this directory |

Use the launcher for first setup. Allow time, disk space and internet for the image, Qwen3 8B, and Khmer voice weights. Whisper downloads the selected model on first transcription. Docker stores model caches and settings in named volumes on that computer. The folder alone is not an offline installer. Rerun the launcher to reconnect. The Mac launcher records build output in `startup.log`.

## Translate

1. Place media or subtitles in `input` on the host.
2. In the local desktop choose **Add Files** or **Add Folder** under `/desktop/input`. The input mount is read-only.
3. Select the languages, choose **Settings & Subtitle Style** for fonts, and click **Start Translation**.
4. Find translated videos, subtitles, review files and the job log in `output`. Play the MP4 on the host for sound. The remote desktop transmits the display without audio.

Local Qwen handles translation. Optional voiceover may send translated text to the online speech service. To force offline Khmer speech, change `SHADOW_OFFLINE_KHMER_TTS` to `"only"` in `compose.yaml` and relaunch. The offline voice is Khmer only.

## Stop or troubleshoot

Close the desktop app when work finishes. Closing just the browser tab leaves work running. In this folder run `docker compose down` to stop both containers while keeping the model volumes. Check progress with `docker compose ps -a` and `docker compose logs --tail=60 translator`. Do not use `down -v` if you want to keep models. Docker needs access to the project folder and port 6080 on 127.0.0.1.

The launcher opens a private loopback URL with a temporary desktop password. Keep that link private. Do not publish the port to a network. On a shared computer, stop the stack after use. Only share a clean folder with empty input and output directories and no startup log.

The container includes Noto core, extended, UI, CJK and Khmer OS fonts. Fonts provide coverage for mixed text. Translation supports the nine languages in the app. Check rare glyphs and translation accuracy before publishing.
