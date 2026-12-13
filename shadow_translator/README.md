# Shadow Translator

Translate speech or SRT subtitles in a desktop queue for Windows and macOS. Choose a source and target language, run a single file or scan a folder, then review and export the original and translated text side by side. The language picker includes Chinese, English, Khmer, Thai, Vietnamese, Japanese, Korean, French, and Spanish.

## Installation

Use 64-bit Python 3.11 or 3.12. Install FFmpeg with `libass` and `libx264` support for video and voiceover exports. Subtitle-only jobs can read media through the bundled Python audio decoder without FFmpeg or FFprobe. Install **Noto Sans Khmer** or **Kantumruy Pro** from [Google Fonts](https://fonts.google.com/noto/specimen/Noto+Sans+Khmer) and choose the same family in the application. Verify the FFmpeg build lists the `subtitles` filter with `ffmpeg -hide_banner -filters`. For FFmpeg builds that cannot see your installed Khmer fonts, put the font files in a directory and set `SHADOW_TRANSLATOR_FONTS_DIR` to its absolute path.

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
2. Choose an output folder or let Shadow create `translated` under the input root. Mirroring preserves the relative folder hierarchy. Flat mode adds a stable suffix to nested inputs so files with the same name can coexist.
3. Choose **Source language**, **Target language**, and an export preset. Open **Advanced Options** for individual formats and the Chinese script setting. Auto-detect leaves the source language to the transcription or translation provider. **Settings & Subtitle Style** selects the model, translation provider, target-language narration voice, and subtitle styling. For Chinese input, the script selector can guide Google Translate.
4. Check the files to process and click **Start Translation**. The queue processes one file at a time and reuses the loaded Whisper model. Click **View** on a file for live progress and its own log. Use **Activity Log** for the shared log. Pause takes effect between processing operations, cues or ASR segments. Cancel stops FFmpeg promptly; a running inference step or provider call can delay cancellation until its next checkpoint.
5. After translation, choose **File Actions → Review Subtitles** to edit cue timing, source text, or translated text. **Save Edits** saves the review project. **Re-Render Video with Edited Subtitles** updates the selected exports without calling Whisper or a translator. Review projects are also saved before rendering so subtitle edits are available after a render error.

| Export | Applicable input | Example |
| --- | --- | --- |
| Source, translated, bilingual SRT | Video, audio, SRT | `clip.mp4.zh.srt`, `clip.mp4.km.srt`, `clip.mp4.zh-km.srt` |
| Burned-in subtitles | Video | `clip.mp4.hard-km.mp4` |
| Selectable subtitle track | Video | `clip.mp4.soft-km.mp4` |
| Synchronized voiceover | Video or audio | `clip.mp4.dubbed-km.mp4`, `lecture.wav.dubbed-km.m4a` |
| Editable subtitle project | Video, audio, SRT | `clip.mp4.zh-en.shadow.json` |

Exports use the selected language codes in their names. Saved review projects are separate for each language pair, with the original Chinese-to-Khmer project name retained for compatibility. The input extension is included to distinguish media and SRT files that share a stem. Hard subtitles use an ASS layout and libass shaping. Soft subtitles use the playback application's font rendering. Dubbing places translated narration at cue timestamps and ducks the original audio when narration is present.

## Choose a translation provider

| Provider | Configuration | Connectivity |
| --- | --- | --- |
| Google Translate (Free) | Default. Uses deep-translator with automatic Simplified/Traditional script detection or a manual override. | Requires internet and is subject to provider rate limits. No API key is required. |
| OpenAI-compatible | Use the provider base URL and model ID. Examples include `https://api.openai.com/v1` and `https://api.deepseek.com/v1`. Add a key in Settings or set `SHADOW_TRANSLATOR_API_KEY`. | Sends subtitle text to the configured endpoint. |
| Local Ollama | Choose OpenAI-Compatible LLM. Use `http://localhost:11434/v1` and the exact model name shown by `ollama list`. | Can run locally after downloading a model with suitable translation capability for the selected pair. |

Voiceover uses the online Microsoft Edge speech service. Available voices follow the selected target language. ASR runs locally after model download. Settings and window geometry are saved in `~/.shadow_translator/config.json`. API keys entered in Settings are kept in memory for the current session.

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

### Queue, output, and review shortcuts

- Drag supported files onto the window, or use **Add Files** and **Add Folder**. Search the queue by name or path, filter by status, and use **Select Listed** to check the visible rows. **Start Translation** queues checked, visible items.
- Set the destination and review the live **Output preview**. Choose **Subtitles Only**, **Subtitled Video**, or **Voiceover** as a starting point, then adjust the individual exports.
- Use **File Actions → Review Subtitles** to open the editor. Search source text, translated text, or timecodes and select a cue to preview its translation. Saving and re-exporting includes all cues, even while a search is active.
- **Activity Log** opens a separate live window. It retains messages when closed and offers **Follow latest** and **Copy Log**.

### Monitor and resume a translation

Click **View** on a file for elapsed time, live progress, and the Prepare, Transcribe, Translate, and Export steps. The moving activity bar means work is underway without a measurable total. Cue counts appear as translations arrive.

When the provider rate-limits a request, Shadow waits 10 seconds before the first retry and 30 seconds before the second. Shadow saves the transcription and completed cues during translation. Use **Retry Failed** to resume a saved job after the provider recovers or after switching providers in Settings. Changing the input file, language pair, model, or script selection starts a fresh checkpoint.

### Offline translation with NLLB

Install the optional dependencies in the same environment as Shadow Translator and cache the model once while connected:

```sh
python -m pip install "torch>=2.6" "transformers>=4.48,<5"
hf download facebook/nllb-200-distilled-600M config.json generation_config.json tokenizer.json tokenizer_config.json special_tokens_map.json sentencepiece.bpe.model model.safetensors
```

In Settings, choose **Offline NLLB (Local Model)**. In the workspace, select a source language explicitly. For Chinese, pick Simplified, Traditional, or automatic script selection. Translation runs on the CPU from the model cache and sends no subtitle text to a translation service. Voice dubbing still requires an online connection.

NLLB-200 Distilled 600M weights are distributed under CC BY-NC 4.0. Use this option for eligible noncommercial work and review important subtitles before publishing.
