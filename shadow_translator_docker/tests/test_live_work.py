import json
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from app.config import Settings
from app.media_pipeline import Control, Pipeline, MediaInfo
from app.narration import speech_clip
from app.srt_utils import Cue
from app.translator_engine import subtitle_warnings
from app.work_estimate import Estimate


def test_estimate_requires_evidence_and_excludes_pauses(tmp_path):
    now = [0]
    path = tmp_path / "rates.json"
    estimate = Estimate(path, lambda: now[0])
    estimate.plan = {"voice": 100, "render": 600}
    assert estimate.observe("voice", 0, 100) == 0
    now[0] = 10
    assert estimate.observe("voice", 4, 100) == 0
    estimate.rates["render"] = 0.1
    now[0] = 60
    estimate.paused = 40
    assert estimate.observe("voice", 10, 100) == 7
    now[0] = 61
    assert estimate.observe("voice", 11, 100) >= 7
    assert estimate.observe("unknown", 0, -1) < 100
    estimate.save()
    assert Estimate(path).rates["render"] == 0.1


def test_cached_review_does_not_charge_transcription_or_translation(tmp_path):
    events, logs = [], []
    pipe = Pipeline(Settings(dubbing=True, source_language="zh"), Control(),
                    lambda *v: events.append(v), logs.append)
    pipe.ffmpeg = Mock()
    pipe.ffmpeg.probe.return_value = MediaInfo(10, True, True)
    pipe.ffmpeg.run.side_effect = lambda args, **kw: Path(args[-1]).write_bytes(b"mp4")
    source = tmp_path / "film.webm"
    source.touch()
    with patch("app.media_pipeline.build_narration", return_value=tmp_path / "track.wav"):
        pipe.run(source, tmp_path / "output", [Cue(0, 900, "你好", "សួស្តី")])
    assert "Using cached transcription" in logs and "Using saved translation" in logs
    assert ("Synthesizing Voice", 0) in events
    assert events[-1][0] == "Saving Files"
    assert all(a[1] <= b[1] < 100 for a, b in zip(events, events[1:]))


def test_bad_export_cannot_replace_existing_video(tmp_path):
    source = tmp_path / "film.webm"
    source.touch()
    original = tmp_path / "output.hard-km.mp4"
    original.write_bytes(b"original")
    pipe = Pipeline(Settings(), Control(), lambda *_: None, lambda *_: None)
    pipe.ffmpeg = Mock()
    pipe.ffmpeg.probe.side_effect = [MediaInfo(10, True, True), MediaInfo(1, False, True)]
    pipe.ffmpeg.run.side_effect = lambda args, **kw: Path(args[-1]).write_bytes(b"truncated")
    with pytest.raises(ValueError, match="validation"):
        pipe.run(source, tmp_path / "output", [Cue(0, 900, "你好", "សួស្តី")])
    assert original.read_bytes() == b"original"


def test_offline_only_never_contacts_edge_and_reports_hit(tmp_path, monkeypatch):
    monkeypatch.setenv("SHADOW_OFFLINE_KHMER_TTS", "only")
    monkeypatch.setenv("SHADOW_NARRATION_CACHE", str(tmp_path))
    logs = []
    with patch("app.narration.speak") as edge, patch("app.narration._offline_khmer_tts_available", return_value=True), \
            patch("app.narration.offline_khmer_speak", side_effect=lambda _, p: p.write_bytes(b"wav")) as offline:
        for i in (1, 2):
            speech_clip("តោះ", "km-KH-PisethNeural", tmp_path, Control(), logs.append, i)
        edge.assert_not_called()
        assert offline.call_count == 1
        assert "Using cached voice clips" in logs[-1]


@pytest.mark.parametrize("result", ["", "អាយុ ១០០ឆ្នាំ", "ខ្ញុំសorry"])
def test_observed_khmer_errors_are_flagged(result):
    assert subtitle_warnings("老先生", result, "km")


def test_padding_does_not_force_a_rewrite_and_silence_is_not_speech():
    from array import array
    from app.narration import trim_quiet_edges
    silence = array("h", [0] * 1000)
    core = array("h", [100, -200] * 500)
    result = trim_quiet_edges(silence + core + silence, 1000)
    assert len(result) == 1090
    assert result[30:-60] == core
    assert not trim_quiet_edges(silence, 1000)


def test_voice_cache_hit_does_not_load_model(tmp_path, monkeypatch):
    from hashlib import sha256
    from app.narration import OFFLINE_KHMER_TTS_MODEL
    monkeypatch.setenv("SHADOW_OFFLINE_KHMER_TTS", "only")
    monkeypatch.setenv("SHADOW_NARRATION_CACHE", str(tmp_path))
    key = sha256(f"offline-khm\0{OFFLINE_KHMER_TTS_MODEL}\0តោះ".encode()).hexdigest()
    path = tmp_path / f"{key}.wav"
    path.write_bytes(b"cached")
    with patch("app.narration._offline_khmer_tts_available") as probe:
        assert speech_clip("តោះ", "km-KH-PisethNeural", tmp_path, Control(), print, 1) == path
        probe.assert_not_called()


def test_ducking_preserves_ambient_audio_only_when_requested():
    from app.media_pipeline import hard_sub_command
    args = (Path("film.webm"), Path("file.ass"), Path("out.mp4"))
    mixed = hard_sub_command(*args, narration=Path("speech.wav"), mix_original=True)
    assert "[mix]" in mixed and "sidechaincompress" in mixed[mixed.index("-filter_complex") + 1]
    assert "-filter_complex" not in hard_sub_command(*args, narration=Path("speech.wav"))
    assert "-filter_complex" not in hard_sub_command(*args, mix_original=True)


def test_omitted_key_term_gets_bounded_contextual_retry():
    from app.translator_engine import OllamaTranslator
    replies = [{"message": {"content": line}} for line in ("ខ្ញុំជាមនុស្ស។", "ខ្ញុំជាចចក។")]
    with patch("app.translator_engine.ollama_request", side_effect=replies) as ask:
        answer = OllamaTranslator("qwen3:8b", source="zh", target="km").translate_cue("我是狼", before=("你好",))
    assert answer == "ខ្ញុំជាចចក។"
    assert ask.call_count == 2
    assert "ចចក" in ask.call_args.args[1]["messages"][0]["content"]
