from datetime import date
from threading import Event, Thread
from unittest.mock import MagicMock, patch

import pytest

from app.config import Settings
from app.workers import DownloadWorker, FetchWorker, TaskControl, Video, format_options


def engine(**methods):
    mock = MagicMock()
    mock.__enter__.return_value = mock
    for name, fn in methods.items():
        getattr(mock, name).side_effect = fn
    return mock


def test_profile_worker_expands_flat_entries_with_missing_metadata(config):
    settings = config.load()
    settings.browser = "Firefox"
    profile = "https://www.youtube.com/@creator"
    url = "https://www.youtube.com/watch?v=xyz"
    flat = engine(extract_info=lambda *_a, **_kw: {"entries": [
        {"_type": "url", "url": url, "id": "xyz", "ie_key": "Youtube"}, None,
    ]})
    detail = engine(extract_info=lambda *_a, **_kw: {"id": "xyz", "title": "Public upload", "height": 1080,
                    "webpage_url": url, "upload_date": "20260110", "duration": 25, "view_count": 347})
    worker = FetchWorker(settings, [profile], date(2026, 1, 1), date(2026, 2, 1))
    received = []
    worker.events.video.connect(received.append)
    with patch("app.workers.yt_dlp.YoutubeDL", side_effect=[flat, detail]) as factory:
        worker.run()
    assert factory.call_args_list[0].args[0]["cookiesfrombrowser"] == ("firefox",)
    assert factory.call_args_list[0].args[0]["dateafter"] == "20260101"
    assert [(video.title, video.uploaded, video.resolution, video.duration, video.views) for video in received] == [
        ("Public upload", date(2026, 1, 10), "1080p", 25, 347),
    ]


def test_ordered_uploads_end_early_but_unordered_feeds_keep_scanning(config):
    later = {"id": "a", "upload_date": "20260214"}
    older = {"id": "b", "upload_date": "20251201"}
    newest = {"id": "c", "upload_date": "20260314"}
    worker = FetchWorker(config.load(), [], date(2026, 1, 1))
    received = []
    worker.events.video.connect(received.append)
    info = {"entries": iter([later, older, newest]), "extractor_key": "YoutubeTab", "id": "UUexample"}
    worker.emit_entries(info, "https://youtube.com/@creator", MagicMock())
    assert [video.id for video in received] == ["a"]
    received.clear()
    worker.emit_entries(info | {"id": "PLmixed", "entries": [later, older, newest]}, "https://youtube.com/@creator", MagicMock())
    assert [video.id for video in received] == ["a", "c"]


def test_format_preferences_and_fallback():
    best = "Best Available (4K/1080p)"
    assert format_options(best, True, True)["format"] == "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best"
    assert format_options(best, False, True)["format"] == "bestvideo+bestaudio/best"
    assert "+" not in format_options(best, True, False)["format"]
    assert "[height<=1080]" in format_options("1080p MP4", True, True)["format"]
    assert format_options("720p MP4", False, False)["format"] == "best[height<=720][ext=mp4]"
    assert format_options("Audio Only M4A", False, True)["postprocessors"][0]["preferredcodec"] == "m4a"
    with pytest.raises(ValueError, match="FFmpeg"):
        format_options("Audio Only MP3", True, False)


def test_download_hooks_final_path_and_native_preference(tmp_path):
    settings = Settings(root=str(tmp_path))
    video = Video("https://www.tiktok.com/@creator/video/123", "Clip", "123")
    info = {"id": "123", "extractor_key": "TikTok", "uploader_id": "creator", "title": "Clip"}
    probe = engine(extract_info=lambda *_a, **_kw: info, _make_archive_id=lambda _: "tiktok 123")
    path = tmp_path / "after-merge.mp4"

    def make_engine(opts):
        def save(*_a, **_kw):
            hook = opts["progress_hooks"][0]
            hook({"status": "downloading", "downloaded_bytes": 5, "total_bytes": 10, "speed": 2_000_000, "eta": 3})
            opts["postprocessor_hooks"][0]({"status": "started"})
            path.touch()
            opts["post_hooks"][0](path)
        assert "preference" in opts["format_sort"]
        assert opts["outtmpl"]["default"] == str(tmp_path / "TikTok" / "source_profile"
                                                  / "Unknown_Clip_123.%(ext)s")
        return engine(extract_info=save, in_download_archive=lambda _: False)

    worker = DownloadWorker(settings, video, "TikTok", "Best Available (4K/1080p)", True,
                            source="https://www.tiktok.com/@source_profile")
    reports, results = [], []
    worker.events.progress.connect(lambda *args: reports.append(args))
    worker.events.result.connect(lambda *args: results.append(args))
    with patch("app.workers.yt_dlp.YoutubeDL", side_effect=lambda opts: make_engine(opts) if "outtmpl" in opts else probe):
        worker.run()
    assert reports == [("Downloading", 0, 0.0, None), ("Downloading", 50, 2_000_000.0, 3), ("Merging", 99, 0.0, None),
                       ("Completed", 100, 0.0, None)]
    assert results == [("Completed", path, "")]


