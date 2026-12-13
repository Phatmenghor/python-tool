"""Chinese transcription, Khmer speech synthesis, and FFmpeg rendering."""
from array import array
import asyncio
from dataclasses import dataclass
import json
import math
from pathlib import Path, PureWindowsPath
import os
import platform
from queue import Empty, SimpleQueue
import shutil
import subprocess
from tempfile import TemporaryDirectory
from threading import Condition, Thread
import time
import wave

from .config import VIDEO
from .srt_utils import Cue, ass_text, load_project, project_path, read_srt, save_project, write_srt
from .translator_engine import create_translator, process_flags

SAMPLE_RATE = 24_000
EVEN_FRAME = "pad=ceil(iw/2)*2:ceil(ih/2)*2"


class Cancelled(Exception):
    """The operator cancelled the current job."""


class Control:
    def __init__(self):
        self.condition = Condition()
        self.paused = False
        self.cancelled = False

    def pause(self, state):
        with self.condition:
            self.paused = state
            self.condition.notify_all()

    def cancel(self):
        with self.condition:
            self.cancelled = True
            self.condition.notify_all()

    def check_cancel(self):
        with self.condition:
            if self.cancelled:
                raise Cancelled()

    def checkpoint(self):
        with self.condition:
            self.condition.wait_for(lambda: not self.paused or self.cancelled)
            self.check_cancel()


@dataclass(frozen=True)
class MediaInfo:
    duration: float
    has_video: bool
    has_audio: bool


@dataclass(frozen=True)
class Result:
    files: tuple
    review: Path


def extract_audio_command(source, target):
    return ["-i", str(source), "-map", "0:a:0", "-vn", "-ac", "1", "-ar", "16000",
            "-c:a", "pcm_s16le", str(target)]


def filter_escape(path):
    # FFmpeg interprets option values first, then the enclosing filter graph.
    def escape(text, special):
        return "".join("\\" + char if char in special else char for char in text)

    value = str(path)
    if PureWindowsPath(value).drive:
        value = PureWindowsPath(value).as_posix()
    option = escape(value, "\\': \t")
    return escape(option, "\\'[],; \t")


