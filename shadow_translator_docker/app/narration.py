"""Generate and align translated speech for the exported MP4."""
from array import array
import asyncio
from functools import lru_cache
from hashlib import sha256
import os
import re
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


MALE_VOICES = ("Piseth", "Guy", "Yunxi", "Niwat", "NamMinh", "Keita", "InJoon", "Henri", "Alvaro")


def _is_male(voice):
    return any(name in voice for name in MALE_VOICES)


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
        return next((v for v in voices if _is_male(v)), voices[0]), rate, pitch
    if slot == "female" and voices:
        return next((v for v in voices if not _is_male(v)), voices[0]), rate, pitch
    return default_voice, rate, pitch


def _offline_mode():
    return os.getenv("SHADOW_OFFLINE_KHMER_TTS", "1").strip().lower()


def _offline_khmer_tts_available():
    if _offline_mode() not in {"1", "true", "yes", "on", "only"}:
        return False
    try:
        import torch  # noqa: F401
        from transformers import AutoTokenizer, VitsModel  # noqa: F401
    except ImportError:
        return False
    return True


@lru_cache(maxsize=1)
def _khmer_model(model_name):
    from transformers import AutoTokenizer, VitsModel

    return (AutoTokenizer.from_pretrained(model_name, local_files_only=True),
            VitsModel.from_pretrained(model_name, local_files_only=True))


def offline_khmer_speak(text, path):
    """Reuse the local model across all cues in this worker."""
    import torch

    tokenizer, model = _khmer_model(OFFLINE_KHMER_TTS_MODEL)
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
        log(f"Using cached voice clips · cue #{cue_number}")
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
    offline_only = voice.startswith("km-") and _offline_mode() == "only"
    if offline_only:
        candidates = ()
        control.checkpoint()
    last_error = VoiceoverUnavailable("Offline Khmer speech is unavailable.")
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
    if voice.startswith("km-") and _offline_mode() in {"1", "true", "yes", "on", "only"}:
        key = sha256(f"offline-khm\0{OFFLINE_KHMER_TTS_MODEL}\0{text}".encode("utf-8")).hexdigest()
        wav_path = cache / f"{key}.wav"
        if wav_path.is_file() and wav_path.stat().st_size > 0:
            log(f"Using cached voice clips · cue #{cue_number}")
            return wav_path
        if not _offline_khmer_tts_available():
            raise last_error
        if not offline_only:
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


def trim_quiet_edges(samples, rate):
    """Remove synthesis padding while retaining 30 ms before and 60 ms after speech."""
    peak = max(map(abs, samples), default=0)
    if not peak:
        return array("h")
    threshold = peak * 0.005
    first = next(i for i, value in enumerate(samples) if abs(value) > threshold)
    tail = next(i for i, value in enumerate(reversed(samples)) if abs(value) > threshold)
    return samples[max(0, first - round(rate * .03)):len(samples) - max(0, tail - round(rate * .06))]


