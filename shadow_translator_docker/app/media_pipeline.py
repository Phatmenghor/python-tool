"""Speech transcription, translation and FFmpeg rendering."""
from dataclasses import asdict, dataclass, replace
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

from .config import VIDEO, write_json
from .srt_utils import Cue, ass_text, load_project, project_path, read_srt, save_project, write_srt
from .translator_engine import OllamaTranslator, create_translator, process_flags, subtitle_warnings

from .languages import LANGUAGES, language_name, narration_voice
from .narration import VoiceoverUnavailable, build_narration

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


def hard_sub_command(source, subtitles, target, fonts_dir=None, *, narration=None):
    expression = f"subtitles=filename={filter_escape(subtitles)}"
    if fonts_dir:
        expression += f":fontsdir={filter_escape(fonts_dir)}"
    inputs = ["-i", str(source)]
    if narration:
        inputs.extend(["-i", str(narration)])
    audio = "1:a:0" if narration else "0:a:0?"
    return [*inputs, "-map", "0:V:0", "-map", audio, "-vf", f"{expression},{EVEN_FRAME}",
            "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(target)]


def soft_sub_command(source, subtitles, target, language="km"):
    return ["-i", str(source), "-i", str(subtitles), "-map", "0:V:0", "-map", "0:a:0?", "-map", "1:s:0", "-vf", EVEN_FRAME,
            "-c:v", "libx264", "-crf", "19", "-pix_fmt", "yuv420p", "-c:a", "aac",
            "-c:s", "mov_text", "-metadata:s:s:0", f"language={LANGUAGES[language][1]}",
            "-metadata:s:s:0", f"title={language_name(language)}", "-movflags", "+faststart", str(target)]


class FFmpeg:
    def __init__(self, control, log):
        self.ffmpeg = shutil.which("ffmpeg")
        self.ffprobe = shutil.which("ffprobe")
        self.control, self.log = control, log

    def probe(self, source):
        self.control.checkpoint()
        if not self.ffprobe:
            return self.probe_with_pyav(source)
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

    def probe_with_pyav(self, source):
        try:
            import av
        except ImportError as error:
            raise RuntimeError("Install the app’s Python dependencies or FFmpeg to read media.") from error
        try:
            with av.open(str(source)) as container:
                duration = (container.duration or 0) / av.time_base
                for stream in container.streams:
                    if stream.duration is not None and stream.time_base is not None:
                        duration = max(duration, float(stream.duration * stream.time_base))
                info = MediaInfo(duration, any(
                    stream.type == "video" and not stream.disposition & getattr(stream.disposition, "attached_pic", 0x400)
                    for stream in container.streams
                ), bool(container.streams.audio))
        except (OSError, ValueError, av.FFmpegError) as error:
            raise RuntimeError(f"Could not read the media file: {error}") from error
        self.control.checkpoint()
        return info

    def run(self, arguments, *, cwd=None, duration=0, on_progress=lambda _ratio: None):
        if not self.ffmpeg:
            raise RuntimeError("FFmpeg is required for video and voiceover exports. Install it or choose Subtitles Only.")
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


def decode_waveform(source, control, on_samples=lambda _count: None):
    """Feed Whisper 16 kHz mono PCM without depending on its PyAV wrapper."""
    import av
    import numpy as np

    samples = bytearray()
    resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)
    with av.open(str(source)) as container:
        for frame in container.decode(audio=0):
            control.checkpoint()
            frame.pts = None
            for converted in resampler.resample(frame):
                samples.extend(converted.to_ndarray().tobytes())
            on_samples(len(samples) // 2)
        for converted in resampler.resample(None):
            samples.extend(converted.to_ndarray().tobytes())
    if not samples:
        raise RuntimeError("No decodable audio was found in this file.")
    return np.frombuffer(samples, dtype=np.int16).astype(np.float32) / 32768.0


class Whisper:
    def __init__(self):
        self.model = None
        self.key = None

    def transcribe(self, path, model_name, duration, control, update, log, *, language="zh", activity=lambda *_: None):
        from faster_whisper import WhisperModel
        import ctranslate2

        activity("Decoding audio", 0, round(duration) if duration else -1)
        waveform = decode_waveform(path, control, lambda samples:
                                   activity("Decoding audio", samples // 16000, round(duration) if duration else -1))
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
                    activity(f"Loading Whisper {model_name}", -1, -1)
                    log(f"Loading Whisper {model_name} on {backend} ({compute}).")
                    self.model = WhisperModel(model_name, device=device, compute_type=compute)
                    self.key = key
                activity("Recognizing speech", -1, -1)
                segments, details = self.model.transcribe(waveform, language=None if language == "auto" else language, word_timestamps=True,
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
                    activity("Recognizing speech", round(segment.end), round(progress_duration) if progress_duration else -1)
                return cues, words
            except (RuntimeError, OSError) as error:
                if device != "cuda":
                    raise
                self.model, self.key = None, None
                log(f"CUDA unavailable ({error}). Falling back to CPU.")
        raise RuntimeError("Whisper could not initialize.")


class Pipeline:
    def __init__(self, settings, control, stage, log, whisper=None, metadata=lambda _info: None, activity=lambda *_: None):
        self.settings, self.control = settings, control
        self.stage, self.log, self.metadata = stage, log, metadata
        self.ffmpeg = FFmpeg(control, log)
        self.whisper = whisper or Whisper()
        self.percent = 0
        self.activity = activity
        self.last_stage = None
        self.last_work = ("", -1, -1)
        self.work_time = 0.0

    def report_work(self, label, done=-1, total=-1):
        now = time.monotonic()
        event = (label, done, total)
        urgent = label != self.last_work[0] or (total > 0 and done >= total)
        if event != self.last_work and (urgent or now - self.work_time >= 0.12):
            self.last_work, self.work_time = event, now
            self.activity(*event)

    def update(self, stage, percent):
        percent = max(self.percent, min(99, round(percent)))
        if (stage, percent) != (self.last_stage, self.percent):
            self.last_stage, self.percent = stage, percent
            self.stage(stage, percent)

    def run(self, source, base, edited=None, *, source_identity=None, retranslate=False):
        self.percent = 0
        self.last_stage = None
        self.control.checkpoint()
        source_code, target_code = self.settings.source_language, self.settings.target_language
        base.parent.mkdir(parents=True, exist_ok=True)
        identity = source_identity or source
        review = project_path(base, (source_code, target_code))
        transcription_stage = f"Transcribing {source_code.upper()}" if source_code != "auto" else "Transcribing"
        translation_stage = f"Translating → {target_code.upper()}"
        if review.is_file():
            load_project(review, identity)
        work_file = review.with_suffix(".working.json")
        try:
            details = source.stat()
            fingerprint = [details.st_size, details.st_mtime_ns, self.settings.model]
        except OSError:
            fingerprint = None
        translation = [source_code, target_code, self.settings.variant, self.settings.engine]
        translation.extend([self.settings.llm_model, "contextual-subtitles-v2"])
        asr_language = source_code
        self.log(f"Processing {source.name}")
        with TemporaryDirectory(prefix=".shadow-", dir=base.parent) as directory:
            temporary = Path(directory)
            subtitle_input = source.suffix.lower() == ".srt"
            info = None
            if edited is None:
                resumed = self.read_work(base, work_file, identity, fingerprint, translation)
                if resumed is None and retranslate and fingerprint is not None and not subtitle_input:
                    resumed = self.read_saved_transcript(base, identity, fingerprint[1], source_code, target_code)
                translated_count = 0
                if resumed:
                    cues, words, translated_count, asr_language = resumed
                    if retranslate:
                        cues = [Cue(cue.start, cue.end, cue.chinese) for cue in cues]
                        translated_count = 0
                    self.log(f"Reusing saved Whisper transcript ({asr_language}, {len(cues):,} cues).")
                    if retranslate:
                        self.log("Starting a fresh translation from cue #1.")
                    else:
                        self.log(f"Resuming translation from {translated_count:,} saved cues")
                elif subtitle_input:
                    cues, words = read_srt(source), []
                else:
                    self.update("Extracting Audio", 2)
                    self.report_work("Opening media")
                    info = self.ffmpeg.probe(source)
                    self.metadata(info)
                    if not info.has_audio:
                        raise ValueError("The input does not contain an audio stream.")
                    speech_input = source
                    if self.ffmpeg.ffmpeg:
                        speech_input = temporary / "speech.wav"
                        self.report_work("Extracting audio")
                        self.ffmpeg.run(extract_audio_command(source, speech_input), duration=info.duration,
                                        on_progress=lambda ratio: self.update("Extracting Audio", 2 + ratio * 10))
                    else:
                        self.log("Reading the original audio directly with the app’s built-in decoder.")
                    self.update(transcription_stage, 12)
                    cues, words = self.whisper.transcribe(
                        speech_input, self.settings.model, info.duration, self.control,
                        lambda ratio: self.update(transcription_stage, 12 + ratio * 38), self.log,
                        language=source_code, activity=self.report_work)
                if not cues:
                    raise ValueError("No speech or subtitle cues were found.")
                self.update(translation_stage, 50 + translated_count / len(cues) * 22)
                self.report_work("Translating subtitle cues", translated_count, len(cues))
                self.save_work(work_file, identity, fingerprint, asr_language, translation, cues, words, translated_count)
                translator = None
                try:
                    if source_code != target_code:
                        def log_translation(message):
                            self.log(f"{message} · Cue #{translated_count + 1:,}/{len(cues):,}")

                        translator = create_translator(self.settings, self.control.checkpoint, log_translation)
                    for index in range(translated_count, len(cues)):
                        self.control.checkpoint()
                        cue = cues[index]
                        if isinstance(translator, OllamaTranslator):
                            before = tuple(item.chinese for item in cues[max(0, index - 2):index] if cue.start - item.end < 8000)
                            after = tuple(item.chinese for item in cues[index + 1:index + 3] if item.start - cue.end < 8000)
                            text = translator.translate_cue(cue.chinese, before, after)
                        else:
                            text = translator.translate(cue.chinese) if translator else cue.chinese
                        cues[index] = Cue(cue.start, cue.end, cue.chinese, text)
                        translated_count = index + 1
                        self.report_work("Translating subtitle cues", translated_count, len(cues))
                        self.update(translation_stage, 50 + translated_count / len(cues) * 22)
                        if translated_count % 8 == 0:
                            self.save_work(work_file, identity, fingerprint, asr_language, translation, cues, words, translated_count)
                finally:
                    self.save_work(work_file, identity, fingerprint, asr_language, translation, cues, words, translated_count)
                    if hasattr(translator, "close"):
                        translator.close()
            else:
                cues = list(edited)
                words = []
                if review.is_file():
                    # Keep ASR word timing only if the Chinese text and timing are intact.
                    previous = load_project(review, identity)
                    if [(c.start, c.end, c.chinese) for c in previous] == [(c.start, c.end, c.chinese) for c in cues]:
                        words = json.loads(review.read_text(encoding="utf-8")).get("words", [])
                if not cues:
                    raise ValueError("Add at least one valid subtitle cue.")
            self.control.checkpoint()
            if edited is None and source_code != target_code:
                flagged = 0
                for index, cue in enumerate(cues, 1):
                    warnings = subtitle_warnings(cue.chinese, cue.khmer, target_code)
                    if warnings:
                        flagged += 1
                        self.log(f"Review cue #{index}: {'; '.join(warnings)}.")
                if flagged:
                    self.log(f"Subtitle review: {flagged} of {len(cues)} cues flagged. Open Subtitle Review to check them.")
            save_project(review, identity, cues, words)
            outputs = self.render(source, base, temporary, cues, info)
            return Result(outputs, review)

    def read_saved_transcript(self, base, identity, input_mtime, source_code, target_code):
        for language in dict.fromkeys((source_code, "auto")):
            review = project_path(base, (language, target_code))
            try:
                if review.stat().st_mtime_ns < input_mtime:
                    continue
                cues = load_project(review, identity)
                words = json.loads(review.read_text(encoding="utf-8")).get("words", [])
                if cues and isinstance(words, list):
                    return cues, words, 0, language
            except (OSError, ValueError, TypeError, KeyError):
                continue
        return None

    def read_work(self, base, path, source, fingerprint, translation):
        if fingerprint is None:
            return None
        source_code, target_code = translation[:2]
        for language in dict.fromkeys((source_code, "auto")):
            for target in dict.fromkeys((target_code, *LANGUAGES)):
                candidate = project_path(base, (language, target)).with_suffix(".working.json")
                try:
                    data = json.loads(candidate.read_text(encoding="utf-8"))
                    saved = data["fingerprint"]
                    if data["source"] != str(source) or saved[:3] != fingerprint:
                        continue
                    # Legacy checkpoints encode the speech language in the filename.
                    asr_language = data.get("asr_language", language)
                    if asr_language not in {source_code, "auto"}:
                        continue
                    cues = [Cue(**cue) for cue in data["cues"]]
                    words = data["words"]
                    if not cues or not isinstance(words, list):
                        continue
                    done = data["done"]
                    if candidate == path and data.get("translation") == translation and type(done) is int and 0 <= done <= len(cues):
                        return cues, words, done, asr_language
                    return [Cue(cue.start, cue.end, cue.chinese) for cue in cues], words, 0, asr_language
                except (OSError, ValueError, TypeError, KeyError, AttributeError):
                    continue
        return None

    def save_work(self, path, source, fingerprint, asr_language, translation, cues, words, done):
        if fingerprint is not None:
            write_json(path, {"source": str(source), "fingerprint": fingerprint, "asr_language": asr_language,
                              "translation": translation, "cues": [asdict(cue) for cue in cues],
                              "words": words, "done": done})

    def render(self, source, base, temporary, cues, info):
        settings = self.settings
        source_code, target_code = settings.source_language, settings.target_language
        media = source.suffix.lower() != ".srt"
        if media and info is None and (settings.hard or settings.soft):
            info = self.ffmpeg.probe(source)
            self.metadata(info)
        video = bool(info and info.has_video and source.suffix.lower() in VIDEO)
        self.update("Rendering Video" if video and (settings.hard or settings.soft) else "Exporting Subtitles", 72)
        self.report_work("Preparing exports")
        if (video and settings.soft) and not any(cue.khmer.strip() for cue in cues):
            raise ValueError("The selected subtitle track requires at least one translated cue.")
        if not video and (settings.hard or settings.soft):
            self.log("Video subtitle rendering skipped for this audio or subtitle input.")
        exports = []
        source_suffix = ("source" if source_code == "auto" else
                         f"{source_code}-source" if source_code == target_code else source_code)
        suffixes = (("zh", source_suffix, settings.chinese), ("km", target_code, settings.khmer),
                    ("zh-km", f"{source_suffix}-{target_code}", settings.bilingual))
        for mode, suffix, enabled in suffixes:
            if enabled:
                path = temporary / f"captions.{mode}.srt"
                write_srt(path, cues, mode)
                exports.append((path, f".{suffix}.srt"))
        renders = []
        if video and settings.hard:
            ass = temporary / "captions.ass"
            style = settings.style
            if target_code == "km":
                defaults = type(style)()
                style = replace(style, size=68 if style.size == defaults.size else style.size,
                                margin=140 if style.margin == defaults.margin else style.margin)
            ass.write_text(ass_text(cues, style), encoding="utf-8")
            file = temporary / "hard.mp4"
            font_setting = os.getenv("SHADOW_TRANSLATOR_FONTS_DIR")
            fonts_dir = Path(font_setting).expanduser().resolve() if font_setting else None
            if fonts_dir and not fonts_dir.is_dir():
                raise ValueError("SHADOW_TRANSLATOR_FONTS_DIR must point to an existing directory.")
            def prepare_video():
                narration = None
                if settings.dubbing:
                    if not any(cue.khmer.strip() for cue in cues):
                        raise ValueError("Translate the subtitles before creating narration.")
                    self.update("Synthesizing Voice", 72)
                    self.report_work("Generating translated narration", 0, len(cues))

                    def voice_progress(ratio):
                        self.update("Synthesizing Voice", 72 + ratio * 12)
                        self.report_work("Generating translated narration", round(ratio * len(cues)), len(cues))

                    try:
                        narration = build_narration(cues, info, narration_voice(settings), temporary,
                                                    self.ffmpeg, self.control, voice_progress)
                    except VoiceoverUnavailable as error:
                        audio = "Original audio kept." if info.has_audio else "The source has no audio."
                        self.log(f"Voiceover unavailable: {error} {audio} The subtitled MP4 will still be saved.")
                return hard_sub_command(source, Path(ass.name), file, fonts_dir, narration=narration)

            renders.append((prepare_video, file, f".hard-{target_code}.mp4"))
        if video and settings.soft:
            srt = temporary / "soft.srt"
            write_srt(srt, cues, "km")
            soft = temporary / "soft.mp4"
            renders.append((lambda: soft_sub_command(source, srt, soft, target_code), soft, f".soft-{target_code}.mp4"))
        for index, (command, path, suffix) in enumerate(renders):
            width = 27 / len(renders)
            offset = 72 + index * width
            args = command()
            offset = self.percent if settings.dubbing else offset
            width = 99 - offset if settings.dubbing else width
            self.update("Rendering Video", offset)
            self.report_work(f"Rendering output {index + 1} of {len(renders)}")
            self.ffmpeg.run(args, cwd=temporary, duration=info.duration,
                            on_progress=lambda ratio: self.update("Rendering Video", offset + ratio * width))
            exports.append((path, suffix))
        self.control.checkpoint()
        final = []
        self.report_work("Saving output files", 0, len(exports))
        for path, suffix in exports:
            target = base.with_name(base.name + suffix)
            path.replace(target)
            final.append(target)
            self.report_work("Saving output files", len(final), len(exports))
        if not final:
            raise ValueError("The input has no video stream to export as MP4. The subtitle review project was saved.")
        return tuple(final)
