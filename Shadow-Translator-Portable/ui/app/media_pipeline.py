"""Speech transcription, translation, narration, and FFmpeg rendering."""
from array import array
import asyncio
from dataclasses import asdict, dataclass, replace
import json
import math
from pathlib import Path, PureWindowsPath
import os
import platform
from queue import Empty, SimpleQueue
import signal
import shutil
import subprocess
from tempfile import TemporaryDirectory
from threading import Condition, Thread
import time
import wave

from .work_estimate import Estimate
from .config import OFFLINE_ENGINE, OLLAMA_ENGINE, VIDEO, write_json
from .srt_utils import Cue, ass_text, load_project, project_path, read_srt, save_project, write_srt
from .translator_engine import create_translator, process_flags

from .languages import LANGUAGES, language_name, narration_voice, voices_for

SAMPLE_RATE = 24_000
EVEN_FRAME = "pad=ceil(iw/2)*2:ceil(ih/2)*2"


class Cancelled(Exception):
    """The operator cancelled the current job."""


class Control:
    def __init__(self):
        self.condition = Condition()
        self.paused = False
        self.pause_seconds = 0.0
        self.cancelled = False

    def pause(self, state):
        with self.condition:
            if state and not self.paused:
                self.pause_start = time.monotonic()
            elif self.paused and not state:
                self.pause_seconds += time.monotonic() - self.pause_start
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


def soft_sub_command(source, subtitles, target, language="km"):
    return ["-i", str(source), "-i", str(subtitles), "-map", "0:V:0", "-map", "0:a:0?", "-map", "1:s:0", "-vf", EVEN_FRAME,
            "-c:v", "libx264", "-crf", "19", "-pix_fmt", "yuv420p", "-c:a", "aac",
            "-c:s", "mov_text", "-metadata:s:s:0", f"language={LANGUAGES[language][1]}",
            "-metadata:s:s:0", f"title={language_name(language)}", "-movflags", "+faststart", str(target)]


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
                    if self.control.paused:
                        if os.name == "posix":
                            process.send_signal(signal.SIGSTOP)
                        try:
                            self.control.checkpoint()
                        finally:
                            if os.name == "posix":
                                process.send_signal(signal.SIGCONT)
                        last_line = time.monotonic()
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
                    elif duration and key in ("fps", "speed"):
                        self.log(f"FFmpeg {key}={value.strip()}")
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


def speech_end_ms(start, end, words):
    """Ignore a zero-length Whisper token stranded after a long silence."""
    if not words or end - start < 3000:
        return end
    tail = words[-1]
    if tail.start is None or tail.end is None or tail.start != tail.end or round(tail.end * 1000) != end:
        return end
    for word in reversed(words[:-1]):
        if word.start is not None and word.end is not None and word.end > word.start:
            last = round(word.end * 1000)
            if start < last <= end - 3000:
                return last
            break
    return end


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
                        end = speech_end_ms(start, end, segment.words)
                        cues.append(Cue(start, end, segment.text.strip()))
                    for word in segment.words or ():
                        if word.start is not None and word.end is not None:
                            words.append({"start": round(word.start * 1000), "end": round(word.end * 1000),
                                          "text": word.word})
                    progress_duration = duration or details.duration
                    update(min(1, segment.end / progress_duration) if progress_duration else 0)
                    activity("Recognizing speech", round(segment.end), round(progress_duration) if progress_duration else -1)
                if duration:
                    update(1)
                    activity("Recognizing speech", round(duration), round(duration))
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


def _sleep_with_checkpoint(duration, control, sleeper=time.sleep):
    remaining = duration
    while remaining > 0:
        control.checkpoint()
        step = min(remaining, 0.15)
        sleeper(step)
        remaining -= step


