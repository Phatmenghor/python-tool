from array import array
from pathlib import Path, PureWindowsPath
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
import wave

import pytest

from app.config import Settings
from app.media_pipeline import (
    SAMPLE_RATE, Control, MediaInfo, Pipeline, Whisper, build_narration, dub_command, extract_audio_command,
    filter_escape, hard_sub_command, soft_sub_command, speak,
)
from app.srt_utils import Cue, load_project


def flags(command, *names):
    return {name: command[command.index(name) + 1] for name in names}


def test_audio_extraction():
    source = PureWindowsPath(r"C:\Media\原声.mp4")
    command = extract_audio_command(source, Path("speech.wav"))
    assert flags(command, "-i", "-ar", "-ac", "-c:a", "-map") == {
        "-i": str(source), "-ar": "16000", "-ac": "1", "-c:a": "pcm_s16le", "-map": "0:a:0",
    }
    assert "-vn" in command


def unescape_level(string):
    result = []
    characters = iter(string)
    for char in characters:
        result.append(next(characters) if char == "\\" else char)
    return "".join(result)


@pytest.mark.parametrize(("source", "expected"), [
    (PureWindowsPath(r"C:\Users\Test Media\O'Neil [1].ass"), "C:/Users/Test Media/O'Neil [1].ass"),
    (Path("/Users/Test Media/Đara's [1],test;字幕.ass"), "/Users/Test Media/Đara's [1],test;字幕.ass"),
    (Path(r"/Users/Test\Media/字幕.ass"), r"/Users/Test\Media/字幕.ass"),
])
def test_escaped_hard_subtitle_filter(source, expected):
    encoded = filter_escape(source)
    assert unescape_level(unescape_level(encoded)) == expected
    filter_value = flags(hard_sub_command("input.mp4", source, "output.mp4"), "-vf")["-vf"]
    assert filter_value.startswith(f"subtitles=filename={encoded},pad=")
    assert "-c:v" in hard_sub_command("input.mp4", source, "output.mp4")


def test_soft_subtitle_track_language_and_codec():
    args = soft_sub_command("original.mkv", "km.srt", "out.mp4")
    assert flags(args, "-c:s", "-metadata:s:s:0") == {"-c:s": "mov_text", "-metadata:s:s:0": "language=khm"}
    assert "1:s:0" in args


def test_dub_mixes_audio_uses_ducking_and_handles_silent_input():
    args = dub_command("original.mp4", "narration.wav", "dub.mp4", MediaInfo(18.2, True, True))
    graph = flags(args, "-filter_complex")["-filter_complex"]
    assert "asplit=2[key][speech]" in graph
    assert "sidechaincompress=" in graph and "amix=inputs=2" in graph
    assert "0:V:0" in args
    assert flags(args, "-t")["-t"] == "18.200"
    silent = dub_command("silent.mp4", "narration.wav", "dub.mp4", MediaInfo(15, True, False))
    assert "1:a:0" in silent
    assert "-filter_complex" not in silent
    audio = dub_command("voice.wav", "narration.wav", "out.m4a", MediaInfo(15, False, True))
    assert "-c:v" not in audio


def test_tts_client_saves_with_khmer_voice(tmp_path):
    factory = MagicMock()
    call = factory.return_value

    async def save(path):
        Path(path).write_bytes(b"fake audio")

    call.save = save
    with patch.dict(sys.modules, {"edge_tts": SimpleNamespace(Communicate=factory)}):
        out = tmp_path / "voice.mp3"
        speak("សួស្តី", "km-KH-PisethNeural", out)
    assert out.read_bytes() == b"fake audio"
    assert factory.call_args.args == ("សួស្តី", "km-KH-PisethNeural")


