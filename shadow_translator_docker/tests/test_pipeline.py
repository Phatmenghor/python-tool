from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from app.config import Settings, VARIANTS
from app.media_pipeline import Control, MediaInfo, Pipeline
from app.srt_utils import Cue, load_project


def pipeline(settings, whisper, logs):
    worker = Pipeline(settings, Control(), lambda *_: None, logs.append, whisper)
    worker.ffmpeg = Mock(ffmpeg=None)
    worker.ffmpeg.probe.return_value = MediaInfo(2, True, True)
    return worker


def test_checkpoint_resumes_auto_as_chinese_and_reuses_whisper_after_variant_change(tmp_path):
    source = tmp_path / "clip.mp4"
    source.touch()
    base = tmp_path / "out" / "clip.mp4"
    settings = Settings(source_language="auto", hard=False, llm_model="qwen3:8b")
    whisper = Mock()
    whisper.transcribe.return_value = ([Cue(0, 1000, "你好"), Cue(1000, 2000, "再见")],
                                       [{"start": 0, "end": 400, "text": "你"}])
    logs = []
    provider = Mock()
    provider.translate.side_effect = ["old", RuntimeError("simulated failure")]
    with patch("app.media_pipeline.create_translator", return_value=provider):
        with pytest.raises(RuntimeError, match="simulated failure"):
            pipeline(settings, whisper, logs).run(source, base)
        provider.translate.reset_mock(side_effect=True)
        provider.translate.return_value = "អ្នក មាន អារម្មណ៍ ថា " * 4
        chinese = replace(settings, source_language="zh")
        result = pipeline(chinese, whisper, logs).run(source, base)
        assert provider.translate.call_count == 2
        assert all("អ្នក" in cue.khmer for cue in load_project(result.review, source))
        provider.translate.reset_mock()
        pipeline(replace(chinese, variant=VARIANTS[1]), whisper, logs).run(source, base)
        assert provider.translate.call_count == 2
    whisper.transcribe.assert_called_once()
    assert any("Reusing saved Whisper transcript (auto" in text for text in logs)
    assert any("unusually long" in text for text in logs)
    assert any("possible repeated phrase" in text for text in logs)


def test_video_exports_and_subtitle_rerender_skip_engines(tmp_path):
    source = tmp_path / "clip.mp4"
    source.touch()
    settings = Settings(source_language="zh", hard=True, soft=True, chinese=True)
    whisper = Mock()
    worker = pipeline(settings, whisper, [])
    worker.ffmpeg.run.side_effect = lambda args, **kwargs: Path(args[-1]).write_bytes(b"mock MP4")
    updated = Cue(0, 1000, "你好", "សួស្តី")
    with patch("app.media_pipeline.create_translator") as translator:
        result = worker.run(source, tmp_path / "clip", edited=[updated])
    translator.assert_not_called()
    whisper.transcribe.assert_not_called()
    assert load_project(result.review, source) == [updated]
    assert {path.name for path in result.files} == {
        "clip.zh.srt", "clip.km.srt", "clip.zh-km.srt", "clip.hard-km.mp4", "clip.soft-km.mp4",
    }
    commands = [call.args[0] for call in worker.ffmpeg.run.call_args_list]
    assert any("shaping=complex" in arg for arg in commands[0])
    assert "libx264" in commands[0] and "mov_text" in commands[1]


@pytest.mark.parametrize(("name", "extension"), [("clip.WEBM", ".hard-km.mp4"), ("lesson.srt", ".km.srt")])
def test_native_worker_exports_one_file_per_input(tmp_path, name, extension):
    from app.desktop_worker import desktop_settings

    source = tmp_path / name
    source.touch()
    settings = desktop_settings(source.name, {"hard": False, "khmer": True, "bilingual": True, "soft": True}, {})
    worker = pipeline(settings, Mock(), [])
    worker.ffmpeg.run.side_effect = lambda args, **kwargs: Path(args[-1]).write_bytes(b"mock MP4")
    result = worker.run(source, tmp_path / "export", edited=[Cue(0, 500, "你好", "សួស្តី")])
    assert [path.name for path in result.files] == [f"export{extension}"]


