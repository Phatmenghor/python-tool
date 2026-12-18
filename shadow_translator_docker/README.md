# Shadow Translator in Docker

Shadow Translator uses the native desktop window and runs media processing in Docker. Qwen through local Ollama handles translation. Chinese to Khmer is selected initially. The source can also be auto-detected, and the language selectors support English, Thai, Vietnamese, Japanese, Korean, French, Spanish, Chinese and Khmer. Google and paid cloud translation providers are absent.

## Portable Docker edition

For a new machine without Python or Qt, copy the sibling `Shadow-Translator-Portable` folder and use its launcher. It contains both the desktop and the worker. From this development directory, run `python3 scripts/package_portable.py` after changing the original source to refresh the portable copies. The release folder has its own Dockerfile, boot scripts, Compose file and integration check.

## One-click Mac startup

Double-click `Start-Shadow-Translator.command`. Docker Desktop opens automatically if needed. The Compose group `shadow_translator_docker` runs Ollama and starts temporary workers for setup and translation. Workers exit when their jobs finish. The launcher records its latest run in `data/startup.log`.

On startup the worker shares all installed Noto faces (including other scripts, symbols and math) through `data/desktop-fonts` and checks subtitle rendering across all nine languages. The desktop registers the fonts for this process only. Open **Settings & Subtitle Style** to choose a font. The matching Sans and Serif families appear first for the target language. Switching languages adapts the default Sans or Serif face while retaining custom selections. Additional scripts support mixed text and do not add translation languages. Use `./start.sh verify` after changing Docker dependencies to rebuild the images and run the full worker tests.

## Shell launcher

From the parent `tool-downlaod` directory on macOS, run:

```sh
./shadow_translator_docker/start.sh
./shadow_translator_docker/start.sh check
./shadow_translator_docker/start.sh verify
./shadow_translator_docker/start.sh status
./shadow_translator_docker/start.sh logs
./shadow_translator_docker/start.sh pull-model
./shadow_translator_docker/start.sh stop
```

Inside `shadow_translator_docker`, run `./start.sh` with the same commands. The default launcher checks the cached worker image or builds it on first use, starts Ollama, waits for a local Qwen model and opens the existing **PySide6 desktop application**. The native window uses your local Python/PySide6 environment. Whisper, Qwen and the FFmpeg/Khmer-font rendering stack run in Docker. Select inputs and output folders in the desktop window as before. Docker desktop mode exports one burned-in MP4 per video, or one translated SRT for audio and subtitle inputs. Enable **Translated voiceover** to replace the original audio with translated speech in that same MP4. By default Edge speech is tried first. Khmer can fall back to the cached MMS model. Set `SHADOW_OFFLINE_KHMER_TTS=only` to skip Edge for Khmer. The offline model uses one voice. The original soundtrack (music, ambience, effects) is kept and automatically ducked under the translated voice; set `SHADOW_DUCK_ORIGINAL=0` to replace it instead. Each cue's voice is matched to the original speaker by pitch (male, female or child voice; disable with `SHADOW_MATCH_VOICES=0`). Clips are loudness-leveled and faded, may use the silent gap after a cue instead of being rushed, and when dubbing, translation prompts carry a per-cue speaking-time budget so the spoken line fits naturally. **Preview MP4** opens the saved export in the desktop player.

From the parent directory, `./start.sh translator` also opens the desktop app with Docker processing. Set `SHADOW_START_TIMEOUT` to change the default 30-minute startup readiness timeout. On Windows, use Git Bash with the desktop virtual environment. 

## Desktop setup

Install Docker Desktop and use the existing native Shadow Translator environment with Python and PySide6. On Windows, Docker Desktop needs Linux containers and the WSL 2 backend. The first Ollama model download and first Whisper transcription need internet and can use several gigabytes of storage. Later jobs can use cached models offline.

| Storage | Purpose |
| --- | --- |
| Input and output folders selected in the desktop window | Native files, rendered media, subtitles, and checkpoints. Inputs are mounted read-only for processing. |
| `./data` | Persistent Whisper and Hugging Face cache. |
| `ollama_data` | Docker volume for Qwen models. Normal shutdown retains it. |

## Windows or Linux NVIDIA GPU