def test_narration_places_audio_on_cue_and_pads_silence(tmp_path):
    ffmpeg = MagicMock()

    def run(args, **_kwargs):
        with wave.open(args[-1], "wb") as clip:
            clip.setparams((1, 2, SAMPLE_RATE, 240, "NONE", "not compressed"))
            clip.writeframes(array("h", [1000] * 240).tobytes())

    ffmpeg.run.side_effect = run
    with patch("app.media_pipeline.speak") as tts:
        narration = build_narration([Cue(500, 700, "你", "អ្នក")], MediaInfo(1, True, True),
                                    "km-KH-SreymomNeural", tmp_path, ffmpeg, Control(), lambda _: None)
    with wave.open(str(narration), "rb") as output:
        assert output.getnframes() == SAMPLE_RATE
        frames = array("h", output.readframes(SAMPLE_RATE))
    assert frames[11_999] == frames[12_240] == 0
    assert frames[12_000:12_240] == array("h", [1000] * 240)
    tts.assert_called_once()


def test_narration_retries_with_backoff_and_falls_back_to_alternate_voice(tmp_path):
    ffmpeg = MagicMock()

    def run(args, **_kwargs):
        with wave.open(args[-1], "wb") as clip:
            clip.setparams((1, 2, SAMPLE_RATE, 240, "NONE", "not compressed"))
            clip.writeframes(array("h", [500] * 240).tobytes())

    ffmpeg.run.side_effect = run
    calls = []
    sleeps = []

    def fake_speak(text, voice, _path):
        calls.append((text, voice))
        if voice == "km-KH-SreymomNeural":
            raise RuntimeError("close code 1006, received: turn.start, response")

    with patch("app.media_pipeline.speak", side_effect=fake_speak):
        build_narration(
            [Cue(0, 500, "你", "តើឯងចង់ស៊ីពួកយើងមែនទេ?"), Cue(500, 1000, "好", "លោកតា!")],
            MediaInfo(2, True, True),
            "km-KH-SreymomNeural",
            tmp_path,
            ffmpeg,
            Control(),
            lambda _: None,
            alternate_voices=("km-KH-SreymomNeural", "km-KH-PisethNeural"),
            sleeper=sleeps.append,
        )
    assert calls == [
        ("តើឯងចង់ស៊ីពួកយើងមែនទេ?", "km-KH-SreymomNeural"),
        ("តើឯងចង់ស៊ីពួកយើងមែនទេ?", "km-KH-SreymomNeural"),
        ("តើឯងចង់ស៊ីពួកយើងមែនទេ?", "km-KH-PisethNeural"),
        ("លោកតា!", "km-KH-SreymomNeural"),
        ("លោកតា!", "km-KH-SreymomNeural"),
        ("លោកតា!", "km-KH-PisethNeural"),
    ]
    assert round(sum(sleeps), 2) == 4.30
    logs = [entry.args[0] for entry in ffmpeg.log.call_args_list]
    assert any("falling back to km-KH-PisethNeural" in msg for msg in logs)


def test_narration_raises_when_all_voices_fail(tmp_path):
    ffmpeg = MagicMock()
    with patch("app.media_pipeline.speak", side_effect=RuntimeError("close code 1006")):
        with pytest.raises(RuntimeError, match="close code 1006"):
            build_narration(
                [Cue(0, 500, "你", "តើ")],
                MediaInfo(1, True, True),
                "km-KH-SreymomNeural",
                tmp_path,
                ffmpeg,
                Control(),
                lambda _: None,
                alternate_voices=("km-KH-SreymomNeural", "km-KH-PisethNeural"),
                sleeper=lambda _s: None,
            )


def test_whisper_locks_chinese_word_timing_and_cuda_fallback():
    model = MagicMock()
    seg = SimpleNamespace(start=0.1, end=0.5, text=" 你好 ", words=[SimpleNamespace(start=0.1, end=0.3, word="你")])
    model.transcribe.return_value = iter([seg]), SimpleNamespace(duration=1)
    factory = MagicMock(side_effect=[RuntimeError("CUDA library missing"), model])
    modules = {"faster_whisper": SimpleNamespace(WhisperModel=factory),
               "ctranslate2": SimpleNamespace(get_cuda_device_count=lambda: 1)}
    with patch.dict(sys.modules, modules), patch("app.media_pipeline.decode_waveform", return_value=object()):
        cues, words = Whisper().transcribe(Path("speech.wav"), "base", 1, Control(), lambda _: None, lambda _: None)
    assert [call.kwargs["device"] for call in factory.call_args_list] == ["cuda", "cpu"]
    assert model.transcribe.call_args.kwargs["language"] == "zh"
    assert model.transcribe.call_args.kwargs["word_timestamps"]
    assert cues == [Cue(100, 500, "你好")]
    assert words == [{"start": 100, "end": 300, "text": "你"}]


