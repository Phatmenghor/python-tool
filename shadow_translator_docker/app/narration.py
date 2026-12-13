"""Generate and align translated speech for the exported MP4."""
from array import array
import asyncio
from hashlib import sha256
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
import time
import wave

from .languages import LANGUAGES

SAMPLE_RATE = 24_000


def _alternate_voices(voice):
    for _, _, voices in LANGUAGES.values():
        if voice in voices:
            return tuple(v for v in voices if v != voice)
    return ()


def speak(text, voice, path):
    import edge_tts

    async def render():
        service = edge_tts.Communicate(text, voice, connect_timeout=10, receive_timeout=20)
        await asyncio.wait_for(service.save(str(path)), timeout=45)

    asyncio.run(render())



class VoiceoverUnavailable(RuntimeError):
    """The speech service did not produce a usable clip."""


def _fetch_single_voice(text, voice, cache, temporary, control, log, cue_number):
    key = sha256(f"{voice}\0{text}".encode("utf-8")).hexdigest()
    path = cache / f"{key}.mp3"
    if path.is_file() and path.stat().st_size > 0:
        return path

    for attempt, delay in enumerate((2, 6, 0), 1):
        control.checkpoint()
        with NamedTemporaryFile(dir=cache, suffix=".mp3", delete=False) as handle:
            pending = Path(handle.name)
        try:
            speak(text, voice, pending)
            if pending.stat().st_size == 0:
                raise RuntimeError("No audio received.")
            pending.replace(path)
            return path
        except Exception as error:
            control.checkpoint()
            if not delay:
                raise VoiceoverUnavailable(f"Edge speech did not return audio for cue #{cue_number} with {voice} after {attempt} attempts.") from error
            log(f"Voiceover cue #{cue_number}: no audio yet with {voice}. Retrying in {delay}s.")
            for _ in range(delay * 5):
                control.checkpoint()
                time.sleep(0.2)
        finally:
            pending.unlink(missing_ok=True)


def speech_clip(text, voice, temporary, control, log, cue_number):
    cache = Path(os.getenv("SHADOW_NARRATION_CACHE", "/data/narration"))
    try:
        cache.mkdir(parents=True, exist_ok=True)
    except OSError:
        cache = temporary

    candidates = (voice, *_alternate_voices(voice))
    last_error = None
    for index, candidate in enumerate(candidates):
        try:
            return _fetch_single_voice(text, candidate, cache, temporary, control, log, cue_number)
        except VoiceoverUnavailable as error:
            last_error = error
            if index + 1 < len(candidates):
                log(f"Voice {candidate} unavailable for cue #{cue_number}; falling back to {candidates[index + 1]}.")
    raise last_error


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
            next_start = cues[index + 1].start if index + 1 < len(cues) else round(duration * 1000)
            latest_end = min(max(cue.end, next_start), cue.end + 1300)
            available = min(samples - start, round((latest_end - cue.start) * SAMPLE_RATE / 1000))
            if not cue.khmer.strip() or available < 1:
                continue
            mp3 = speech_clip(cue.khmer, voice, temporary, control, ffmpeg.log, index + 1)
            clip = temporary / "cue.wav"
            control.checkpoint()
            decode = ["-loglevel", "error", "-i", str(mp3), "-ac", "1", "-ar", str(SAMPLE_RATE), "-c:a", "pcm_s16le"]
            ffmpeg.run([*decode, str(clip)])
            with wave.open(str(clip), "rb") as source:
                length = source.getnframes()
            if length > available:
                ffmpeg.run([*decode, "-af", f"atempo={min(length / available, 1.35):.6f}", str(clip)])
            with wave.open(str(clip), "rb") as source:
                speech = array("h", source.readframes(available))
            if original_too_long := length > available * 1.35:
                ffmpeg.log(f"Narration cue #{index + 1} exceeded its time slot. Review this cue.")
            if speech:
                if original_too_long:
                    fade = min(len(speech), round(SAMPLE_RATE * 0.03))
                    for i in range(fade):
                        speech[len(speech) - fade + i] = round(speech[len(speech) - fade + i] * (fade - i - 1) / fade)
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

