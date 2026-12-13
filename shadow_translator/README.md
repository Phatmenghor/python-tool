# Shadow Translator

Translate spoken Chinese or Chinese SRT subtitles into Khmer in a desktop queue for Windows and macOS. Run a single file or recursively scan a folder. Review the original Chinese and Khmer side by side, edit text and timing, and render again from the saved subtitle project.

## Installation

Use 64-bit Python 3.11 or 3.12. Install FFmpeg and FFprobe with `libass` and `libx264` support. Install **Noto Sans Khmer** or **Kantumruy Pro** from [Google Fonts](https://fonts.google.com/noto/specimen/Noto+Sans+Khmer) and choose the same family in the application. Verify the FFmpeg build lists the `subtitles` filter with `ffmpeg -hide_banner -filters`. For FFmpeg builds that cannot see your installed Khmer fonts, put the font files in a directory and set `SHADOW_TRANSLATOR_FONTS_DIR` to its absolute path.

### macOS

With Homebrew installed:

```bash
brew install python@3.12 ffmpeg
cd shadow_translator
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python main.py
```

Install fonts with Font Book. On Apple Silicon, the standard faster-whisper backend runs natively on the ARM CPU with INT8. Whisper uses CUDA on supported NVIDIA systems and falls back to CPU when CUDA fails. Follow [faster-whisper's CUDA prerequisites](https://github.com/SYSTRAN/faster-whisper#gpu) if setting up a Windows GPU. The first ASR run downloads the chosen model unless it is already cached.

### Windows

Install [Python 3.11 or 3.12](https://www.python.org/downloads/windows/) and an [FFmpeg build](https://ffmpeg.org/download.html#build-windows) with `libass` and `libx264`. Add the folder containing both `ffmpeg.exe` and `ffprobe.exe` to your user PATH and open a new PowerShell window. Install a Khmer font from its downloaded font file.

```powershell
cd shadow_translator
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

For either OS, confirm the binaries are visible with `ffmpeg -version` and `ffprobe -version`.

## Translate a file or folder

1. Choose **Single File** or **Full Folder / Batch** and pick the input. Set **Include Subfolders** before picking a folder to control its scan. **Add Files** also accepts multiple files. Supported inputs are MP4, MKV, MOV, AVI, WebM, MP3, WAV, M4A, and SRT. SRT can use UTF-8 or BOM-marked UTF-16.
2. Choose an output folder or let Shadow create `translated_khmer` under the input root. Mirroring preserves the relative folder hierarchy. Flat mode adds a stable suffix to nested inputs so files with the same name can coexist.
3. Choose the Chinese script variant and requested exports. **Settings & Subtitle Style** selects the model, translation provider, Khmer narration voice, color, font, outline, shadow, and margin. The preview scales the style for the desktop panel. Whisper locks the spoken language to Chinese. The script selector controls how the Google translator interprets subtitle text.
4. Check the files to process and click **Start Translation**. The queue processes one file at a time and reuses the loaded Whisper model. Use **Activity Log** for diagnostics. Pause takes effect between processing operations, cues or ASR segments. Cancel stops FFmpeg promptly; a running inference step or provider call can delay cancellation until its next checkpoint.
5. After translation, click **Review** to edit cue timing, Chinese, or Khmer. **Save Edits** saves the review project. **Re-Render Video with Edited Subtitles** updates the selected exports without calling Whisper or a translator. Review projects are also saved before rendering so subtitle edits are available after a render error.

| Export | Applicable input | Example |
| --- | --- | --- |
| Chinese, Khmer, bilingual SRT | Video, audio, SRT | `clip.mp4.zh.srt`, `clip.mp4.km.srt`, `clip.mp4.zh-km.srt` |
| Hard Khmer subtitles | Video | `clip.mp4.hard-km.mp4` |
| Soft Khmer track | Video | `clip.mp4.soft-km.mp4` |
| Synchronized voiceover | Video or audio | `clip.mp4.dubbed-km.mp4`, `lecture.wav.dubbed-km.m4a` |
| Editable subtitle project | Video, audio, SRT | `clip.mp4.shadow.json` |

The input extension is included to distinguish media and SRT files that share a stem. Hard subtitles use an ASS layout and libass shaping. Soft subtitles use the playback application's font rendering. Dubbing places Khmer audio at cue timestamps and ducks the original audio when narration is present.

## Choose a translation provider

| Provider | Configuration | Connectivity |
| --- | --- | --- |
| Google Translate (Free) | Default. Uses deep-translator with automatic Simplified/Traditional script detection or a manual override. | Requires internet and is subject to provider rate limits. No API key is required. |
| OpenAI-compatible | Use the provider base URL and model ID. Examples include `https://api.openai.com/v1` and `https://api.deepseek.com/v1`. Add a key in Settings or set `SHADOW_TRANSLATOR_API_KEY`. | Sends subtitle text to the configured endpoint. |
| Local Ollama | Choose OpenAI-Compatible LLM. Use `http://localhost:11434/v1` and the exact model name shown by `ollama list`. | Can run locally after downloading a model with suitable Khmer translation capability. |

Khmer voiceover uses the online Microsoft Edge speech service. Choose Sreymom or Piseth. ASR runs locally after model download. Settings and window geometry are saved in `~/.shadow_translator/config.json`. API keys entered in Settings are kept in memory for the current session.

## Run the offline suite

macOS, with the virtual environment activated:

```bash
QT_QPA_PLATFORM=offscreen pytest -v
```

Windows PowerShell:

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\python.exe -m pytest -v
```

Tests cover folder scanning and mapping, text and timing round-trips, provider retries, FFmpeg command generation, mocked transcription and voiceover, and Qt queue and editor interactions. They require no model download, live translation service, or FFmpeg executable.
