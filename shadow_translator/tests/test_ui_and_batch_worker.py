from pathlib import Path
from threading import Event
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QPushButton

from app.media_pipeline import Result
from app.srt_utils import Cue, load_project, project_path, save_project


def make_file(directory, name):
    path = directory / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()
    return path


def click(qtbot, window, label):
    button = next(item for item in window.findChildren(QPushButton) if item.text() == label)
    qtbot.mouseClick(button, Qt.MouseButton.LeftButton)


def test_switch_modes_choose_file_and_scan_folder(window, qtbot, tmp_path):
    window.show()
    first = make_file(tmp_path, "one.mp4")
    nested = make_file(tmp_path, "folder/folder-clip.srt")
    with patch("app.main_window.QFileDialog.getOpenFileName", return_value=(str(first), "")):
        click(qtbot, window, "Choose File…")
    assert window.mode.currentIndex() == 0
    assert not window.recursive.isEnabled()
    assert window.file_path.text() == str(first)
    with patch("app.main_window.QFileDialog.getExistingDirectory", return_value=str(nested.parent)):
        click(qtbot, window, "Add Folder")
        qtbot.waitUntil(lambda: window.scanner is None)
    assert window.mode.currentIndex() == 1
    assert window.input_stack.currentIndex() == 1
    assert window.recursive.isEnabled()
    assert [job.source for job in window.jobs.values()] == [first, nested]


def test_remove_selected_before_start_and_capture_progress(window, qtbot, tmp_path):
    window.show()
    first, second = [make_file(tmp_path, name) for name in ("one.mp4", "two.mp4")]
    window.add_sources(tmp_path, [first, second])
    window.table.selectRow(0)
    click(qtbot, window, "Remove Selected")
    assert list(window.jobs) == [1]
    assert window.table.item(0, 1).text() == "1"
    calls = []

    def run(worker):
        assert worker.source == second
        for stage, value in (("Extracting Audio", 2), ("Transcribing ZH", 15),
                             ("Translating → KM", 61), ("Rendering Video", 83)):
            calls.append((stage, value))
            worker.progress.emit(stage, value)
        review = project_path(worker.base)
        save_project(review, worker.source, [Cue(0, 500, "你好", "សួស្តី")])
        worker.succeeded.emit(Result((), review))

    with patch("app.workers.FileWorker.run", run):
        click(qtbot, window, "Start Translation")
        qtbot.waitUntil(lambda: window.worker is None)
    assert window.jobs[1].state == "Completed"
    assert window.table.cellWidget(0, 5).value() == 100
    assert window.overall.value() == 100
    assert len(calls) == 4


def test_failed_retry_and_subtitle_editor_round_trip(window, qtbot, tmp_path):
    window.show()
    source = make_file(tmp_path, "lecture.mp4")
    window.add_sources(tmp_path, [source])
    with patch("app.media_pipeline.Pipeline.run", side_effect=RuntimeError("offline provider")):
        window.start()
        qtbot.waitUntil(lambda: window.worker is None)
    assert window.jobs[0].state == "Failed"
    assert window.jobs[0].error == "offline provider"

    def success(_pipeline, source, base, edited):
        review = project_path(base)
        save_project(review, source, edited or [Cue(0, 1000, "你好", "សួស្តី")])
        return Result((), review)

    with patch("app.media_pipeline.Pipeline.run", autospec=True, side_effect=success) as pipeline:
        click(qtbot, window, "Retry Failed")
        qtbot.waitUntil(lambda: window.worker is None)
        window.open_review(0)
        assert window.tabs.currentWidget() is window.editor
        window.editor.table.item(0, 1).setText("00:00:00,250")
        window.editor.table.item(0, 4).setText("ជំរាបសួរ")
        click(qtbot, window, "Re-Render Video with Edited Subtitles")
        qtbot.waitUntil(lambda: window.worker is None)
    assert pipeline.call_args.args[-1] == [Cue(250, 1000, "你好", "ជំរាបសួរ")]
    assert load_project(window.jobs[0].review, source) == [Cue(250, 1000, "你好", "ជំរាបសួរ")]
    assert not window.editor.dirty


def test_pause_and_cancel_pending_and_active(window, qtbot, tmp_path):
    paths = [make_file(tmp_path, name) for name in ("one.mp4", "two.mp4")]
    window.add_sources(tmp_path, paths)
    reached, continue_work = Event(), Event()

    def run(pipeline, source, base, edited):
        reached.set()
        assert continue_work.wait(4)
        pipeline.control.checkpoint()

    with patch("app.media_pipeline.Pipeline.run", autospec=True, side_effect=run):
        window.start()
        try:
            qtbot.waitUntil(reached.is_set)
            window.toggle_pause()
            assert window.worker.control.paused
            assert len(window.pending) == 1
            window.cancel_all()
        finally:
            continue_work.set()
        qtbot.waitUntil(lambda: window.worker is None)
    assert {job.state for job in window.jobs.values()} == {"Cancelled"}