def build_narration(cues, info, voice, temporary, ffmpeg, control, update, *, alternate_voices=(), sleeper=time.sleep):
    """Place PCM samples at their cue offsets, including overlapping cues."""
    duration = info.duration
    if duration <= 0 or duration > 24 * 3600:
        raise ValueError("Dubbing requires a known media duration of up to 24 hours.")
    candidates = tuple(dict.fromkeys((voice, *alternate_voices)))
    samples = round(duration * SAMPLE_RATE)
    raw, wav = temporary / "timeline.pcm", temporary / "narration.wav"
    synthesized = 0
    with raw.open("w+b") as timeline:
        timeline.truncate(samples * 2)
        for index, cue in enumerate(cues):
            control.checkpoint()
            start = round(cue.start * SAMPLE_RATE / 1000)
            available = min(samples - start, round((cue.end - cue.start) * SAMPLE_RATE / 1000))
            if not cue.khmer.strip() or available < 1:
                continue
            if synthesized > 0:
                _sleep_with_checkpoint(0.3, control, sleeper)
            mp3, clip = temporary / "cue.mp3", temporary / "cue.wav"
            last_error = None
            for voice_index, candidate in enumerate(candidates):
                for attempt in range(2):
                    try:
                        speak(cue.khmer, candidate, mp3)
                        last_error = None
                        break
                    except Exception as error:
                        control.checkpoint()
                        last_error = error
                        if attempt == 0:
                            ffmpeg.log(f"Retrying speech synthesis for cue {index + 1} with {candidate} in 2s.")
                            _sleep_with_checkpoint(2.0, control, sleeper)
                if last_error is None:
                    synthesized += 1
                    break
                if voice_index + 1 < len(candidates):
                    ffmpeg.log(f"Voice {candidate} unavailable for cue {index + 1}; falling back to {candidates[voice_index + 1]}.")
            if last_error is not None:
                raise last_error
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
        self.estimate = Estimate()

    def measure(self, stage, done, total):
        self.estimate.paused = self.control.pause_seconds
        self.update(stage, self.estimate.observe(stage, done, total))

    def media_progress(self, stage, label, duration, ratio):
        self.measure(stage, ratio * duration, duration)
        if duration:
            self.report_work(label, min(int(duration * ratio), max(0, round(duration)-1)), round(duration))

    def report_work(self, label, done=-1, total=-1):
        now = time.monotonic()
        event = (label, done, total)
        urgent = label != self.last_work[0] or (total > 0 and done >= total) or label in {"Translating subtitle cues", "Synthesizing narration", "Saving output files"}
        if event != self.last_work and (urgent or now - self.work_time >= 0.12):
            self.last_work, self.work_time = event, now
            self.activity(*event)

    def update(self, stage, percent):
        percent = max(self.percent, min(99, round(percent)))
        if (stage, percent) != (self.last_stage, self.percent):
            self.last_stage, self.percent = stage, percent
            self.stage(stage, percent)

    def run(self, source, base, edited=None):
        self.percent = 0
        self.last_stage = None
        self.estimate = Estimate(base.parent / ".shadow-rates.json")
        self.estimate.plan["Pending transcript"] = 1
        self.control.checkpoint()
        source_code, target_code = self.settings.source_language, self.settings.target_language
        if edited is None and self.settings.engine == OFFLINE_ENGINE and source_code == "auto":
            raise ValueError("Offline NLLB needs a source language. Choose it in the workspace, then click Start Translation.")
        base.parent.mkdir(parents=True, exist_ok=True)
        review = project_path(base, (source_code, target_code))
        transcription_stage = f"Transcribing {source_code.upper()}" if source_code != "auto" else "Transcribing"
        translation_stage = f"Translating → {target_code.upper()}"
        if review.is_file():
            load_project(review, source)
        work_file = review.with_suffix(".working.json")
        try:
            details = source.stat()
            fingerprint = [details.st_size, details.st_mtime_ns, self.settings.model]
        except OSError:
            fingerprint = None
        translation = [source_code, target_code, self.settings.variant, self.settings.engine]
        if self.settings.engine == OLLAMA_ENGINE:
            translation.append(self.settings.llm_model)
        asr_language = source_code
        self.log(f"Processing {source.name}")
        with TemporaryDirectory(prefix=".shadow-", dir=base.parent) as directory:
            temporary = Path(directory)
            subtitle_input = source.suffix.lower() == ".srt"
            info = None
            if edited is None:
                resumed = self.read_work(base, work_file, source, fingerprint, translation)
                translated_count = 0
                if resumed:
                    cues, words, translated_count, asr_language = resumed
                    self.log("Using cached transcription")
                    self.log(f"Reusing saved Whisper transcript ({asr_language}, {len(cues):,} cues).")
                    self.log(f"Resuming translation from {translated_count:,} saved cues")
                elif subtitle_input:
                    cues, words = read_srt(source), []
                else:
                    self.update("Extracting Audio", 0)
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
                                        on_progress=lambda ratio: self.media_progress("Extracting Audio", "Extracting audio", info.duration, ratio))
                        self.report_work("Extracting audio", round(info.duration), round(info.duration))
                    else:
                        self.log("Reading the original audio directly with the app’s built-in decoder.")
                    self.update(transcription_stage, self.percent)
                    cues, words = self.whisper.transcribe(
                        speech_input, self.settings.model, info.duration, self.control,
                        lambda ratio: self.measure(transcription_stage, ratio * info.duration, info.duration), self.log,
                        language=source_code, activity=self.report_work)
                if not cues:
                    raise ValueError("No speech or subtitle cues were found.")
                self.estimate.plan = {"Synthesizing Voice": len(cues) if self.settings.dubbing else 0,
                                      "Rendering Video": info.duration if info and (self.settings.hard or self.settings.soft) else 0}
                self.measure(translation_stage, translated_count, len(cues))
                self.report_work("Translating subtitle cues", translated_count, len(cues))
                self.save_work(work_file, source, fingerprint, asr_language, translation, cues, words, translated_count)
                translator = None
                try:
                    if source_code != target_code:
                        def log_translation(message):
                            self.log(f"{message} · Cue #{translated_count + 1:,}/{len(cues):,}")

                        translator = create_translator(self.settings, self.control.checkpoint, log_translation)
                    for index in range(translated_count, len(cues)):
                        self.control.checkpoint()
                        cue = cues[index]
                        text = translator.translate(cue.chinese) if translator else cue.chinese
                        if source_code == "zh" and target_code == "km" and len(text) > 6 * max(1, len(cue.chinese)):
                            self.log(f"Review cue #{index + 1}: translation is unusually long ({len(text)} vs {len(cue.chinese)} characters).")
                        cues[index] = replace(cue, khmer=text)
                        translated_count = index + 1
                        self.report_work("Translating subtitle cues", translated_count, len(cues))
                        self.measure(translation_stage, translated_count, len(cues))
                        if translated_count % 8 == 0:
                            self.save_work(work_file, source, fingerprint, asr_language, translation, cues, words, translated_count)
                finally:
                    self.save_work(work_file, source, fingerprint, asr_language, translation, cues, words, translated_count)
                    if hasattr(translator, "close"):
                        translator.close()
            else:
                self.log("Using cached transcription")
                self.log("Using saved translation")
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
            work_file.unlink(missing_ok=True)
            outputs = self.render(source, base, temporary, cues, info)
            self.estimate.save()
            return Result(outputs, review)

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
                    return [replace(cue, khmer="") for cue in cues], words, 0, asr_language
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
        self.update("Preparing exports", self.percent)
        self.report_work("Preparing exports")
        source_code, target_code = settings.source_language, settings.target_language
        media = source.suffix.lower() != ".srt"
        if media and info is None and (settings.hard or settings.soft or settings.dubbing):
            info = self.ffmpeg.probe(source)
            self.metadata(info)
        video = bool(info and info.has_video and source.suffix.lower() in VIDEO)
        if (video and settings.soft or media and settings.dubbing) and not any(cue.khmer.strip() for cue in cues):
            raise ValueError("The selected subtitle or voice track requires at least one translated cue.")
        if not video and (settings.hard or settings.soft):
            self.log("Video subtitle rendering skipped for this audio or subtitle input.")
        if not media and settings.dubbing:
            self.log("Dubbing requires a video or audio input.")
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
            ass.write_text(ass_text(cues, settings.style), encoding="utf-8")
            file = temporary / "hard.mp4"
            font_setting = os.getenv("SHADOW_TRANSLATOR_FONTS_DIR")
            fonts_dir = Path(font_setting).expanduser().resolve() if font_setting else None
            if fonts_dir and not fonts_dir.is_dir():
                raise ValueError("SHADOW_TRANSLATOR_FONTS_DIR must point to an existing directory.")
            renders.append((lambda: hard_sub_command(source, Path(ass.name), file, fonts_dir), file, f".hard-{target_code}.mp4"))
        if video and settings.soft:
            srt = temporary / "soft.srt"
            write_srt(srt, cues, "km")
            soft = temporary / "soft.mp4"
            renders.append((lambda: soft_sub_command(source, srt, soft, target_code), soft, f".soft-{target_code}.mp4"))
        if media and settings.dubbing:
            ext = ".mp4" if video else ".m4a"
            dub = temporary / ("dubbed" + ext)
            def prepare_dub():
                self.measure("Synthesizing Voice", 0, len(cues))
                self.report_work("Synthesizing narration", 0, len(cues))

                def voice_progress(ratio):
                    self.measure("Synthesizing Voice", round(ratio * len(cues)), len(cues))
                    self.report_work("Synthesizing narration", round(ratio * len(cues)), len(cues))

                narration = build_narration(cues, info, narration_voice(settings), temporary, self.ffmpeg, self.control,
                                            voice_progress, alternate_voices=voices_for(target_code))
                return dub_command(source, narration, dub, info)
            renders.append((prepare_dub, dub, f".dubbed-{target_code}" + ext))
        self.estimate.plan = {"Rendering Video": len(renders) * info.duration if renders else 0,
                              "Synthesizing Voice": len(cues) if media and settings.dubbing else 0}
        for index, (command, path, suffix) in enumerate(renders):
            args = command()
            label = f"Rendering output {index + 1} of {len(renders)}"

            def render_progress(ratio):
                self.measure("Rendering Video", (index + ratio) * info.duration, len(renders) * info.duration)
                if info.duration:
                    self.report_work(label, min(int(ratio * info.duration), max(0, round(info.duration)-1)), round(info.duration))

            render_progress(0)
            self.ffmpeg.run(args, cwd=temporary, duration=info.duration, on_progress=render_progress)
            self.report_work(label, round(info.duration), round(info.duration))
            exports.append((path, suffix))
        self.control.checkpoint()
        final = []
        self.update("Validating output", self.percent)
        for index, (path, suffix) in enumerate(exports, 1):
            if not path.stat().st_size:
                raise ValueError(f"Empty export: {path.name}")
            if suffix.endswith(".mp4") and not self.ffmpeg.probe(path).has_video:
                raise ValueError("Exported MP4 has no video.")
            self.report_work("Checking outputs", index, len(exports))
        self.update("Saving Files", self.percent)
        self.report_work("Saving output files", 0, len(exports))
        for path, suffix in exports:
            target = base.with_name(base.name + suffix)
            path.replace(target)
            final.append(target)
            self.report_work("Saving output files", len(final), len(exports))
        if not final:
            self.log("No selected exports apply to this input. The subtitle review project was saved.")
        return tuple(final)