def hard_sub_command(source, subtitles, target, fonts_dir=None):
    expression = f"subtitles=filename={filter_escape(subtitles)}"
    if fonts_dir:
        expression += f":fontsdir={filter_escape(fonts_dir)}"
    return ["-i", str(source), "-map", "0:V:0", "-map", "0:a:0?", "-vf", f"{expression},{EVEN_FRAME}",
            "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(target)]


def soft_sub_command(source, subtitles, target):
    return ["-i", str(source), "-i", str(subtitles), "-map", "0:V:0", "-map", "0:a:0?", "-map", "1:s:0", "-vf", EVEN_FRAME,
            "-c:v", "libx264", "-crf", "19", "-pix_fmt", "yuv420p", "-c:a", "aac",
            "-c:s", "mov_text", "-metadata:s:s:0", "language=khm",
            "-metadata:s:s:0", "title=Khmer", "-movflags", "+faststart", str(target)]


def dub_command(source, narration, target, info):
    args = ["-i", str(source), "-i", str(narration)]
    if info.has_audio:
        graph = ("[0:a:0]aresample=48000,volume=0.38[background];"
                 "[1:a:0]aresample=48000,aformat=channel_layouts=mono,asplit=2[key][speech];"
                 "[background][key]sidechaincompress=threshold=0.025:ratio=8:attack=20:release=300[ducked];"
                 "[ducked][speech]amix=inputs=2:duration=longest:normalize=0,alimiter=limit=0.95:latency=1[mix]")
        args += ["-filter_complex", graph, "-map", "[mix]"]
    else:
        args += ["-map", "1:a:0"]
    if info.has_video:
        args += ["-map", "0:V:0", "-vf", EVEN_FRAME, "-c:v", "libx264", "-crf", "19", "-pix_fmt", "yuv420p"]
    return args + ["-c:a", "aac", "-b:a", "192k", "-t", f"{info.duration:.3f}", "-movflags", "+faststart", str(target)]


def atempo_filter(factor):
    parts = []
    while factor > 2:
        parts.append("atempo=2")
        factor /= 2
    parts.append(f"atempo={factor:.6f}")
    return ",".join(parts)


class FFmpeg:
    def __init__(self, control, log):
        self.ffmpeg = shutil.which("ffmpeg")
        self.ffprobe = shutil.which("ffprobe")
        self.control, self.log = control, log

    def probe(self, source):
        if not self.ffprobe:
            raise RuntimeError("FFprobe is missing. Install FFmpeg and add its binaries to PATH.")
        self.control.checkpoint()
        result = subprocess.run(
            [self.ffprobe, "-v", "error", "-show_entries",
             "format=duration:stream=codec_type,duration:stream_disposition=attached_pic",
             "-of", "json", str(source)], capture_output=True, encoding="utf-8", errors="replace",
            creationflags=process_flags(), timeout=30, check=False,
        )
        self.control.checkpoint()
        if result.returncode:
            raise RuntimeError(f"FFprobe could not read the input: {result.stderr.strip()}")
        data = json.loads(result.stdout)
        streams = data.get("streams", [])
        values = [data.get("format", {}).get("duration"), *(stream.get("duration") for stream in streams)]
        durations = [float(value) for value in values if value not in (None, "", "N/A")]
        durations = [value for value in durations if math.isfinite(value) and value > 0]
        video = any(s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic") for s in streams)
        return MediaInfo(max(durations, default=0), video, any(s.get("codec_type") == "audio" for s in streams))

    def run(self, arguments, *, cwd=None, duration=0, on_progress=lambda _ratio: None):
        if not self.ffmpeg:
            raise RuntimeError("FFmpeg is missing. Install a build that includes libass.")
        self.control.checkpoint()
        command = [self.ffmpeg, "-hide_banner", "-nostdin", "-y", "-loglevel", "info",
                   "-nostats", "-progress", "pipe:1", *arguments]
        messages = SimpleQueue()
        with subprocess.Popen(command, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True, encoding="utf-8", errors="replace", creationflags=process_flags()) as process:
            def read_lines():
                try:
                    for line in process.stdout:
                        messages.put(line.rstrip())
                finally:
                    messages.put(None)

            reader = Thread(target=read_lines, daemon=True)
            reader.start()
            recent = []
            last_line = time.monotonic()
            try:
                while True:
                    self.control.check_cancel()
                    try:
                        line = messages.get(timeout=0.2)
                    except Empty:
                        if time.monotonic() - last_line > 180:
                            raise RuntimeError("FFmpeg stopped reporting progress for three minutes.")
                        continue
                    last_line = time.monotonic()
                    if line is None:
                        break
                    key, sep, value = line.partition("=")
                    if sep and key == "out_time_us" and duration and value.lstrip("-").isdigit():
                        on_progress(max(0, min(1, int(value) / (duration * 1_000_000))))
                    elif not (sep and key.replace("_", "").replace("0", "").isalnum() and " " not in key):
                        if line:
                            recent = (recent + [line])[-12:]
                            self.log(line)
                if process.wait(timeout=10) != 0:
                    raise RuntimeError("FFmpeg failed. " + " ".join(recent[-4:]))
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
                reader.join(timeout=2)
        self.control.checkpoint()


class Whisper:
    def __init__(self):
        self.model = None
        self.key = None

    def transcribe(self, path, model_name, duration, control, update, log):
        from faster_whisper import WhisperModel
        import ctranslate2

        try:
            cuda = ctranslate2.get_cuda_device_count() > 0
        except (RuntimeError, OSError):
            cuda = False
        devices = [("cuda", "float16"), ("cpu", "int8")] if cuda else [("cpu", "int8")]
        for device, compute in devices:
            control.checkpoint()
            try:
                key = (model_name, device)
                if self.key != key:
                    self.model = None
                    self.key = None
                    apple = platform.system() == "Darwin" and platform.machine() == "arm64"
                    backend = "Apple Silicon CPU" if apple and device == "cpu" else device.upper()
                    log(f"Loading Whisper {model_name} on {backend} ({compute}).")
                    self.model = WhisperModel(model_name, device=device, compute_type=compute)
                    self.key = key
                segments, details = self.model.transcribe(str(path), language="zh", word_timestamps=True,
                                                          vad_filter=True, beam_size=5)
                cues, words = [], []
                for segment in segments:
                    control.checkpoint()
                    start = max(0, round(segment.start * 1000))
                    end = max(start + 1, round(segment.end * 1000))
                    if segment.text.strip():
                        cues.append(Cue(start, end, segment.text.strip()))
                    for word in segment.words or ():
                        if word.start is not None and word.end is not None:
                            words.append({"start": round(word.start * 1000), "end": round(word.end * 1000),
                                          "text": word.word})
                    progress_duration = duration or details.duration
                    update(min(1, segment.end / progress_duration) if progress_duration else 0)
                return cues, words
            except (RuntimeError, OSError) as error:
                if device != "cuda":
                    raise
                self.model, self.key = None, None
                log(f"CUDA unavailable ({error}). Falling back to CPU.")
        raise RuntimeError("Whisper could not initialize.")


def speak(text, voice, path):
    import edge_tts

    async def render():
        service = edge_tts.Communicate(text, voice, connect_timeout=10, receive_timeout=20)
        await asyncio.wait_for(service.save(str(path)), timeout=45)

    asyncio.run(render())


def build_narration(cues, info, voice, temporary, ffmpeg, control, update):
    """Place PCM samples at their cue offsets, including overlapping cues."""
    duration = info.duration
    if duration <= 0 or duration > 24 * 3600:
        raise ValueError("Dubbing requires a known media duration of up to 24 hours.")
    samples = round(duration * SAMPLE_RATE)
    raw, wav = temporary / "timeline.pcm", temporary / "narration.wav"
    with raw.open("w+b") as timeline:
        timeline.truncate(samples * 2)
        for index, cue in enumerate(cues):
            control.checkpoint()
            start = round(cue.start * SAMPLE_RATE / 1000)
            available = min(samples - start, round((cue.end - cue.start) * SAMPLE_RATE / 1000))
            if not cue.khmer.strip() or available < 1:
                continue
            mp3, clip = temporary / "cue.mp3", temporary / "cue.wav"
            for attempt in range(2):
                try:
                    speak(cue.khmer, voice, mp3)
                    break
                except Exception:
                    control.checkpoint()
                    if attempt == 1:
                        raise
                    ffmpeg.log(f"Retrying Khmer speech synthesis for cue {index + 1}.")
            control.checkpoint()
            decode = ["-i", str(mp3), "-ac", "1", "-ar", str(SAMPLE_RATE), "-c:a", "pcm_s16le"]
            ffmpeg.run([*decode, str(clip)])
            with wave.open(str(clip), "rb") as source:
                length = source.getnframes()
            if length > available:
                ffmpeg.run([*decode, "-af", atempo_filter(length / available), str(clip)])
            with wave.open(str(clip), "rb") as source:
                speech = array("h", source.readframes(available))
            if speech:
                timeline.seek(start * 2)
                background = array("h", timeline.read(len(speech) * 2))
                mixed = array("h", (max(-32768, min(32767, a + b)) for a, b in zip(speech, background)))
                timeline.seek(start * 2)
                timeline.write(mixed.tobytes())
            update((index + 1) / len(cues))
        timeline.seek(0)
        with wave.open(str(wav), "wb") as output:
            output.setparams((1, 2, SAMPLE_RATE, samples, "NONE", "not compressed"))
            while block := timeline.read(1024 * 1024):
                control.checkpoint()
                output.writeframesraw(block)
    return wav


class Pipeline:
    def __init__(self, settings, api_key, control, stage, log, whisper=None, metadata=lambda _info: None):
        self.settings, self.api_key, self.control = settings, api_key, control
        self.stage, self.log, self.metadata = stage, log, metadata
        self.ffmpeg = FFmpeg(control, log)
        self.whisper = whisper or Whisper()
        self.percent = 0

    def update(self, stage, percent):
        self.percent = max(self.percent, min(99, round(percent)))
        self.stage(stage, self.percent)

    def run(self, source, base, edited=None):
        self.percent = 0
        self.control.checkpoint()
        base.parent.mkdir(parents=True, exist_ok=True)
        review = project_path(base)
        if review.is_file():
            load_project(review, source)
        self.log(f"Processing {source.name}")
        with TemporaryDirectory(prefix=".shadow-", dir=base.parent) as directory:
            temporary = Path(directory)
            subtitle_input = source.suffix.lower() == ".srt"
            info = None
            if edited is None:
                if subtitle_input:
                    cues, words = read_srt(source), []
                else:
                    self.update("Extracting Audio", 2)
                    info = self.ffmpeg.probe(source)
                    self.metadata(info)
                    if not info.has_audio:
                        raise ValueError("The input does not contain an audio stream.")
                    wav = temporary / "speech.wav"
                    self.ffmpeg.run(extract_audio_command(source, wav), duration=info.duration,
                                    on_progress=lambda ratio: self.update("Extracting Audio", 2 + ratio * 10))
                    self.update("Transcribing ZH", 12)
                    cues, words = self.whisper.transcribe(
                        wav, self.settings.model, info.duration, self.control,
                        lambda ratio: self.update("Transcribing ZH", 12 + ratio * 38), self.log)
                if not cues:
                    raise ValueError("No Chinese speech or subtitle cues were found.")
                self.update("Translating → KM", 50)
                translator = create_translator(self.settings, self.api_key, self.control.checkpoint, self.log)
                try:
                    translated = []
                    for index, cue in enumerate(cues):
                        self.control.checkpoint()
                        translated.append(Cue(cue.start, cue.end, cue.chinese, translator.translate(cue.chinese)))
                        self.update("Translating → KM", 50 + (index + 1) / len(cues) * 22)
                    cues = translated
                finally:
                    if hasattr(translator, "close"):
                        translator.close()
            else:
                cues = list(edited)
                words = []
                if review.is_file():
                    # Keep ASR word timing only if the Chinese text and timing are intact.
                    previous = load_project(review, source)
                    if [(c.start, c.end, c.chinese) for c in previous] == [(c.start, c.end, c.chinese) for c in cues]:
                        words = json.loads(review.read_text(encoding="utf-8")).get("words", [])
                if not cues:
                    raise ValueError("Add at least one valid subtitle cue.")
            self.control.checkpoint()
            save_project(review, source, cues, words)
            outputs = self.render(source, base, temporary, cues, info)
            return Result(outputs, review)

    def render(self, source, base, temporary, cues, info):
        settings = self.settings
        self.update("Rendering Video", 72)
        media = source.suffix.lower() != ".srt"
        if media and info is None and (settings.hard or settings.soft or settings.dubbing):
            info = self.ffmpeg.probe(source)
            self.metadata(info)
        video = bool(info and info.has_video and source.suffix.lower() in VIDEO)
        if (video and settings.soft or media and settings.dubbing) and not any(cue.khmer.strip() for cue in cues):
            raise ValueError("The selected subtitle or voice track requires at least one Khmer cue.")
        if not video and (settings.hard or settings.soft):
            self.log("Video subtitle rendering skipped for this audio or subtitle input.")
        if not media and settings.dubbing:
            self.log("Dubbing requires a video or audio input.")
        exports = []
        for mode, enabled in (("zh", settings.chinese), ("km", settings.khmer), ("zh-km", settings.bilingual)):
            if enabled:
                path = temporary / f"captions.{mode}.srt"
                write_srt(path, cues, mode)
                exports.append((path, f".{mode}.srt"))
        renders = []
        if video and settings.hard:
            ass = temporary / "captions.ass"
            ass.write_text(ass_text(cues, settings.style), encoding="utf-8")
            file = temporary / "hard.mp4"
            font_setting = os.getenv("SHADOW_TRANSLATOR_FONTS_DIR")
            fonts_dir = Path(font_setting).expanduser().resolve() if font_setting else None
            if fonts_dir and not fonts_dir.is_dir():
                raise ValueError("SHADOW_TRANSLATOR_FONTS_DIR must point to an existing directory.")
            renders.append((lambda: hard_sub_command(source, Path(ass.name), file, fonts_dir), file, ".hard-km.mp4"))
        if video and settings.soft:
            srt = temporary / "soft.srt"
            write_srt(srt, cues, "km")
            soft = temporary / "soft.mp4"
            renders.append((lambda: soft_sub_command(source, srt, soft), soft, ".soft-km.mp4"))
        if media and settings.dubbing:
            ext = ".mp4" if video else ".m4a"
            dub = temporary / ("dubbed" + ext)
            def prepare_dub():
                narration = build_narration(cues, info, settings.voice, temporary, self.ffmpeg, self.control,
                                            lambda ratio: self.update("Synthesizing Khmer Voice", offset + ratio * width * 0.7))
                return dub_command(source, narration, dub, info)
            renders.append((prepare_dub, dub, ".dubbed-km" + ext))
        for index, (command, path, suffix) in enumerate(renders):
            width = 27 / len(renders)
            offset = 72 + index * width
            args = command()
            self.update("Rendering Video", offset)
            self.ffmpeg.run(args, cwd=temporary, duration=info.duration,
                            on_progress=lambda ratio: self.update("Rendering Video", offset + ratio * width))
            exports.append((path, suffix))
        self.control.checkpoint()
        final = []
        for path, suffix in exports:
            target = base.with_name(base.name + suffix)
            path.replace(target)
            final.append(target)
        if not final:
            self.log("No selected exports apply to this input. The subtitle review project was saved.")
        return tuple(final)