def test_mocked_video_pipeline_and_edit_render(tmp_path):
    stages = []
    settings = Settings(hard=True, soft=True, chinese=True, dubbing=False)
    whisper = MagicMock()
    whisper.transcribe.return_value = ([Cue(0, 500, "你好")], [])
    pipeline = Pipeline(settings, Control(), lambda *event: stages.append(event), lambda _: None, whisper)
    pipeline.ffmpeg = MagicMock()
    pipeline.ffmpeg.probe.return_value = MediaInfo(1.5, True, True)
    pipeline.ffmpeg.run.side_effect = lambda argv, **_: Path(argv[-1]).write_bytes(b"mock media")
    provider = MagicMock()
    provider.translate.return_value = "សួស្តី"
    source, base = tmp_path / "clip.mp4", tmp_path / "out" / "clip.mp4"
    with patch("app.media_pipeline.create_translator", return_value=provider) as translate:
        result = pipeline.run(source, base)
    assert {p.name for p in result.files} == {"clip.mp4.zh.srt", "clip.mp4.km.srt", "clip.mp4.zh-km.srt",
                                             "clip.mp4.hard-km.mp4", "clip.mp4.soft-km.mp4"}
    assert {stage for stage, _ in stages} == {"Extracting Audio", "Transcribing ZH", "Translating → KM", "Rendering Video",
                                                "Preparing exports", "Validating output", "Saving Files"}
    assert [percent for _, percent in stages] == sorted(percent for _, percent in stages)
    translate.assert_called_once()
    with patch("app.media_pipeline.create_translator") as translate:
        result = pipeline.run(source, base, edited=[Cue(0, 500, "你好", "ជំរាបសួរ")])
    translate.assert_not_called()
    whisper.transcribe.assert_called_once()
    assert load_project(result.review, source)[0].khmer == "ជំរាបសួរ"


def test_subtitle_only_pipeline_cannot_invoke_media_tools(tmp_path):
    source = tmp_path / "captions.srt"
    source.write_text("1\n00:00:00,000 --> 00:00:00,800\n你好\n", encoding="utf-8")
    pipeline = Pipeline(Settings(dubbing=True), Control(), lambda *_: None, lambda _: None)
    pipeline.ffmpeg = MagicMock()
    provider = MagicMock()
    provider.translate.return_value = "សួស្តី"
    with patch("app.media_pipeline.create_translator", return_value=provider):
        result = pipeline.run(source, tmp_path / "out" / "captions.srt")
    assert len(result.files) == 2
    assert "សួស្តី" in result.files[0].read_text(encoding="utf-8")
    pipeline.ffmpeg.probe.assert_not_called()
    pipeline.ffmpeg.run.assert_not_called()


def test_ffprobe_and_subprocess_progress_are_mocked(tmp_path):
    from subprocess import CompletedProcess
    from app.media_pipeline import FFmpeg

    probe = CompletedProcess([], 0, '{"format":{"duration":"5.0"},"streams":'
                                     '[{"codec_type":"video","disposition":{"attached_pic":1}},'
                                     '{"codec_type":"audio","duration":"4.5"}]}', "")
    process = MagicMock()
    process.__enter__.return_value = process
    process.stdout = iter(["Input source\n", "out_time_us=2500000\n", "progress=end\n"])
    process.wait.return_value = 0
    process.poll.return_value = 0
    logs, progress = [], []
    with patch("app.media_pipeline.shutil.which", lambda name: name), \
            patch("app.media_pipeline.subprocess.run", return_value=probe) as run, \
            patch("app.media_pipeline.subprocess.Popen", return_value=process) as popen:
        ffmpeg = FFmpeg(Control(), logs.append)
        assert ffmpeg.probe(tmp_path / "covered.m4a") == MediaInfo(5.0, False, True)
        ffmpeg.run(["-i", "source", "output"], duration=5, on_progress=progress.append)
    assert run.call_args.args[0][0] == "ffprobe"
    assert popen.call_args.args[0][0] == "ffmpeg"
    assert progress == [0.5]
    assert logs == ["Input source"]