def test_queue_filters_select_visible_and_preview_output(window, qtbot, tmp_path):
    first = make_file(tmp_path, "one.srt")
    second = make_file(tmp_path, "two.srt")
    window.show()
    window.add_sources(tmp_path, [first, second])
    window.queue_search.setText("two")
    assert window.table.isRowHidden(0)
    assert window.checked_keys() == [1]
    click(qtbot, window, "Deselect Listed")
    assert window.checked_keys() == []
    assert window.table.item(0, 0).checkState() == Qt.CheckState.Checked
    click(qtbot, window, "Select Listed")
    window.output_path.setText(str(tmp_path / "exports"))
    assert str(tmp_path / "exports") in window.output_preview.text()
    window.export_preset.setCurrentText("Subtitles Only")
    assert {key for key, control in window.output_options.items() if control.isChecked()} == {"khmer", "bilingual"}
    window.output_options["soft"].setChecked(True)
    assert window.export_preset.currentText() == "Custom Exports"


def test_subtitle_search_shows_khmer_preview_and_retains_all_cues(window, tmp_path):
    source = make_file(tmp_path, "lesson.srt")
    window.add_sources(tmp_path, [source])
    cues = [Cue(0, 1000, "你好", "សួស្តី"), Cue(1000, 2000, "谢谢", "អរគុណ")]
    editor = window.editor
    editor.populate(window.jobs[0], cues)
    editor.search.setText("អរគុណ")
    assert editor.table.isRowHidden(0)
    assert editor.table.currentRow() == 1
    assert editor.preview.text() == "អរគុណ"
    assert editor.collect() == cues


def test_activity_log_is_a_reusable_live_window(window, qtbot):
    window.show()
    window.log("Before opening")
    click(qtbot, window, "Activity Log")
    assert window.activity.isVisible() and not window.activity.isModal()
    window.log("While open")
    assert "Before opening" in window.activity.output.toPlainText()
    assert "While open" in window.activity.output.toPlainText()
    window.activity.close()


def test_language_switch_and_file_monitor_use_only_their_job(window, qtbot, tmp_path):
    first = make_file(tmp_path, "lesson.srt")
    second = make_file(tmp_path, "other.srt")
    window.add_sources(tmp_path, [first, second])
    window.target_language.setCurrentIndex(window.target_language.findData("en"))
    window.toggle_pause()
    window.start(keys=[0])
    assert window.pending[0][1].target_language == "en"
    assert window.jobs[0].pair == ("zh", "en")
    window.show()
    view = window.table.cellWidget(0, 6).findChild(QPushButton)
    qtbot.mouseClick(view, Qt.MouseButton.LeftButton)
    monitor = window.job_monitors[0]
    assert monitor.isVisible() and not monitor.isModal()
    assert "Chinese → English" in monitor.state.text()
    window.record(0, "Translating → EN", 60)
    window.record(1, "Translating → KM", 25)
    assert monitor.progress.value() == 60
    assert "Translating → KM" not in monitor.log.toPlainText()
    monitor.close()
    window.cancel_all()


def test_settings_wrap_long_provider_values_on_narrow_windows(window, qtbot):
    from app.widgets.settings_dialog import SettingsDialog

    dialog = SettingsDialog(window.settings, parent=window)
    qtbot.addWidget(dialog)
    endpoint = "https://example.org/" + "very-long-model-deployment/" * 5 + "v1"
    dialog.resize(420, 590)
    dialog.endpoint.setText(endpoint)
    dialog.show()
    qtbot.waitUntil(lambda: dialog.endpoint.height() > 34)
    assert dialog.endpoint.text() == endpoint
    assert dialog.engine.currentText() == window.settings.engine


def test_monitor_shows_steps_real_counts_and_provider_wait(window, qtbot, tmp_path):
    source = make_file(tmp_path, "sample.srt")
    window.add_sources(tmp_path, [source])
    window.current_id = 0
    window.open_monitor(0)
    monitor = window.job_monitors[0]
    window.record(0, "Transcribing", 12)
    window.on_activity("Loading Whisper base", -1, -1)
    assert monitor.busy.isVisible()
    assert "2. Transcribe\nIn progress" == monitor.steps[1][2].text()

    window.record(0, "Translating → KM", 56)
    window.on_activity("Translating subtitle cues", 3, 11)
    assert not monitor.busy.isVisible()
    assert "3/11" in monitor.detail.text()
    assert monitor.progress.value() == 56

    window.log_job("Provider rate limit. Retrying in 10s (1/2).")
    assert monitor.busy.isVisible()
    assert "Retrying in 10s" in monitor.detail.text()
    window.record(0, "Failed", 56, "Rate limited")
    assert not monitor.busy.isVisible()
    assert monitor.steps[2][2].text().endswith("Failed")
    window.current_id = None
    monitor.close()