def polish_clip(samples, rate=SAMPLE_RATE, target_rms=0.09):
    """Even out loudness between cues and add short fades so joins never click."""
    if not len(samples):
        return samples
    rms = (sum(v * v for v in samples) / len(samples)) ** 0.5 / 32768
    peak = max(map(abs, samples)) / 32768
    if rms <= 0 or peak <= 0:
        return samples
    gain = min(max(target_rms / rms, 0.5), 3.0, 0.92 / peak)
    fade_in, fade_out = min(len(samples) // 2, round(rate * .008)), min(len(samples) // 2, round(rate * .03))
    out = array("h", (max(-32768, min(32767, round(v * gain))) for v in samples))
    for i in range(fade_in):
        out[i] = round(out[i] * i / fade_in)
    for i in range(fade_out):
        out[len(out) - 1 - i] = round(out[len(out) - 1 - i] * i / fade_out)
    return out


def speakable(text):
    """Drop symbols, stage directions and music marks that a voice would read aloud."""
    text = re.sub(r"[\(\[（【][^)\]）】]{0,40}[\)\]）】]", " ", text)
    text = re.sub(r"[♪♫♬★☆■□◆◇●○※→←↑↓…~～#*_=|<>{}\\]+", " ", text)
    return " ".join(text.split())


CLAUSE_END = re.compile(r"(?<=[។៕?!？！.。,，;；:：])\s*")


def split_clauses(text, minimum=8):
    """Split into breath-sized phrases; tiny fragments are merged so speech never stutters."""
    clauses = []
    for part in CLAUSE_END.split(text):
        part = part.strip()
        if not part:
            continue
        if clauses and (len(part) < minimum or len(clauses[-1]) < minimum):
            clauses[-1] += " " + part
        else:
            clauses.append(part)
    return clauses or [text]


def _percent(value):
    return int(value.replace("%", "").replace("+", "") or 0)


def _hertz(value):
    return int(value.replace("Hz", "").replace("+", "") or 0)


def clause_prosody(clause, rate, pitch):
    """Questions lift, exclamations push, statements settle: the cues a listener hears as human."""
    end = clause.rstrip()[-1:]
    d_rate, d_pitch = 0, 0
    if end in "?？":
        d_rate, d_pitch = -2, 7
    elif end in "!！":
        d_rate, d_pitch = 5, 9
    elif end in "។៕.。":
        d_rate, d_pitch = -2, -3
    return f"{_percent(rate) + d_rate:+d}%", f"{_hertz(pitch) + d_pitch:+d}Hz"


def pause_after(clause, rate=SAMPLE_RATE):
    end = clause.rstrip()[-1:]
    seconds = .30 if end in "។៕.。?？!！" else .16 if end in ",，;；:：" else 0
    return array("h", bytes(round(rate * seconds) * 2))


MASTER_CHAIN = ("highpass=f=75,acompressor=threshold=0.125:ratio=2.5:attack=8:release=140:makeup=1.6,"
                "equalizer=f=3200:t=q:w=1.2:g=1.8,equalizer=f=9000:t=q:w=1:g=-2,"
                "aecho=0.85:0.9:28|60:0.10|0.05,loudnorm=I=-17:TP=-2:LRA=7")


def master_narration(wav, temporary, ffmpeg, expected_frames):
    """Studio-style finishing: rumble filter, gentle compression, presence, faint room, even loudness."""
    mastered = temporary / "narration-mastered.wav"
    try:
        ffmpeg.run(["-loglevel", "error", "-i", str(wav), "-af", MASTER_CHAIN,
                    "-ar", str(SAMPLE_RATE), "-ac", "1", "-c:a", "pcm_s16le", str(mastered)])
        with wave.open(str(mastered), "rb") as handle:
            if abs(handle.getnframes() - expected_frames) <= SAMPLE_RATE * 0.2:
                return mastered
    except Exception as error:  # an enhancement; the plain narration is still correct
        ffmpeg.log(f"Narration mastering skipped: {error}")
    return wav


def stretch(pcm, speed, temporary, ffmpeg):
    source, target = temporary / "stretch-in.wav", temporary / "stretch-out.wav"
    with wave.open(str(source), "wb") as handle:
        handle.setparams((1, 2, SAMPLE_RATE, len(pcm), "NONE", "not compressed"))
        handle.writeframes(pcm.tobytes())
    ffmpeg.run(["-loglevel", "error", "-i", str(source), "-af", f"atempo={speed:.6f}", str(target)])
    with wave.open(str(target), "rb") as handle:
        return array("h", handle.readframes(handle.getnframes()))


def fit_limit(cues, index, samples):
    """Slot length plus the silent gap that follows, so natural speech may finish instead of being rushed."""
    cue = cues[index]
    start = round(cue.start * SAMPLE_RATE / 1000)
    slot = round((cue.end - cue.start) * SAMPLE_RATE / 1000)
    following = round(cues[index + 1].start * SAMPLE_RATE / 1000) if index + 1 < len(cues) else samples
    gap = max(0, following - start - round(SAMPLE_RATE * .06))
    return max(1, min(samples - start, max(slot, min(gap, slot + round(SAMPLE_RATE * 1.5)))))


def offline_samples(path):
    """Decode the mono PCM WAV produced by MMS without starting a process per cue."""
    import av

    with av.open(str(path)) as media:
        resampler = av.AudioResampler(format="s16", layout="mono", rate=SAMPLE_RATE)
        samples = array("h")
        for frame in media.decode(audio=0):
            for converted in resampler.resample(frame):
                samples.frombytes(bytes(converted.planes[0])[:converted.samples * 2])
        for converted in resampler.resample(None):
            samples.frombytes(bytes(converted.planes[0])[:converted.samples * 2])
        return trim_quiet_edges(samples, SAMPLE_RATE)


def build_narration(cues, info, voice, temporary, ffmpeg, control, update, *, shorten=None, sync=lambda *_: None, speakers=None, master=True):
    """Place PCM samples at their cue offsets, including overlapping cues."""
    duration = info.duration
    if duration <= 0 or duration > 24 * 3600:
        raise ValueError("Dubbing requires a known media duration of up to 24 hours.")
    samples = round(duration * SAMPLE_RATE)
    raw, wav = temporary / "timeline.pcm", temporary / "narration.wav"
    demoted_voices = set()
    voice_strikes = {}
    clips = []
    with raw.open("w+b") as timeline:
        timeline.truncate(samples * 2)
        for index, cue in enumerate(cues):
            control.checkpoint()
            start = round(cue.start * SAMPLE_RATE / 1000)
            available = fit_limit(cues, index, samples) if start < samples else 0
            if not speakable(cue.khmer) or available < 1:
                update((index + 1) / len(cues))
                continue
            role = getattr(cue, "speaker", "") or (speakers[index] if speakers and index < len(speakers) else "")
            cue_voice, cue_rate, cue_pitch = resolve_voice_profile(voice, role)
            clip = temporary / "cue.wav"
            text = speakable(cue.khmer)
            speech = None
            for attempt in range(2):
                pieces = []
                for clause in split_clauses(text):
                    c_rate, c_pitch = clause_prosody(clause, cue_rate, cue_pitch)
                    audio = speech_clip(clause, cue_voice, temporary, control, ffmpeg.log, index + 1,
                                        rate=c_rate, pitch=c_pitch, demoted_voices=demoted_voices,
                                        voice_strikes=voice_strikes)
                    control.checkpoint()
                    decode = ["-loglevel", "error", "-i", str(audio), "-ac", "1", "-ar", str(SAMPLE_RATE), "-c:a", "pcm_s16le"]
                    if audio.suffix == ".wav":
                        part = offline_samples(audio)
                    else:
                        ffmpeg.run([*decode, str(clip)])
                        with wave.open(str(clip), "rb") as source:
                            part = trim_quiet_edges(array("h", source.readframes(source.getnframes())), SAMPLE_RATE)
                    pieces.append((part, clause))
                pcm = array("h")
                for number, (part, clause) in enumerate(pieces):
                    pcm.extend(part)
                    if number + 1 < len(pieces):
                        pcm.extend(pause_after(clause))
                length = len(pcm)
                if available < length <= available * 1.3:
                    pcm = stretch(pcm, min(1.3, length / available * 1.03), temporary, ffmpeg)
                elif (attempt or shorten is None) and available < length <= available * 1.7:
                    # Last resort: faster speech is better than a silent gap.
                    pcm = stretch(pcm, min(1.7, length / available * 1.03), temporary, ffmpeg)
                    ffmpeg.log(f"Narration cue #{index + 1} was sped up to fit its slot.")
                if 0 < len(pcm) <= available:
                    speech = polish_clip(pcm)
                    break
                if attempt or shorten is None or not length:
                    break
                try:
                    text = shorten(text, max(1, int(len(text) * available / length * 1.15)))
                except (OSError, ValueError, RuntimeError, KeyError, TypeError):
                    break
                if not text:
                    break
            if speech is None:
                ffmpeg.log(f"Narration cue #{index + 1} could not fit without clipping. Left this time slot silent.")
            else:
                segment = temporary / f"voice-{index}.pcm"
                segment.write_bytes(speech.tobytes())
                clips.append((start, segment))
            update((index + 1) / len(cues))
        if not clips:
            raise VoiceoverUnavailable("No translated speech fit the subtitle slots.")
        sync(0, len(clips))
        for number, (start, segment) in enumerate(clips, 1):
            control.checkpoint()
            speech = array("h", segment.read_bytes())
            timeline.seek(start * 2)
            background = array("h", timeline.read(len(speech) * 2))
            mixed = array("h", (max(-32768, min(32767, a + b)) for a, b in zip(speech, background)))
            timeline.seek(start * 2)
            timeline.write(mixed.tobytes())
            sync(number, len(clips))
        timeline.seek(0)
        with wave.open(str(wav), "wb") as output:
            output.setparams((1, 2, SAMPLE_RATE, samples, "NONE", "not compressed"))
            while block := timeline.read(1024 * 1024):
                control.checkpoint()
                output.writeframesraw(block)
    return master_narration(wav, temporary, ffmpeg, samples) if master else wav

