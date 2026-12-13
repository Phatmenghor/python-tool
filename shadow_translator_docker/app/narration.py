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
OFFLINE_KHMER_TTS_MODEL = os.getenv("SHADOW_OFFLINE_KHMER_TTS_MODEL", "facebook/mms-tts-khm")

CHARACTER_PRESETS = {
    "narrator": (None, "+0%", "+0Hz"),
    "male": ("male", "+0%", "+0Hz"),
    "old_man": ("male", "-8%", "-18Hz"),
    "young_man": ("male", "+5%", "+14Hz"),
    "female": ("female", "+0%", "+0Hz"),
    "young_woman": ("female", "+6%", "+18Hz"),
    "child": ("female", "+8%", "+35Hz"),
}


def _language_voices(voice):
    for _, _, voices in LANGUAGES.values():
        if voice in voices:
            return voices
    return ()


def _alternate_voices(voice):
    voices = _language_voices(voice)
    return tuple(v for v in voices if v != voice)


def resolve_voice_profile(default_voice, speaker=""):
    """Map a character role/speaker preset to (voice, rate, pitch)."""
    key = (speaker or "").strip().casefold().replace(" ", "_").replace("-", "_")
    preset = CHARACTER_PRESETS.get(key)
    if not preset:
        return default_voice, "+0%", "+0Hz"
    slot, rate, pitch = preset
    voices = _language_voices(default_voice)
    if slot == "male" and voices:
        return next((v for v in voices if "Piseth" in v or "Guy" in v or "Yunxi" in v), voices[0]), rate, pitch
    if slot == "female" and voices:
        return next((v for v in voices if "Sreymom" in v or "Jenny" in v or "Xiaoxiao" in v), voices[0]), rate, pitch
    return default_voice, rate, pitch


def _offline_khmer_tts_available():
    if not os.getenv("SHADOW_OFFLINE_KHMER_TTS", "1").strip().lower() in {"1", "true", "yes", "on"}:
        return False
    try:
        import torch  # noqa: F401
        from transformers import AutoTokenizer, VitsModel  # noqa: F401
    except ImportError:
        return False
    return True


def offline_khmer_speak(text, path):
    """Synthesize Khmer speech locally using cached facebook/mms-tts-khm."""
    import torch
    from transformers import AutoTokenizer, VitsModel

    tokenizer = AutoTokenizer.from_pretrained(OFFLINE_KHMER_TTS_MODEL, local_files_only=True)
    model = VitsModel.from_pretrained(OFFLINE_KHMER_TTS_MODEL, local_files_only=True)
    inputs = tokenizer(text, return_tensors="pt")
    with torch.no_grad():
        waveform = model(**inputs).waveform.squeeze().cpu().numpy()
    rate = int(getattr(model.config, "sampling_rate", 16_000))
    pcm = array("h", (max(-32768, min(32767, round(float(sample) * 32767))) for sample in waveform))
    with wave.open(str(path), "wb") as output:
        output.setparams((1, 2, rate, len(pcm), "NONE", "not compressed"))
        output.writeframes(pcm.tobytes())


def speak(text, voice, path, *, rate="+0%", pitch="+0Hz"):
    import edge_tts

    async def render():
        service = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch, connect_timeout=10, receive_timeout=20)
        await asyncio.wait_for(service.save(str(path)), timeout=45)

    asyncio.run(render())



class VoiceoverUnavailable(RuntimeError):
    """The speech service did not produce a usable clip."""


def _fetch_single_voice(text, voice, cache, temporary, control, log, cue_number, *, rate="+0%", pitch="+0Hz", voice_strikes=None):
    cache_tag = f"{voice}\0{text}" if (rate, pitch) == ("+0%", "+0Hz") else f"{voice}\0{rate}\0{pitch}\0{text}"
    key = sha256(cache_tag.encode("utf-8")).hexdigest()
    path = cache / f"{key}.mp3"
    if path.is_file() and path.stat().st_size > 0:
        return path

    for attempt, delay in enumerate((1, 0), 1):
        control.checkpoint()
        with NamedTemporaryFile(dir=cache, suffix=".mp3", delete=False) as handle:
            pending = Path(handle.name)
        try:
            if (rate, pitch) == ("+0%", "+0Hz"):
                speak(text, voice, pending)
            else:
                speak(text, voice, pending, rate=rate, pitch=pitch)
            if pending.stat().st_size == 0:
                raise RuntimeError("No audio received.")
            pending.replace(path)
            return path
        except Exception as error:
            control.checkpoint()
            if voice_strikes is not None:
                voice_strikes[voice] = voice_strikes.get(voice, 0) + 1
            if not delay:
                raise VoiceoverUnavailable(f"Edge speech did not return audio for cue #{cue_number} with {voice} after {attempt} attempts.") from error
            log(f"Voiceover cue #{cue_number}: no audio yet with {voice}. Retrying in {delay}s.")
            for _ in range(delay * 5):
                control.checkpoint()
                time.sleep(0.2)
        finally:
            pending.unlink(missing_ok=True)


