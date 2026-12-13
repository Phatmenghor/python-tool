from datetime import date
from pathlib import Path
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
    with patch("app.widgets.platform_tab.QFileDialog.getSaveFileName", return_value=(str(destination), "")), \
            patch("app.widgets.platform_tab.LinkExportDialog.exec", return_value=1):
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


def test_save_links_dialog_exports_input_profiles_only(window, qtbot, tmp_path):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    tab = window.tabs.currentWidget()
    profile = "https://www.tiktok.com/@example"
    tab.url.setPlainText(f"{profile}\n{profile}\nnot a link")
    tab.add_video(Video("https://vimeo.com/123", "Fetched video", "123"))
    destination = tmp_path / "later"

    def choose_input_links():
        dialog = QApplication.activeModalWidget()
        dialog.scope.setCurrentText("Input profile and video links")
        assert dialog.preview.toPlainText() == profile
        dialog.save.click()

    QTimer.singleShot(0, choose_input_links)
    with patch("app.widgets.platform_tab.QFileDialog.getSaveFileName", return_value=(str(destination), "")):
        tab.export_dialog()
    assert (tmp_path / "later.txt").read_text(encoding="utf-8") == profile + "\n"


def test_output_settings_preview_matches_selected_layout(window, tmp_path):
    from app.widgets.settings_dialog import SettingsDialog

    dialog = SettingsDialog(window.settings, window)
    dialog.root.setText(str(tmp_path))
    dialog.layout_choice.setCurrentText("One download folder")
    assert dialog.preview.text() == str(tmp_path / "Example Video_12345.mp4")
    dialog.layout_choice.setCurrentText("Platform folders")
    assert dialog.preview.text() == str(tmp_path / "TikTok" / "Example Video_12345.mp4")
    dialog.template.setText("../{ID}.{ext}")
    assert dialog.layout_choice.currentText() == "Custom template"
    assert "relative template" in dialog.preview.text()


def test_save_multiple_markdown_profile_links_once(window, tmp_path):
    tab = window.tabs.currentWidget()
    first = "https://www.tiktok.com/@masha_gen_alpha"
    second = "https://www.tiktok.com/@masha_gen_alphasave"
    tab.url.setPlainText(f"[{first}]({first})\n\n{first}\n[{first}]({first})\n\n[{second}]({second})")
    destination = tmp_path / "profiles.txt"
    with patch("app.widgets.platform_tab.LinkExportDialog.exec", return_value=1), \
            patch("app.widgets.platform_tab.QFileDialog.getSaveFileName", return_value=(str(destination), "")):
        tab.export_dialog()
    assert destination.read_text(encoding="utf-8") == f"{first}\n{second}\n"
    assert import_links(destination) == [first, second]


def test_profile_preview_shows_submitted_handle(window, tmp_path):
    from app.widgets.settings_dialog import SettingsDialog

    window.settings.root = str(tmp_path)
    dialog = SettingsDialog(window.settings, window, source="https://www.tiktok.com/@masha_gen_alpha")
    assert Path(dialog.preview.text()).parent == tmp_path / "TikTok" / "masha_gen_alpha"


def test_save_links_creates_one_named_file_for_each_profile(window, tmp_path):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    from app.widgets.link_export import PER_PROFILE

    tab = window.tabs.currentWidget()
    first = "https://www.tiktok.com/@masha_gen_alpha"
    second = "https://www.tiktok.com/@masha_gen_alphasave"
    tab.url.setPlainText(f"{first}\n{second}\n{first}")
    previews = []

    def choose_folder_layout():
        dialog = QApplication.activeModalWidget()
        dialog.layout_choice.setCurrentText(PER_PROFILE)
        previews.append(dialog.preview.toPlainText())
        dialog.save.click()

    QTimer.singleShot(0, choose_folder_layout)
    with patch("app.widgets.platform_tab.QFileDialog.getExistingDirectory", return_value=str(tmp_path)):
        tab.export_dialog()
    folder, = tmp_path.glob("Shadow Links *")
    assert folder.name.startswith("Shadow Links ")
    assert {entry.name for entry in folder.iterdir()} == {"masha_gen_alpha.txt", "masha_gen_alphasave.txt"}
    assert (folder / "masha_gen_alpha.txt").read_text() == first + "\n"
    assert (folder / "masha_gen_alphasave.txt").read_text() == second + "\n"
    assert "masha_gen_alpha.txt" in previews[0]


def test_profile_link_names_do_not_overwrite_on_case_insensitive_volumes():
    from app.widgets.link_export import profile_link_files

    first = "https://example.com/@Profile"
    second = "https://example.org/@profile"
    assert profile_link_files({first: [first], second: [second]}) == {
        "Profile.txt": [first], "profile-2.txt": [second],
    }


def test_download_settings_wrap_long_paths_at_narrow_width(window, qtbot, tmp_path):
    from app.widgets.settings_dialog import SettingsDialog

    dialog = SettingsDialog(window.settings, window)
    qtbot.addWidget(dialog)
    path = str(tmp_path / ("a-long-profile-folder-" * 8))
    dialog.resize(420, 590)
    dialog.root.setText(path)
    dialog.show()
    qtbot.waitUntil(lambda: dialog.root.height() > 34)
    assert dialog.root.text() == path
    assert path in dialog.preview.text()