On Windows, update WSL and use an NVIDIA driver with Docker Desktop GPU support. On Linux, configure the NVIDIA Container Toolkit for Docker. Run:

```sh
./start.sh start --gpu
docker compose -f docker-compose.yml -f docker-compose.gpu.yml exec ollama ollama ps
```

The override passes GPU devices to **Ollama**. Whisper and FFmpeg run on the CPU. The base Compose setup runs Ollama on the CPU on macOS.

## Install or update Qwen

Copy `.env.example` to `.env` if you want to change defaults. Set `OLLAMA_MODEL` to the exact local model tag to pull on startup, or set it to an empty value to skip the initial pull. To add or refresh a model without rebuilding:

```sh
docker compose exec ollama ollama pull qwen3:8b
docker compose exec ollama ollama list
```

The model field is editable. Leave it blank for **Auto (best installed)**. Shadow reads `/api/tags`, ranks installed Qwen families in the order Qwen4, Qwen3.8, Qwen3, Qwen2.5, and prefers the largest parameter count within a family, using the model metadata when the tag omits the size. If no local Qwen model is installed, the app waits for one. A **Retry with current settings** action is available if you initially selected a model that was unavailable. All Ollama requests use `think: false`, and the app strips residual thinking blocks from subtitle output.

### Optional Apple Metal development

Install and run native Ollama on the Mac if you want to use Apple Metal. Pull your model into the host Ollama instance and run it with cloud features disabled (`OLLAMA_NO_CLOUD=1`). Configure Ollama's listen address and your firewall so Docker Desktop can reach it on port 11434, while keeping the service private. Set these values in `.env`:

```dotenv
OLLAMA_BASE_URL=http://host.docker.internal:11434
OLLAMA_MODEL=
```

Then run `./start.sh`. Translation uses the host model inventory. The only accepted endpoint hosts are the Compose Ollama service, Docker Desktop's host alias and loopback.

## Translate, review and recover

- Use **Single file** for one item, or **Folder** for the root input folder (`.`) or a relative subfolder. Select **Include subfolders** to scan recursively.
- Choose SRT exports and, for video, hard or soft subtitles. The image includes FFmpeg/FFprobe, libass, libx264 and the Noto Khmer font. Use a player with a Khmer-capable font for soft subtitles.
- Open **View** for per-file status, progress and live logs. The queue processes one file at a time. Pause and Cancel are cooperative. An ongoing inference call can take until its response or timeout to stop. An ongoing FFmpeg render can finish its current step before pausing.
- Use **Retry with current settings** to change Qwen models, source language or script after failure. You can also submit the same input again with different settings. With the same source file and Whisper model, a saved auto-detected transcript is reusable for an explicit source such as Chinese. Script changes reuse the transcript and invalidate translation progress. Changing the actual input or Whisper model requires new ASR.
- Use **Edit subtitles** to adjust cue timing in milliseconds or edit either language. **Save edits and re-render** reuses the existing subtitle project without calling Whisper or Ollama. Keep important captions under review. Suspicious repetition and excessive Chinese-to-Khmer length ratios are flagged by cue number in the per-file log.
- After a container restart, interrupted jobs are marked failed and can be retried. Job history, checkpoints and exports persist across container recreation as long as their host folders remain.

## Verification commands

Run the offline tests from this directory with Python 3.12+ and pytest available, or run them in the app image with the test directory mounted. In the container command, `--workdir /opt/shadow` gives pytest the standalone app modules.

```sh
python -m pytest -v
docker compose run --rm --no-deps --workdir /opt/shadow -v "${PWD}/tests:/opt/shadow/tests:ro" app sh -c "python -m pip install pytest && python -m pytest -v"
docker compose config --quiet
docker compose -f docker-compose.yml -f docker-compose.gpu.yml config --quiet
docker compose run --rm --no-deps app sh -c 'ffmpeg -filters | grep subtitles && ffmpeg -encoders | grep libx264 && ffprobe -version && fc-list | grep -i khmer'
```

To update the Khmer text for several videos, check them in the desktop queue and click **Retranslate Selected**. Shadow reuses compatible transcripts or an existing review project when available, then generates fresh translations. **Export MP4** uses the text already saved in the review.
