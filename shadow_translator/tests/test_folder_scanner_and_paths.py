import json
from pathlib import Path

import pytest

from app.config import Config, OFFLINE_ENGINE, OLLAMA_ENGINE, Style, output_base, safe_component, scan_inputs
from app.srt_utils import Cue, project_path, save_project


def test_single_and_folder_scan(tmp_path):
    root = tmp_path / "input"
    root.mkdir()
    video = root / "lecture.MP4"
    video.touch()
    subtitles = root / "topics" / "session.srt"
    subtitles.parent.mkdir()
    subtitles.touch()
    ignored = root / "readme.txt"
    ignored.touch()
    generated = root / "translated_khmer" / "generated.srt"
    generated.parent.mkdir()
    generated.touch()
    assert scan_inputs(video) == [video]
    assert scan_inputs(root, batch=True, recursive=False) == [video]
    assert scan_inputs(root, batch=True) == [video, subtitles]
    assert scan_inputs(root, batch=True, excluded=subtitles.parent) == [video]
    with pytest.raises(ValueError):
        scan_inputs(ignored)
    with pytest.raises(ValueError):
        scan_inputs(root, batch=True, excluded=root)


def test_output_mirror_and_flat_collision(tmp_path):
    root = tmp_path / "input"
    target = tmp_path / "output"
    first = root / "A" / "intro.mp4"
    second = root / "B" / "intro.mp4"
    assert output_base(first, root, target) == target / "A" / "intro.mp4"
    assert output_base(first, root) == root / "translated" / "A" / "intro.mp4"
    flat = output_base(first, root, target, mirror=False)
    assert flat.parent == target
    assert flat != output_base(second, root, target, mirror=False)
    assert output_base(root / "intro.mp4", root, target) != output_base(root / "intro.srt", root, target)


def test_two_inputs_using_same_explicit_destination(tmp_path):
    first = tmp_path / "one" / "intro.mp4"
    second = tmp_path / "two" / "intro.mp4"
    target = tmp_path / "output"
    base = output_base(first, first.parent, target)
    save_project(project_path(base), first, [Cue(0, 1, "你", "អ្នក")])
    assert output_base(first, first.parent, target) == base
    assert output_base(second, second.parent, target) != base


@pytest.mark.parametrize(("source", "expected"), [
    ("CON", "_CON"), ("lpt1.txt", "_lpt1.txt"), ("AUX.", "_AUX"), ("..", "_"),
    ('a<>:"/\\|?*b', "a_________b"), ("中文 ភាសាខ្មែរ", "中文 ភាសាខ្មែរ"), ("a\x00b", "a_b"),
])
def test_windows_macos_sanitization(source, expected):
    assert safe_component(source) == expected


def test_filename_limit_respects_unicode():
    text = "ខ្មែរ" * 100
    result = safe_component(text)
    assert len(result.encode("utf-8")) <= 90
    assert text.startswith(result)


def test_config_persistence(config):
    value = config.load()
    value.input_file = "影片.mp4"
    value.input_folder = "batch"
    value.batch = True
    value.model = "large-v3"
    value.engine = OLLAMA_ENGINE
    value.llm_model = "qwen2.5"
    value.voice = "km-KH-PisethNeural"
    value.style = Style(font="Kantumruy Pro", size=48, color="#CCAAFF", outline=4, shadow=2, margin=28)
    value.geometry = "YWJj"
    config.save(value)
    assert Config(config.path).load() == value
    assert "api_key" not in Path(config.path).read_text(encoding="utf-8")
    config.path.write_text("{bad json", encoding="utf-8")
    assert config.load().model == "base"


def test_output_mapping_reserves_existing_nondefault_language_review(tmp_path):
    from app.srt_utils import Cue, project_path, save_project

    first = tmp_path / "first" / "clip.srt"
    second = tmp_path / "second" / "clip.srt"
    output = tmp_path / "exports"
    pair = ("zh", "en")
    base = output_base(first, first.parent, output, pair=pair)
    save_project(project_path(base, pair), first, [Cue(0, 1, "你", "Hello")])
    assert output_base(second, second.parent, output, pair=pair) != base
    assert output_base(first, first.parent, output, pair=pair) == base

@pytest.mark.parametrize("engine", ["OpenAI-Compatible LLM", "Google Translate (Free)", "unknown"])
def test_legacy_provider_falls_back_to_offline(config, engine):
    config.path.write_text(json.dumps({"engine": engine, "llm_model": "gpt-4o-mini",
                                      "endpoint": "https://api.openai.com/v1"}), encoding="utf-8")
    settings = config.load()
    assert settings.engine == OFFLINE_ENGINE
    assert settings.llm_model == ""
    assert not hasattr(settings, "endpoint")
