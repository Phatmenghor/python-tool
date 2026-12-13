from PySide6.QtCore import Qt
from PySide6.QtWidgets import QPushButton

from app.widgets.selector import ActionSelector

from app.workers import Video


def populate(tab, count=5):
    for index in range(count):
        tab.add_video(Video(f"https://vimeo.com/{index}", f"Video {index}", str(index)))


def click(qtbot, tab, label):
    widget = next((widget for widget in tab.findChildren(QPushButton) if widget.text() == label), None)
    if widget is not None:
        qtbot.mouseClick(widget, Qt.MouseButton.LeftButton)
    else:
        click_menu(qtbot, tab.list_actions, label)


def click_menu(qtbot, button, label):
    qtbot.mouseClick(button, Qt.MouseButton.LeftButton)
    view = button.view()
    assert view.isVisible()
    index = button.model().index(button.findText(label), 0)
    view.scrollTo(index)
    qtbot.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=view.visualRect(index).center())
    assert not view.isVisible()
    assert button.currentIndex() == -1


def test_platform_isolation_and_persistence(window, config):
    first = window.tabs.widget(0)
    first.url.setPlainText("https://www.tiktok.com/@creator")
    first.clean.setChecked(False)
    populate(first)
    new = window.add_tab("Custom Sources")
    assert new.table.rowCount() == 0
    assert new.clean.isChecked()
    assert window.add_tab("Custom Sources") is new
    window.persist()
    assert config.load().tabs[-1] == "Custom Sources"
    assert config.load().preferences["TikTok"]["clean"] is False
    window.close_tab(window.tabs.indexOf(new))
    assert first.table.rowCount() == 5