def test_khmer_video_has_one_mp4_with_burned_text_and_dubbed_audio(tmp_path):
    from app.desktop_worker import desktop_settings

    source = tmp_path / "movie.webm"
    source.touch()
    settings = desktop_settings(source.name, {"dubbing": True, "target_language": "km"}, {})
    worker = pipeline(settings, Mock(), [])
    font_styles = []

    def render(args, **kwargs):
        font_styles.append((kwargs["cwd"] / "captions.ass").read_text(encoding="utf-8"))
        Path(args[-1]).write_bytes(b"mock MP4")

    worker.ffmpeg.run.side_effect = render
    narration = tmp_path / "narration.wav"
    with patch("app.media_pipeline.build_narration", return_value=narration) as voice:
        result = worker.run(source, tmp_path / "movie", edited=[Cue(0, 1000, "你好", "សួស្តី")])
    assert voice.call_args.args[2] == "km-KH-PisethNeural"
    assert [path.name for path in result.files] == ["movie.hard-km.mp4"]
    command = worker.ffmpeg.run.call_args.args[0]
    assert "[mix]" in command and "0:a:0?" not in command  # original is kept, ducked under the voice
    assert command[command.index("-b:a") + 1] == "96k"
    assert any("shaping=complex" in part for part in command)
    assert "Noto Sans Khmer,68" in font_styles[0]
    assert "សួស្តី" in font_styles[0]


def test_retranslate_reuses_completed_legacy_review_without_whisper(tmp_path):
    from app.srt_utils import project_path, save_project

    source = tmp_path / "clip.webm"
    source.touch()
    base = tmp_path / "clip"
    path = project_path(base, ("auto", "km"))
    save_project(path, source, [Cue(0, 1000, "你好", "old")])
    whisper = Mock()
    logs = []
    worker = pipeline(Settings(hard=False, llm_model="qwen3:8b"), whisper, logs)
    provider = Mock()
    provider.translate.return_value = "សួស្តី"
    with patch("app.media_pipeline.create_translator", return_value=provider):
        result = worker.run(source, base, retranslate=True)
    whisper.transcribe.assert_not_called()
    provider.translate.assert_called_once_with("你好")
    assert load_project(result.review, source)[0].khmer == "សួស្តី"
    assert "Starting a fresh translation from cue #1." in logs


def test_voiceover_outage_still_exports_the_corrected_video(tmp_path):
    from app.desktop_worker import desktop_settings
    from app.narration import VoiceoverUnavailable

    source = tmp_path / "movie.webm"
    source.touch()
    worker = pipeline(desktop_settings(source.name, {"dubbing": True}, {}), Mock(), [])
    worker.log = Mock()
    worker.ffmpeg.run.side_effect = lambda args, **kwargs: Path(args[-1]).write_bytes(b"mock MP4")
    with patch("app.media_pipeline.build_narration", side_effect=VoiceoverUnavailable("Cue #2 unavailable.")):
        result = worker.run(source, tmp_path / "movie", edited=[Cue(0, 1000, "你好", "សួស្តី")])
    assert [path.name for path in result.files] == ["movie.hard-km.mp4"]
    assert "0:a:0?" in worker.ffmpeg.run.call_args.args[0]
    assert any("Original audio kept" in call.args[0] for call in worker.log.call_args_list)


def test_narration_cache_reuses_audio_after_a_retry(tmp_path, monkeypatch):
    from app.narration import speech_clip

    monkeypatch.setenv("SHADOW_NARRATION_CACHE", str(tmp_path))
    emitted = []
    calls = []

    def speak(text, voice, path):
        calls.append((text, voice))
        if len(calls) == 1:
            raise RuntimeError("connection closed")
        path.write_bytes(b"mock MP3")

    with patch("app.narration.speak", side_effect=speak), patch("app.narration.time.sleep"):
        first = speech_clip("សួស្តី", "km-KH-SreymomNeural", tmp_path, Control(), emitted.append, 2)
        second = speech_clip("សួស្តី", "km-KH-SreymomNeural", tmp_path, Control(), emitted.append, 2)
    assert first == second
    assert len(calls) == 2
    assert "Retrying in 1s" in emitted[0]


def test_resolve_voice_profile_character_presets():
    from app.narration import resolve_voice_profile

    assert resolve_voice_profile("km-KH-SreymomNeural", "") == ("km-KH-SreymomNeural", "+0%", "+0Hz")
    assert resolve_voice_profile("km-KH-SreymomNeural", "old_man") == ("km-KH-PisethNeural", "-8%", "-18Hz")
    assert resolve_voice_profile("km-KH-PisethNeural", "young woman") == ("km-KH-SreymomNeural", "+6%", "+18Hz")
    assert resolve_voice_profile("km-KH-PisethNeural", "child") == ("km-KH-SreymomNeural", "+8%", "+35Hz")


