from pathlib import Path

import pytest

from app.desktop_worker import job_paths
from app.config import Settings
from app.media_pipeline import Control, Pipeline
from app.srt_utils import Cue


def test_portable_preserves_subdirectories(monkeypatch):
    monkeypatch.setenv("SHADOW_PORTABLE", "1")
    request = dict(source="/desktop/input/ភ្នំពេញ/01.srt", output_base="/desktop/output/ភ្នំពេញ/01.srt")
    assert job_paths(request) == (Path(request["source"]), Path(request["output_base"]))
    for key in request:
        with pytest.raises(ValueError):
            job_paths({**request, key: "/desktop/input/../../etc/hosts"})


def test_portable_subtitle_export(tmp_path):
    source = tmp_path / "input/ភ្នំពេញ/sample.srt"
    source.parent.mkdir(parents=True)
    source.write_text("1\n00:00:00,000 --> 00:00:02,000\nHello\n", encoding="utf-8")
    base = tmp_path / "output/ភ្នំពេញ/sample.srt"
    settings = Settings(source_language="en", target_language="km", hard=False, khmer=True,
                        chinese=False, bilingual=False, soft=False, dubbing=False)
    result = Pipeline(settings, Control(), lambda *_: None, lambda *_: None).run(
        source, base, [Cue(0, 2000, "Hello", "សួស្តី")])
    assert len(result.files) == 1
    assert result.files[0].parent == base.parent
    assert "សួស្តី" in result.files[0].read_text(encoding="utf-8")