def speech_clip(text, voice, temporary, control, log, cue_number, *, rate="+0%", pitch="+0Hz", demoted_voices=None, voice_strikes=None):
    cache = Path(os.getenv("SHADOW_NARRATION_CACHE", "/data/narration"))
    try:
        cache.mkdir(parents=True, exist_ok=True)
    except OSError:
        cache = temporary

    raw_candidates = (voice, *_alternate_voices(voice))
    if demoted_voices:
        candidates = tuple(sorted(raw_candidates, key=lambda v: v in demoted_voices))
    else:
        candidates = raw_candidates
    last_error = None
    for index, candidate in enumerate(candidates):
        try:
            return _fetch_single_voice(
                text, candidate, cache, temporary, control, log, cue_number,
                rate=rate, pitch=pitch, voice_strikes=voice_strikes,
            )
        except VoiceoverUnavailable as error:
            last_error = error
            if demoted_voices is not None:
                demoted_voices.add(candidate)
            if index + 1 < len(candidates):
                log(f"Voice {candidate} unavailable for cue #{cue_number}; falling back to {candidates[index + 1]}.")
        finally:
            if demoted_voices is not None and voice_strikes is not None and voice_strikes.get(candidate, 0) >= 2:
                demoted_voices.add(candidate)
    if voice.startswith("km-") and _offline_khmer_tts_available():
        key = sha256(f"offline-khm\0{OFFLINE_KHMER_TTS_MODEL}\0{text}".encode("utf-8")).hexdigest()
        wav_path = cache / f"{key}.wav"
        if wav_path.is_file() and wav_path.stat().st_size > 0:
            return wav_path
        log(f"Online Khmer voices unavailable for cue #{cue_number}; falling back to offline {OFFLINE_KHMER_TTS_MODEL}.")
        with NamedTemporaryFile(dir=cache, suffix=".wav", delete=False) as handle:
            pending = Path(handle.name)
        try:
            offline_khmer_speak(text, pending)
            if pending.stat().st_size > 0:
                pending.replace(wav_path)
                return wav_path
        except Exception as offline_error:
            log(f"Offline Khmer TTS fallback failed for cue #{cue_number}: {offline_error}")
        finally:
            pending.unlink(missing_ok=True)
    raise last_error


def build_narration(cues, info, voice, temporary, ffmpeg, control, update):
    """Place PCM samples at their cue offsets, including overlapping cues."""
    duration = info.duration
    if duration <= 0 or duration > 24 * 3600:
        raise ValueError("Dubbing requires a known media duration of up to 24 hours.")
    samples = round(duration * SAMPLE_RATE)
    raw, wav = temporary / "timeline.pcm", temporary / "narration.wav"
    demoted_voices = set()
    voice_strikes = {}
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
            cue_voice, cue_rate, cue_pitch = resolve_voice_profile(voice, getattr(cue, "speaker", ""))
            mp3 = speech_clip(cue.khmer, cue_voice, temporary, control, ffmpeg.log, index + 1,
                              rate=cue_rate, pitch=cue_pitch, demoted_voices=demoted_voices, voice_strikes=voice_strikes)
            clip = temporary / "cue.wav"
            control.checkpoint()
            decode = ["-loglevel", "error", "-i", str(mp3), "-ac", "1", "-ar", str(SAMPLE_RATE), "-c:a", "pcm_s16le"]
            ffmpeg.run([*decode, str(clip)])
            with wave.open(str(clip), "rb") as source:
                length = source.getnframes()
            if length > available:
                ffmpeg.run([*decode, "-af", f"atempo={min(length / available, 1.55):.6f}", str(clip)])
            with wave.open(str(clip), "rb") as source:
                speech = array("h", source.readframes(available))
            if original_too_long := length > available * 1.55:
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

