from datetime import date
from unittest.mock import patch

from PySide6.QtCore import QDate

from app.workers import Video, export_links, fetch_options, import_links


def test_txt_round_trip(tmp_path):
    path = tmp_path / "feed.txt"
    path.write_text("\ufeff# curated\n\n https://youtube.com/@channel \n  # ignore\n"
                    "https://vimeo.com/123\nhttps://vimeo.com/123\n", encoding="utf-8")
    links = ["https://youtube.com/@channel", "https://vimeo.com/123"]
    assert import_links(path) == links
    export_links(path, links + links)
    assert path.read_text(encoding="utf-8").splitlines() == links


def test_txt_buttons(window, qtbot, tmp_path):
    tab = window.tabs.widget(0)
    source, destination = tmp_path / "input.txt", tmp_path / "output.txt"
    source.write_text("# comment\nhttps://vimeo.com/123\nhttps://youtube.com/@creator\n", encoding="utf-8")
    with patch("app.widgets.platform_tab.QFileDialog.getOpenFileName", return_value=(str(source), "")):
        with qtbot.waitSignal(tab.fetch_requested, timeout=1000) as emitted:
            with patch("app.workers.yt_dlp.YoutubeDL") as factory:
                factory.return_value.__enter__.return_value.extract_info.return_value = None
                tab.import_dialog()
                qtbot.waitUntil(lambda: not window.fetchers)
    assert emitted.args[1] == ["https://vimeo.com/123", "https://youtube.com/@creator"]
    tab.add_video(Video("https://vimeo.com/123", "One", "1"))
    tab.add_video(Video("https://vimeo.com/456", "Two", "2", checked=False))
    with patch("app.widgets.platform_tab.QFileDialog.getSaveFileName", return_value=(str(destination), "")):
        tab.export_dialog()
    assert import_links(destination) == ["https://vimeo.com/123"]


def test_early_range_options_and_inclusive_live_filter(window):
    tab = window.tabs.widget(0)
    bounds = (date(2026, 1, 10), date(2026, 1, 20))
    opts = fetch_options(*bounds)
    assert (opts["dateafter"], opts["datebefore"]) == ("20260110", "20260120")
    assert "20260110" in opts["daterange"]
    assert "20260121" not in opts["daterange"]
    for index, (title, uploaded) in enumerate([
        ("Alpha", bounds[0]), ("Beta", bounds[1]), ("Alpha old", date(2026, 1, 9)), ("Unknown", None),
    ]):
        tab.add_video(Video(f"https://vimeo.com/{index}", title, str(index), uploaded=uploaded))
    tab.from_date.setDate(QDate(2026, 1, 10))
    tab.to_date.setDate(QDate(2026, 1, 20))
    tab.date_enabled.setChecked(True)
    assert tab.visible_keys() == [0, 1]
    tab.search.setText("ALPHA")
    assert tab.visible_keys() == [0]
    tab.date_enabled.setChecked(False)
    assert tab.visible_keys() == [0, 2]
    tab.search.clear()
    tab.videos[1].status = "Failed"
    tab.update_row(1)
    tab.status_filter.setCurrentText("Failed")
    assert tab.visible_keys() == [1]


def test_pasted_urls_fetch_multiple_profiles_in_one_request(window, qtbot):
    tab = window.tabs.widget(0)
    youtube, vimeo = "https://youtube.com/@creator", "https://vimeo.com/123"
    tab.url.setPlainText(f"# Accounts\n{youtube}\n\n {vimeo} \n{youtube}")
    assert tab.link_count.text() == "2 links"
    with patch("app.workers.yt_dlp.YoutubeDL") as factory:
        factory.return_value.__enter__.return_value.extract_info.return_value = None
        with qtbot.waitSignal(tab.fetch_requested) as emitted:
            tab.fetch_url()
        qtbot.waitUntil(lambda: not window.fetchers)
    assert emitted.args[1] == [youtube, vimeo]
    extractor = factory.return_value.__enter__.return_value.extract_info
    assert [call.args[0] for call in extractor.call_args_list] == [youtube, vimeo]


def test_clipboard_paste_detects_platform_and_fetches_links(window, qtbot):
    from PySide6.QtWidgets import QApplication

    tiktok = "https://vm.tiktok.com/Zexample/"
    youtube = "https://youtu.be/example"
    with patch("app.workers.yt_dlp.YoutubeDL") as factory:
        factory.return_value.__enter__.return_value.extract_info.return_value = None
        clipboard = QApplication.clipboard()
        clipboard.setText(f"Shared from TikTok ({tiktok})")
        window.paste_and_fetch()
        tab = window.tabs.currentWidget()
        assert tab.platform == "TikTok"
        assert tab.url.toPlainText() == tiktok
        qtbot.waitUntil(lambda: not window.fetchers)

        clipboard.setText(f"{tiktok}\n{youtube}\n{tiktok}")
        window.paste_and_fetch()
        mixed = window.tabs.currentWidget()
        assert mixed.platform == "All Platforms"
        assert mixed.url.toPlainText().splitlines() == [tiktok, youtube]
        qtbot.waitUntil(lambda: not window.fetchers)

    extract = factory.return_value.__enter__.return_value.extract_info
    assert [call.args[0] for call in extract.call_args_list] == [tiktok, tiktok, youtube]


def test_clipboard_ignores_comments_and_does_not_guess_from_lookalike_host():
    from app.platforms import workspace_for_links
    from app.workers import clipboard_links

    links = clipboard_links("# https://tiktok.com/@excluded\nTikTok? https://tiktok.com.example.org/video.")
    assert links == ["https://tiktok.com.example.org/video"]
    assert workspace_for_links(links) == "All Platforms"
