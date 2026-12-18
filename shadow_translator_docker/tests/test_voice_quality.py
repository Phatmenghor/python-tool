import math
import struct
import wave
from array import array
from types import SimpleNamespace

import pytest

from app.media_pipeline import hard_sub_command
from app.narration import SAMPLE_RATE, fit_limit, polish_clip, resolve_voice_profile, speakable
from app.speaker_voice import classify, detect_speakers
from app.translator_engine import OllamaTranslator


def cue(start, end):
    return SimpleNamespace(start=start, end=end, khmer="x", speaker="")


def test_speakable_removes_stage_directions_and_music_marks():
    assert speakable("♪ សួស្តី (សើច) ពិភពលោក ♪") == "សួស្តី ពិភពលោក"
    assert speakable("（笑）") == ""


def test_polish_levels_quiet_clip_and_fades_edges():
    quiet = array("h", [round(800 * math.sin(i / 7)) for i in range(SAMPLE_RATE)])
    out = polish_clip(quiet)
    assert max(map(abs, out)) > max(map(abs, quiet)) * 2
    assert out[0] == 0 and abs(out[-1]) < 50 and len(out) == len(quiet)


def test_fit_limit_lets_speech_use_following_gap_but_never_next_cue():
    total = 20 * SAMPLE_RATE
    cues = [cue(0, 2000), cue(3000, 5000), cue(5100, 6000)]
    assert fit_limit(cues, 0, total) == pytest.approx(3 * SAMPLE_RATE - round(SAMPLE_RATE * .06), abs=2)
    assert fit_limit(cues, 1, total) == 48960  # ends 60 ms before the next cue
    assert fit_limit([cue(0, 1000)], 0, total) == round(2.5 * SAMPLE_RATE)


def test_gender_voices_are_picked_per_language():
    assert resolve_voice_profile("km-KH-SreymomNeural", "male")[0] == "km-KH-PisethNeural"
    assert resolve_voice_profile("ja-JP-KeitaNeural", "female")[0] == "ja-JP-NanamiNeural"
    assert resolve_voice_profile("th-TH-PremwadeeNeural", "male")[0] == "th-TH-NiwatNeural"


def tone_wav(path, hz, seconds=1.5, rate=16000):
    # Harmonic-rich tone resembling voiced speech.
    frames = array("h", (round(9000 * sum(math.sin(2 * math.pi * hz * h * i / rate) / h for h in (1, 2, 3)))
                         for i in range(int(rate * seconds))))
    with wave.open(str(path), "wb") as out:
        out.setparams((1, 2, rate, len(frames), "NONE", "not compressed"))
        out.writeframes(frames.tobytes())


def test_pitch_detection_separates_male_and_female(tmp_path):
    pytest.importorskip("numpy")
    low, high = tmp_path / "low.wav", tmp_path / "high.wav"
    tone_wav(low, 110)
    tone_wav(high, 210)
    assert detect_speakers(low, [cue(0, 1400)]) == ["male"]
    assert detect_speakers(high, [cue(0, 1400)]) == ["female"]
    assert classify(None) == "" and classify(320) == "child"


def test_original_audio_is_ducked_under_narration():
    command = hard_sub_command("in.mp4", "s.ass", "o.mp4", narration="n.wav", mix_original=True)
    graph = command[command.index("-filter_complex") + 1]
    assert "sidechaincompress" in graph and "alimiter" in graph


def test_dubbing_prompt_carries_a_speaking_budget(monkeypatch):
    seen = {}
    monkeypatch.setattr("app.translator_engine.ollama_request",
                        lambda path, payload=None: seen.update(prompt=payload["messages"][0]["content"])
                        or {"message": {"content": "សួស្តី"}})
    OllamaTranslator("qwen3:8b", source="zh", target="km").translate_cue("你好", duration_ms=2000)
    assert "spoken aloud" in seen["prompt"] and "about 31 characters" in seen["prompt"]
    OllamaTranslator("qwen3:8b", source="zh", target="km").translate_cue("你好")
    assert "spoken aloud" not in seen["prompt"]


def test_clauses_split_on_punctuation_and_merge_tiny_fragments():
    from app.narration import split_clauses
    assert split_clauses("សួស្តីអ្នកទាំងអស់គ្នា។ តើអ្នកសុខសប្បាយជាទេ?") == ["សួស្តីអ្នកទាំងអស់គ្នា។", "តើអ្នកសុខសប្បាយជាទេ?"]
    assert split_clauses("ហ្នឹង។ ចា") == ["ហ្នឹង។ ចា"]
    assert split_clauses("no punctuation") == ["no punctuation"]


def test_questions_lift_pitch_and_exclamations_speed_up():
    from app.narration import clause_prosody, pause_after
    assert clause_prosody("តើអ្នកមកពីណា?", "+0%", "+0Hz") == ("-2%", "+7Hz")
    assert clause_prosody("ដើរទៅ!", "+5%", "+10Hz") == ("+10%", "+19Hz")
    assert clause_prosody("ខ្ញុំទៅផ្ទះ។", "+0%", "+0Hz")[1] == "-3Hz"
    assert len(pause_after("ល។")) > len(pause_after("ល,")) > len(pause_after("ល"))


def test_mastering_falls_back_to_plain_narration_when_ffmpeg_fails(tmp_path):
    from unittest.mock import Mock
    from app.narration import master_narration
    ffmpeg = Mock()
    ffmpeg.run.side_effect = RuntimeError("boom")
    wav = tmp_path / "n.wav"
    assert master_narration(wav, tmp_path, ffmpeg, 100) == wav
    ffmpeg.log.assert_called_once()