def test_archive_hit_skips_media_download(tmp_path):
    settings = Settings(root=str(tmp_path))
    video = Video("https://vimeo.com/123", "Clip", "123")
    probe = engine(extract_info=lambda *_a, **_kw: {"id": "123", "extractor_key": "Vimeo"},
                   _make_archive_id=lambda _: "vimeo 123")
    downloader = engine(in_download_archive=lambda _: True)
    worker = DownloadWorker(settings, video, "Vimeo", "Best Available (4K/1080p)", False)
    results = []
    worker.events.result.connect(lambda *args: results.append(args))
    with patch("app.workers.yt_dlp.YoutubeDL", side_effect=[probe, downloader]):
        worker.run()
    assert results == [("Skipped (Exists)", None, "")]
    downloader.extract_info.assert_not_called()


def test_ui_failure_and_retry_completes_at_100(window, qtbot, tmp_path):
    tab = window.add_tab("Vimeo")
    tab.add_video(Video("https://vimeo.com/123", "Clip", "123"))
    with patch("app.workers.yt_dlp.YoutubeDL", side_effect=RuntimeError("Network error")):
        tab.request_download()
        qtbot.waitUntil(lambda: not window.running)
    assert tab.videos[0].status == "Failed"
    assert tab.videos[0].error == "Network error"
    path = tmp_path / "finished.mp4"
    path.touch()

    def complete(worker):
        worker.events.result.emit("Completed", path, "")

    with patch.object(DownloadWorker, "execute", complete):
        tab.request_download(failed=True)
        qtbot.waitUntil(lambda: not window.running)
    assert tab.videos[0].status == "Completed"
    assert tab.videos[0].progress == 100
    assert window.overall.value() == 100
    assert tab.videos[0].path == path


@pytest.mark.parametrize("cancel", [False, True])
def test_pause_and_resume_or_cancel_during_progress(tmp_path, qtbot, cancel):
    gate = TaskControl()
    gate.pause(True)
    worker = DownloadWorker(Settings(root=str(tmp_path)), Video("https://vimeo.com/123", "Clip", "123"),
                            "Vimeo", "Best Available (4K/1080p)", False, gate)
    entered, exited = Event(), Event()

    def execute():
        entered.set()
        worker.progress({"status": "downloading"})
        worker.events.result.emit("Completed", None, "")

    worker.execute = execute

    def run():
        worker.run()
        exited.set()

    thread = Thread(target=run, daemon=True)
    with qtbot.waitSignal(worker.events.result, timeout=3000) as signal:
        thread.start()
        try:
            assert entered.wait(1)
            assert not exited.is_set()
        finally:
            gate.cancel() if cancel else gate.pause(False)
    thread.join(timeout=1)
    assert signal.args[0] == ("Cancelled" if cancel else "Completed")


def test_browser_profile_option_uses_named_browser_profile(config):
    from app.workers import Events, options

    settings = config.load()
    settings.browser = "Chrome"
    settings.browser_profile = "Profile 2"
    assert options(settings, Events())["cookiesfrombrowser"] == ("chrome", "Profile 2")
    settings.browser = "None"
    assert "cookiesfrombrowser" not in options(settings, Events())


def test_fetch_progress_tracks_sources_and_continues_after_failure(config):
    first = "https://youtube.com/@first"
    second = "https://vimeo.com/channels/second"
    first_engine = engine(extract_info=lambda *_a, **_kw: {
        "title": "First profile",
        "playlist_count": 2,
        "entries": [
            {"id": "one", "webpage_url": "https://youtube.com/watch?v=one", "upload_date": "20260101"},
            {"id": "two", "webpage_url": "https://youtube.com/watch?v=two", "upload_date": "20200101"},
        ],
    })

    def unavailable(*_args, **_kwargs):
        raise RuntimeError("Profile unavailable")

    failed_engine = engine(extract_info=unavailable)
    worker = FetchWorker(config.load(), [first, second], date(2025, 1, 1))
    progress, videos = [], []
    worker.events.fetch_update.connect(progress.append)
    worker.events.video.connect(videos.append)
    with patch("app.workers.yt_dlp.YoutubeDL", side_effect=[first_engine, engine(), failed_engine, engine()]):
        worker.run()

    snapshots = {state.url: state for state in progress}
    assert (snapshots[first].status, snapshots[first].scanned, snapshots[first].found, snapshots[first].total) == (
        "Finished", 2, 1, 2,
    )
    assert snapshots[second].status == "Failed"
    assert snapshots[second].error == "Profile unavailable"
    assert videos[0].sources == {first: "First profile"}
