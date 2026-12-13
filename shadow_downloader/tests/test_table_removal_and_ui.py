from PySide6.QtCore import Qt
from PySide6.QtWidgets import QPushButton, QToolButton

from app.workers import Video


def populate(tab, count=5):
    for index in range(count):
        tab.add_video(Video(f"https://vimeo.com/{index}", f"Video {index}", str(index)))


def click(qtbot, tab, label):
    widget = next((widget for widget in tab.findChildren(QPushButton) if widget.text() == label), None)
    if widget is not None:
        qtbot.mouseClick(widget, Qt.MouseButton.LeftButton)
    else:
        menu = next(button.menu() for button in tab.findChildren(QToolButton) if button.text() == "List Actions")
        next(action for action in menu.actions() if action.text() == label).trigger()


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
    menu = tab.table.cellWidget(0, 8).findChild(QToolButton).menu()
    next(action for action in menu.actions() if action.text() == "Remove").trigger()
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