def test_selection_and_all_removal_paths(window, qtbot):
    window.show()
    tab = window.tabs.widget(0)
    populate(tab)
    header = tab.table.horizontalHeader()
    point = header.rect().topLeft()
    point.setX(header.sectionViewportPosition(0) + header.sectionSize(0) // 2)
    point.setY(header.height() // 2)
    qtbot.mouseClick(header.viewport(), Qt.MouseButton.LeftButton, pos=point)
    assert not any(video.checked for video in tab.videos.values())
    qtbot.mouseClick(header.viewport(), Qt.MouseButton.LeftButton, pos=point)
    assert all(video.checked for video in tab.videos.values())
    click_menu(qtbot, tab.table.cellWidget(0, 8).findChild(ActionSelector), "Remove")
    assert 0 not in tab.videos
    tab.table.selectRow(0)
    click(qtbot, tab, "Remove Selected")
    assert 1 not in tab.videos
    tab.table.selectRow(0)
    tab.table.setFocus()
    qtbot.keyClick(tab.table, Qt.Key.Key_Delete)
    qtbot.waitUntil(lambda: 2 not in tab.videos)
    tab.set_checked([3], False)
    click(qtbot, tab, "Remove Unchecked")
    assert list(tab.videos) == [4]
    assert tab.table.item(0, 1).text() == "1"
    click(qtbot, tab, "Clear List")
    assert not tab.videos
    assert not tab.table.rowCount()


def test_download_all_queues_only_remaining_visible_rows(window, qtbot):
    tab = window.tabs.widget(0)
    populate(tab)
    tab.remove_keys([1, 3])
    tab.search.setText("Video 2")
    tab.toggle_pause()
    click(qtbot, tab, "Download All (Listed)")
    assert [(pending_tab, key) for pending_tab, key, _ in window.pending] == [(tab, 2)]
    assert tab.videos[2].status == "Queued"
    click(qtbot, tab, "Cancel All")
    assert not window.pending
    assert tab.videos[2].status == "Cancelled"


def test_shift_range_selection(window, qtbot, monkeypatch):
    tab = window.tabs.widget(0)
    populate(tab)
    tab.set_checked(range(5), False)
    tab.table.item(0, 0).setCheckState(Qt.CheckState.Checked)
    monkeypatch.setattr("app.widgets.platform_tab.QApplication.keyboardModifiers", lambda: Qt.KeyboardModifier.ShiftModifier)
    tab.table.item(3, 0).setCheckState(Qt.CheckState.Checked)
    assert [video.checked for video in tab.videos.values()] == [True, True, True, True, False]


def test_mixed_workspace_filters_and_persists_profiles(window, config):
    from PySide6.QtCore import QDate

    window.open_mixed_tab()
    tab = window.tabs.currentWidget()
    assert tab.platform == "All Platforms"
    links = "https://www.tiktok.com/@one\nhttps://www.youtube.com/@two"
    tab.url.setPlainText(links)
    tab.add_video(Video("https://www.tiktok.com/@one/video/123", "TikTok item", "123", extractor="TikTok"))
    tab.add_video(Video("https://www.youtube.com/watch?v=456", "YouTube item", "456", extractor="Youtube"))
    assert len(tab.visible_keys()) == 2
    tab.platform_filter.setCurrentText("YouTube")
    assert tab.visible_keys() == [1]
    tab.from_date.setDate(QDate(2026, 1, 1))
    tab.date_enabled.setChecked(True)
    window.persist()
    saved = config.load().preferences[tab.platform]
    assert saved["url"] == links
    assert saved["from_date"] == "2026-01-01"
    assert saved["date_enabled"]


def test_platform_selector_switches_workspace_without_losing_state(window):
    from app.main_window import CUSTOM_WORKSPACE
    from app.platforms import ALL_PLATFORMS, PLATFORMS

    picker = window.platform_picker
    names = [picker.itemText(index) for index in range(picker.count())]
    assert names == [ALL_PLATFORMS, *PLATFORMS, CUSTOM_WORKSPACE]
    window.change_platform(picker.findText("Reddit"))
    reddit = window.tabs.currentWidget()
    assert reddit.platform == "Reddit"
    reddit.url.setPlainText("https://www.reddit.com/r/videos/")
    window.change_platform(picker.findText(ALL_PLATFORMS))
    assert window.tabs.currentWidget().platform == ALL_PLATFORMS
    window.change_platform(picker.findText("Reddit"))
    assert window.tabs.currentWidget() is reddit
    assert picker.currentText() == "Reddit"
    assert reddit.url.toPlainText() == "https://www.reddit.com/r/videos/"


def test_select_listed_only_changes_visible_videos(window, qtbot):
    tab = window.tabs.currentWidget()
    populate(tab, 3)
    tab.search.setText("Video 1")
    click(qtbot, tab, "Deselect Listed")
    assert [video.checked for video in tab.videos.values()] == [True, False, True]
    click(qtbot, tab, "Select Listed")
    assert all(video.checked for video in tab.videos.values())


def test_legacy_mixed_workspace_links_are_restored(config, qtbot):
    from app.main_window import MainWindow

    settings = config.load()
    settings.tabs = ["Universal Batch", "All Platforms"]
    settings.preferences = {
        "Universal Batch": {"url": "https://vimeo.com/1", "clean": False},
        "All Platforms": {"url": "https://vimeo.com/2"},
    }
    config.save(settings)
    window = MainWindow(config)
    qtbot.addWidget(window)
    tab = window.tabs.currentWidget()
    assert window.tabs.count() == 1
    assert window.platform_picker.currentText() == "All Platforms"
    assert tab.url.toPlainText().splitlines() == ["https://vimeo.com/2", "https://vimeo.com/1"]
    assert not tab.clean.isChecked()


def test_profile_groups_filter_unique_videos_and_keep_full_source_names(window):
    from app.workers import FetchProgress

    tab = window.tabs.currentWidget()
    first, second = "https://vimeo.com/channels/first", "https://vimeo.com/channels/second"
    first_name = "A long profile name that should remain fully accessible when selected"
    tab.fetch_monitor.begin([first, second])
    tab.update_fetch_source(FetchProgress(first, first_name, "Fetching", scanned=1, found=1))
    tab.add_video(Video("https://vimeo.com/1", "Shared video", "1", sources={first: first_name}))
    tab.add_video(Video("https://vimeo.com/1", "Shared video", "1", sources={second: "Second profile"}))
    tab.add_video(Video("https://vimeo.com/2", "Second video", "2", sources={second: "Second profile"}))

    monitor = tab.fetch_monitor
    assert monitor.table.columnCount() == 6
    assert monitor.table.item(0, 0).text() == first_name
    assert tab.video_panel.isHidden()
    assert window.overall.isHidden()
    tab.open_profile_view(first)
    tab.open_profile_view(second)
    assert tab.profile_views[first].visible_keys == [0]
    assert set(tab.profile_views[second].visible_keys) == {0, 1}
    assert len(tab.videos) == 2
    monitor.finish(cancelled=True)
    assert monitor.entries[second].status == "Cancelled"
    tab.profile_views[first].close()
    tab.profile_views[second].close()


def test_stopping_fetch_marks_active_and_waiting_profiles_cancelled(window, qtbot):
    from threading import Event
    from unittest.mock import patch

    tab = window.tabs.currentWidget()
    first, second = "https://youtube.com/@first", "https://youtube.com/@second"
    release = Event()

    def resolve(*_args, **_kwargs):
        if not release.wait(5):
            raise RuntimeError("Test never released the worker")
        return None

    with patch("app.workers.yt_dlp.YoutubeDL") as factory:
        extractor = factory.return_value.__enter__.return_value.extract_info
        extractor.side_effect = resolve
        tab.fetch([first, second])
        try:
            qtbot.waitUntil(lambda: tab.fetch_monitor.entries[first].status == "Fetching")
            tab.stop_fetch_button.click()
            assert not tab.stop_fetch_button.isEnabled()
        finally:
            release.set()
        qtbot.waitUntil(lambda: not window.fetchers)
    assert extractor.call_count == 1
    assert {state.status for state in tab.fetch_monitor.entries.values()} == {"Cancelled"}


def test_checkbox_icons_track_mixed_selection_and_preserve_sort(window, qtbot):
    window.show()
    tab = window.tabs.currentWidget()
    populate(tab, 3)
    header = tab.selection_header
    assert header.check_state == Qt.CheckState.Checked

    first = tab.table.visualItemRect(tab.table.item(0, 0)).center()
    qtbot.mouseClick(tab.table.viewport(), Qt.MouseButton.LeftButton, pos=first)
    assert not tab.videos[0].checked
    assert header.check_state == Qt.CheckState.PartiallyChecked
    assert tab.selection_button.text() == "Select All"
    assert "2 selected" in tab.count.text()

    column = header.sortIndicatorSection()
    point = header.viewport().rect().center()
    point.setX(header.sectionViewportPosition(0) + header.sectionSize(0) // 2)
    qtbot.mouseClick(header.viewport(), Qt.MouseButton.LeftButton, pos=point)
    assert header.check_state == Qt.CheckState.Checked
    assert header.sortIndicatorSection() == column
    click(qtbot, tab, "Deselect All")
    assert header.check_state == Qt.CheckState.Unchecked
    assert "0 selected" in tab.count.text()


def test_all_selection_menu_can_include_hidden_videos(window, qtbot):
    window.show()
    tab = window.tabs.currentWidget()
    populate(tab, 3)
    tab.search.setText("Video 1")
    click(qtbot, tab, "Clear All Selections")
    click(qtbot, tab, "Select Listed")
    assert [video.checked for video in tab.videos.values()] == [False, True, False]
    click(qtbot, tab, "Select All Videos")
    assert all(video.checked for video in tab.videos.values())
    assert "2 hidden selected" in tab.count.text()
    tab.toggle_pause()
    with qtbot.waitSignal(tab.download_requested) as emitted:
        tab.request_download(checked=True)
    assert emitted.args[1] == [1]
    window.cancel_tab(tab)


def test_platform_dropdown_allows_mouse_selection(window, qtbot):
    window.show()
    picker = window.platform_picker
    qtbot.mouseClick(picker, Qt.MouseButton.LeftButton)
    view = picker.view()
    assert view.isVisible()
    target = picker.findText("Reddit")
    index = picker.model().index(target, 0)
    view.scrollTo(index)
    qtbot.waitUntil(lambda: view.visualRect(index).isValid())
    qtbot.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=view.visualRect(index).center())
    assert picker.currentText() == "Reddit"
    assert window.tabs.currentWidget().platform == "Reddit"


def test_profile_view_is_modeless_and_tracks_only_its_source(window, qtbot):
    from app.workers import FetchProgress

    tab = window.tabs.currentWidget()
    first, second = "https://vimeo.com/channels/first", "https://vimeo.com/channels/second"
    tab.fetch_monitor.begin([first, second])
    tab.update_fetch_source(FetchProgress(first, "First profile", "Fetching", scanned=1, found=1))
    tab.update_fetch_source(FetchProgress(second, "Second profile", "Waiting"))
    tab.add_video(Video("https://vimeo.com/1", "First video", "1", sources={first: "First profile"}))
    tab.add_video(Video("https://vimeo.com/2", "Second video", "2", sources={second: "Second profile"}))
    window.show()
    view = tab.fetch_monitor.table.cellWidget(0, 5)
    qtbot.mouseClick(view, Qt.MouseButton.LeftButton)
    dialog = tab.profile_views[first]
    assert dialog.isVisible() and not dialog.isModal()
    assert dialog.table.rowCount() == 1
    assert dialog.table.item(0, 2).text() == "First video"
    qtbot.mouseClick(view, Qt.MouseButton.LeftButton)
    assert tab.profile_views[first] is dialog

    tab.videos[0].status, tab.videos[0].progress = "Downloading", 65
    tab.update_row(0)
    tab.update_fetch_source(FetchProgress(first, "First profile", "Finished", scanned=1, found=1))
    qtbot.waitUntil(lambda: dialog.progress.value() == 65)
    assert "Finished" in dialog.fetch_label.text()
    assert dialog.table.item(0, 4).text() == "65%"
    dialog.close()
    assert first not in tab.profile_views


def test_profile_downloads_use_saved_overrides_and_inherit_updates(window, config, qtbot, tmp_path):
    from app.widgets.settings_dialog import SettingsDialog
    from app.workers import FetchProgress

    tab = window.tabs.currentWidget()
    first, second = "https://vimeo.com/channels/first", "https://vimeo.com/channels/second"
    tab.fetch_monitor.begin([first, second])
    tab.update_fetch_source(FetchProgress(first, "First profile", "Finished"))
    tab.update_fetch_source(FetchProgress(second, "Second profile", "Finished"))
    tab.add_video(Video("https://vimeo.com/1", "First video", "1", sources={first: "First profile"}))
    tab.add_video(Video("https://vimeo.com/2", "Second video", "2", sources={second: "Second profile"}))
    dialog = SettingsDialog(window.settings, window, source=first)
    dialog.inherit_output.setChecked(False)
    dialog.root.setText(str(tmp_path / "custom"))
    dialog.layout_choice.setCurrentText("One download folder")
    dialog.quality.setCurrentText("720p MP4")
    dialog.accept()
    window.persist()
    assert config.load().profiles[first]["quality"] == "720p MP4"
    window.settings.quality = "1080p MP4"
    tab.toggle_pause()
    tab.open_profile_view(first)
    tab.open_profile_view(second)
    tab.profile_views[first].download_button.click()
    assert [item[1] for item in window.pending] == [0]
    window.cancel_tab(tab)
    tab.toggle_pause()
    tab.videos[0].sources[second] = "Second profile"
    qtbot.waitUntil(tab.fetch_monitor.download_all.isEnabled)
    tab.fetch_monitor.download_all.click()
    first_job, second_job = [item[2] for item in window.pending]
    assert first_job.settings.root == str(tmp_path / "custom")
    assert first_job.settings.template == "{Sanitized_Title}_{ID}.{ext}"
    assert first_job.quality == "720p MP4"
    assert first_job.source == first
    assert second_job.settings.root == window.settings.root
    assert second_job.quality == "1080p MP4"
    assert second_job.source == second
    window.cancel_tab(tab)
    tab.profile_views[first].close()
    tab.profile_views[second].close()
    reset = SettingsDialog(window.settings, window, source=first)
    reset.inherit_output.setChecked(True)
    reset.quality.setCurrentIndex(0)
    reset.accept()
    assert first not in window.settings.profiles


def test_profile_list_shows_totals_and_live_progress_without_double_counting(window, qtbot):
    from app.widgets.fetch_monitor import FILES, PROGRESS, VIDEOS
    from app.workers import FetchProgress

    tab = window.tabs.currentWidget()
    first, second = "https://vimeo.com/channels/first", "https://vimeo.com/channels/second"
    tab.fetch_monitor.begin([first, second])
    tab.update_fetch_source(FetchProgress(first, "First profile", "Finished", found=2))
    tab.update_fetch_source(FetchProgress(second, "Second profile", "Finished", found=1))
    shared = Video("https://vimeo.com/1", "Shared", "1", sources={first: "First", second: "Second"})
    other = Video("https://vimeo.com/2", "Other", "2", sources={first: "First"})
    tab.add_video(shared)
    tab.add_video(other)
    monitor = tab.fetch_monitor
    first_bar = monitor.table.cellWidget(0, PROGRESS)
    second_bar = monitor.table.cellWidget(1, PROGRESS)
    qtbot.waitUntil(lambda: monitor.table.item(0, VIDEOS).text() == "2")
    assert first_bar.value() == 0
    assert "2 unique videos" in monitor.totals.text()

    shared.status, shared.progress = "Downloading", 70
    other.status = "Failed"
    tab.update_row(0)
    qtbot.waitUntil(lambda: first_bar.value() == 35 and second_bar.value() == 70)
    assert monitor.table.item(0, FILES).text() == "0 / 2"

    shared.status, shared.progress = "Completed", 100
    other.status = "Skipped (Exists)"
    tab.update_row(0)
    qtbot.waitUntil(lambda: first_bar.value() == 100 and second_bar.value() == 100)
    assert monitor.table.item(0, FILES).text() == "2 / 2"
    assert "2/2 files saved" in monitor.totals.text()


def test_activity_log_opens_separate_live_window(window, qtbot):
    window.show()
    window.log("Message before opening")
    click(qtbot, window, "Activity Log")
    log = window.activity_log
    assert log.isWindow() and log.isVisible() and not log.isModal()
    window.log("Message while open")
    assert "Message before opening" in log.output.toPlainText()
    assert "Message while open" in log.output.toPlainText()
    log.close()
    click(qtbot, window, "Activity Log")
    assert window.activity_log is log and log.isVisible()
    log.close()


def test_profile_numbering_and_checkbox_downloads(window, qtbot):
    from app.workers import FetchProgress

    tab = window.tabs.currentWidget()
    source = "https://vimeo.com/channels/first"
    tab.fetch_monitor.begin([source])
    tab.update_fetch_source(FetchProgress(source, "First profile", "Finished"))
    for index in range(3):
        tab.add_video(Video(f"https://vimeo.com/{index}", f"Video {index}", str(index), sources={source: "First"}))
    tab.toggle_pause()
    tab.open_profile_view(source)
    dialog = tab.profile_views[source]
    assert [dialog.table.item(row, 1).text() for row in range(3)] == ["1", "2", "3"]
    position = dialog.table.visualItemRect(dialog.table.item(1, 0)).center()
    qtbot.mouseClick(dialog.table.viewport(), Qt.MouseButton.LeftButton, pos=position)
    assert dialog.checked_keys == {1}
    assert dialog.download_checked_button.text() == "Download Checked (1)"
    qtbot.mouseClick(dialog.download_checked_button, Qt.MouseButton.LeftButton)
    assert [key for _, key, _ in window.pending] == [1]
    dialog.filter.setCurrentText("Active Downloads")
    assert dialog.table.item(0, 1).text() == "2"
    window.cancel_tab(tab)
    dialog.close()


def test_batch_quality_and_output_overrides_are_scoped_to_new_jobs(window, qtbot, tmp_path):
    from app.workers import FetchProgress

    tab = window.tabs.currentWidget()
    source = "https://vimeo.com/channels/first"
    tab.fetch_monitor.begin([source])
    tab.update_fetch_source(FetchProgress(source, "First profile", "Finished"))
    tab.add_video(Video("https://vimeo.com/1", "Video", "1", sources={source: "First"}))
    window.settings.profiles[source] = {"quality": "720p MP4", "root": str(tmp_path / "individual")}
    tab.toggle_pause()
    monitor = tab.fetch_monitor
    monitor.quality.setCurrentText("1080p MP4")
    monitor.set_output(str(tmp_path / "batch"))
    qtbot.waitUntil(monitor.download_all.isEnabled)
    monitor.download_all.click()
    _, _, job = window.pending[0]
    assert job.quality == "1080p MP4"
    assert job.settings.root == str(tmp_path / "batch")
    assert job.settings.template == window.settings.template
    assert window.settings.profiles[source]["quality"] == "720p MP4"
    assert window.settings.profiles[source]["root"] == str(tmp_path / "individual")
    window.cancel_tab(tab)
