from pathlib import Path

import pytest

from app.config import DEFAULT_TEMPLATE, Config, output_template, sanitize, validate_template
import yt_dlp


@pytest.mark.parametrize(("source", "expected"), [
    ('A<>:"/\\|?*B', "A_________B"), ("CON.txt", "_CON.txt"), ("LPT1", "_LPT1"),
    ("..", "_"), ("name. ", "name"), ("កម្ពុជា", "កម្ពុជា"), ("a\x00b", "a_b"),
])
def test_portable_filename_components(source, expected):
    assert sanitize(source) == expected


def test_template_expansion(tmp_path):
    template = output_template(tmp_path / "50% media", DEFAULT_TEMPLATE, Platform="YouTube",
                               Creator_Handle="../AUX", Upload_Date="2026-12-13",
                               Sanitized_Title="Demo / video", ID="v-01")
    assert template == str(tmp_path / "50%% media" / "YouTube" / "_AUX"
                           / "2026-12-13_Demo _ video_v-01.%(ext)s")


@pytest.mark.parametrize("template", ["../{ID}.{ext}", "/{ID}.{ext}", "{Unknown}_{ID}.{ext}",
                                     "{ID!r}.{ext}", "C:\\{ID}.{ext}", "file.{ext}"])
def test_unsafe_or_invalid_template(template):
    with pytest.raises(ValueError):
        validate_template(template)


def test_config_round_trip_and_invalid_json(config):
    settings = config.load()
    settings.tabs = ["Vimeo", "Universal Batch"]
    settings.active_tab = 1
    settings.browser = "Firefox"
    settings.concurrency = 4
    settings.archive = False
    settings.geometry = "YWJj"
    settings.preferences = {"Vimeo": {"clean": False, "quality": "720p MP4"}}
    config.save(settings)
    assert Config(config.path).load() == settings
    config.path.write_text("{invalid", encoding="utf-8")
    assert Config(config.path).load().concurrency == 2


def test_native_archive_duplicate_detection(tmp_path):
    archive = tmp_path / "download_archive.txt"
    info = {"id": "123", "extractor_key": "Youtube"}
    opts = {"download_archive": str(archive), "quiet": True}
    with yt_dlp.YoutubeDL(opts) as downloader:
        assert not downloader.in_download_archive(info)
        downloader.record_download_archive(info)
    assert Path(archive).read_text(encoding="utf-8").strip() == "youtube 123"
    with yt_dlp.YoutubeDL(opts) as downloader:
        assert downloader.in_download_archive(info)
        assert not downloader.in_download_archive(info | {"id": "456"})