def test_selected_language_controls_subtitle_metadata_and_exports(tmp_path):
    from app.config import Settings
    from app.media_pipeline import Pipeline
    from app.srt_utils import project_path

    args = soft_sub_command("original.mkv", "en.srt", "out.mp4", "en")
    assert "language=eng" in args and "title=English" in args
    source = tmp_path / "lesson.srt"
    source.write_text("1\n00:00:00,000 --> 00:00:01,000\n你好\n", encoding="utf-8")
    base = tmp_path / "lesson"
    settings = Settings(source_language="zh", target_language="en", hard=False)
    translator = MagicMock()
    translator.translate.return_value = "Hello"
    with patch("app.media_pipeline.create_translator", return_value=translator):
        result = Pipeline(settings, Control(), lambda *_: None, lambda *_: None).run(source, base)
    assert result.review == project_path(base, ("zh", "en"))
    assert {path.name for path in result.files} == {"lesson.en.srt", "lesson.zh-en.srt"}
    assert "Hello" in (tmp_path / "lesson.en.srt").read_text()


def test_media_probe_and_waveform_without_ffmpeg(tmp_path):
    pytest.importorskip("av")
    from app.media_pipeline import FFmpeg, decode_waveform

    audio = tmp_path / "sample.wav"
    with wave.open(str(audio), "wb") as output:
        output.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        output.writeframes(array("h", [8192] * 1600).tobytes())
    with patch("app.media_pipeline.shutil.which", return_value=None):
        media = FFmpeg(Control(), lambda _: None)
    assert media.probe(audio) == MediaInfo(0.1, False, True)
    waveform = decode_waveform(audio, Control())
    assert waveform.size == 1600
    assert float(waveform[0]) == pytest.approx(0.25)


def test_failed_translation_resumes_previous_transcription_and_cues(tmp_path):
    source = tmp_path / "lesson.mp4"
    source.touch()
    base = tmp_path / "result"
    settings = Settings(hard=False)
    whisper = MagicMock()
    whisper.transcribe.return_value = ([Cue(0, 500, "你好"), Cue(500, 1000, "再见")], [])
    activity = []
    first = Pipeline(settings, Control(), lambda *_: None, lambda *_: None, whisper,
                     activity=lambda *event: activity.append(event))
    first.ffmpeg = MagicMock()
    first.ffmpeg.probe.return_value = MediaInfo(1, True, True)
    provider = MagicMock()
    provider.translate.side_effect = ["Hello", RuntimeError("Provider rate limit")]
    with patch("app.media_pipeline.create_translator", return_value=provider):
        with pytest.raises(RuntimeError, match="rate limit"):
            first.run(source, base)
    assert (tmp_path / "result.shadow.working.json").is_file()
    assert ("Translating subtitle cues", 0, 2) in activity

    second = Pipeline(settings, Control(), lambda *_: None, lambda *_: None, whisper)
    provider.translate.side_effect = None
    provider.translate.return_value = "Goodbye"
    provider.translate.reset_mock()
    with patch("app.media_pipeline.create_translator", return_value=provider):
        result = second.run(source, base)
    whisper.transcribe.assert_called_once()
    provider.translate.assert_called_once_with("再见")
    assert [cue.khmer for cue in load_project(result.review, source)] == ["Hello", "Goodbye"]
    assert not (tmp_path / "result.shadow.working.json").exists()