def test_speech_clip_falls_back_to_alternate_voice_then_offline_khmer_tts(tmp_path, monkeypatch):
    from app.narration import speech_clip

    monkeypatch.setenv("SHADOW_NARRATION_CACHE", str(tmp_path))
    logs = []
    edge_voices = []

    def fail_edge(_text, voice, _path):
        edge_voices.append(voice)
        raise RuntimeError("close code 1006")

    def fake_offline(_text, path):
        path.write_bytes(b"RIFFmockwav")

    with patch("app.narration.speak", side_effect=fail_edge), \
         patch("app.narration.time.sleep"), \
         patch("app.narration._offline_khmer_tts_available", return_value=True), \
         patch("app.narration.offline_khmer_speak", side_effect=fake_offline) as offline:
        first = speech_clip("តើឯងចង់ស៊ីពួកយើងមែនទេ?", "km-KH-SreymomNeural", tmp_path, Control(), logs.append, 2)
        second = speech_clip("តើឯងចង់ស៊ីពួកយើងមែនទេ?", "km-KH-SreymomNeural", tmp_path, Control(), logs.append, 2)

    assert first == second and first.suffix == ".wav"
    assert "km-KH-SreymomNeural" in edge_voices and "km-KH-PisethNeural" in edge_voices
    assert any("falling back to km-KH-PisethNeural" in m for m in logs)
    assert any("falling back to offline" in m for m in logs)
    assert offline.call_count == 1


def test_repairs_only_flagged_cues_in_resumed_translations(tmp_path):
    from app.translator_engine import OllamaTranslator

    source = tmp_path / "clip.srt"
    source.write_text("1\n00:00:00,000 --> 00:00:01,000\n你好\n\n2\n00:00:01,000 --> 00:00:02,000\n再见\n", encoding="utf-8")
    settings = Settings(hard=False, llm_model="qwen3:8b")
    base = tmp_path / "clip"
    initial = Mock()
    initial.translate.side_effect = ["សួស្តី Thai ไทย", "លាហើយ"]
    with patch("app.media_pipeline.create_translator", return_value=initial):
        pipeline(settings, Mock(), []).run(source, base)
    translator = OllamaTranslator("qwen3:8b")
    with patch("app.media_pipeline.create_translator", return_value=translator), patch.object(
        translator, "request_subtitle", return_value="សួស្តី"
    ) as repair:
        result = pipeline(settings, Mock(), []).run(source, base)
    repair.assert_called_once_with("你好", concise=True)
    assert [cue.khmer for cue in load_project(result.review, source)] == ["សួស្តី", "លាហើយ"]


def test_narration_refits_long_speech_and_keeps_cue_boundaries(tmp_path):
    import wave
    from app.narration import SAMPLE_RATE, build_narration

    service = Mock()
    shorten = Mock(return_value="សួស្តី")
    durations = iter((2.0, 1.2, .95))

    def decode(arguments):
        with wave.open(arguments[-1], "wb") as clip:
            clip.setparams((1, 2, SAMPLE_RATE, 0, "NONE", "not compressed"))
            clip.writeframes(b"\x10\x00" * round(SAMPLE_RATE * next(durations)))

    service.run.side_effect = decode
    with patch("app.narration.speech_clip", return_value=tmp_path / "speech.mp3"):
        track = build_narration([Cue(0, 1000, "你好", "សួស្តីអ្នកទាំងអស់គ្នា")], MediaInfo(1, True, True),
                                "km-KH-SreymomNeural", tmp_path, service, Control(), Mock(), shorten=shorten, master=False)
    shorten.assert_called_once()
    speed = next(arg for arg in service.run.call_args.args[0] if arg.startswith("atempo="))
    assert 1.0 < float(speed.split("=")[1]) <= 1.3
    with wave.open(str(track), "rb") as audio:
        assert audio.getnframes() == SAMPLE_RATE  # never longer than the media


def test_media_reports_real_output_time_and_only_finishes_on_success():
    worker = pipeline(Settings(), Mock(), [])
    events = []
    worker.activity = lambda *event: events.append(event)

    def encode(args, **kwargs):
        kwargs["on_progress"](0.25)
        kwargs["on_progress"](1)
        assert all(done < total for _, done, total in events)

    worker.ffmpeg.run.side_effect = encode
    label = "Rendering output 1 of 1"
    with patch("app.media_pipeline.time.monotonic", side_effect=[0, 1, 2, 3]):
        worker.run_media([], 120, "Rendering Video", label)
    assert events == [(label, 0, 120), (label, 30, 120), (label, 119, 120), (label, 120, 120)]
    assert worker.percent == 99


def test_voice_counters_do_not_drop_fast_cached_cues():
    worker = pipeline(Settings(), Mock(), [])
    events = []
    worker.activity = lambda *event: events.append(event)
    with patch("app.media_pipeline.time.monotonic", return_value=1):
        for number in range(116):
            worker.report_work("Generating translated narration", number, 115)
    assert [done for _, done, _ in events] == list(range(116))
