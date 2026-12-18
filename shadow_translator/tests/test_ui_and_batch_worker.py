import json
from pathlib import Path
from threading import Event
import time
from unittest.mock import MagicMock, patch

import pytest

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QPushButton

from app.config import GOOGLE_ENGINE, OFFLINE_ENGINE, OLLAMA_ENGINE, VARIANTS
from app.media_pipeline import MediaInfo, Result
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
    assert sum(control.text() == "Logs" for control in window.findChildren(QPushButton)) == 1
    click(qtbot, window, "Logs")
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
    model = "long-model-name-" * 14
    dialog.engine.setCurrentText(OLLAMA_ENGINE)
    dialog.resize(420, 590)
    dialog.llm_model.setText(model)
    dialog.show()
    qtbot.waitUntil(lambda: dialog.llm_model.height() > 34)
    assert dialog.llm_model.text() == model
    assert dialog.engine.currentText() == OLLAMA_ENGINE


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


@pytest.mark.parametrize("action,initial_source", [
    ("Retry Failed", "auto"), ("Start Translation", "auto"), ("Retry Failed", "zh"),
])
def test_gui_reuses_failed_transcript_after_settings_change(window, qtbot, tmp_path, action, initial_source):
    window.show()
    source = make_file(tmp_path, "lecture.mp4")
    window.add_sources(tmp_path, [source])
    window.apply_export_preset("Subtitles Only")
    window.settings.engine = GOOGLE_ENGINE
    window.source_language.setCurrentIndex(window.source_language.findData(initial_source))
    provider = MagicMock()
    provider.translate.side_effect = ["old translation", RuntimeError("HTTP 429")]
    words = [{"start": 0, "end": 500, "text": "你好"}]
    with patch.object(window.whisper, "transcribe", return_value=(
        [Cue(0, 500, "你好"), Cue(500, 1000, "再见")], words,
    )) as whisper, patch("app.media_pipeline.FFmpeg") as ffmpeg, patch(
        "app.media_pipeline.create_translator", return_value=provider,
    ):
        ffmpeg.return_value.probe.return_value = MediaInfo(1, True, True)
        click(qtbot, window, "Start Translation")
        qtbot.waitUntil(lambda: window.worker is None)
    whisper.assert_called_once()
    job = window.jobs[0]
    assert job.state == "Failed"
    assert job.error == "HTTP 429"
    if initial_source == "auto":
        if action == "Start Translation":
            # Reproduce the format written by the build that produced the 429 checkpoint.
            checkpoint = job.review.with_suffix(".working.json")
            saved = json.loads(checkpoint.read_text(encoding="utf-8"))
            saved["fingerprint"].append(saved.pop("translation")[2])
            del saved["asr_language"]
            checkpoint.write_text(json.dumps(saved), encoding="utf-8")
        window.settings.engine = OFFLINE_ENGINE
        window.source_language.setCurrentIndex(window.source_language.findData("zh"))
    else:
        window.variant.setCurrentIndex(VARIANTS.index("Simplified Chinese"))
    provider.translate.reset_mock(side_effect=True)
    provider.translate.return_value = "សួស្តី" * 4
    with patch.object(window.whisper, "transcribe", side_effect=AssertionError("already transcribed")) as whisper, patch(
        "app.media_pipeline.create_translator", return_value=provider,
    ):
        click(qtbot, window, action)
        qtbot.waitUntil(lambda: window.worker is None)
    assert whisper.call_args_list == []
    assert job.state == "Completed"
    assert job.pair == ("zh", "km")
    assert [call.args[0] for call in provider.translate.call_args_list] == ["你好", "再见"]
    assert any("Reusing saved Whisper transcript" in note for note in job.notes)
    assert any("Review cue #1" in note for note in job.notes)
    assert json.loads(job.review.read_text(encoding="utf-8"))["words"] == words


def test_monitor_failure_buttons_follow_state(window, qtbot, tmp_path):
    source = make_file(tmp_path, "lecture.mp4")
    window.add_sources(tmp_path, [source])
    with patch.object(window, "edit_settings") as settings, patch.object(window, "start") as start:
        window.open_monitor(0)
        monitor = window.job_monitors[0]
        for state in ("Translating → KM", "Failed", "Cancelled", "Completed"):
            window.jobs[0].state = state
            monitor.refresh()
            recoverable = state in {"Failed", "Cancelled"}
            assert monitor.retry.isVisible() == recoverable
            assert monitor.settings.isVisible() == recoverable
            if recoverable:
                qtbot.mouseClick(monitor.retry, Qt.MouseButton.LeftButton)
                qtbot.mouseClick(monitor.settings, Qt.MouseButton.LeftButton)
        assert settings.call_count == 2
        assert start.call_count == 2
        start.assert_called_with([0], failed_only=True)
    monitor.close()


@pytest.mark.parametrize("dependencies,weights,status", [
    (False, False, "missing dependencies"),
    (True, False, "cache missing or incomplete"),
    (True, True, "ready"),
])
def test_offline_settings_reports_local_readiness(window, qtbot, dependencies, weights, status):
    from app.widgets.settings_dialog import SettingsDialog

    def cached(_model, filename):
        if filename in {"config.json", "tokenizer.json"} or (filename == "pytorch_model.bin" and weights):
            return "/local/cache/" + filename
        return None

    with patch("app.translator_engine.find_spec", return_value=object() if dependencies else None), patch(
        "huggingface_hub.try_to_load_from_cache", side_effect=cached,
    ) as lookup:
        dialog = SettingsDialog(window.settings, window)
        qtbot.addWidget(dialog)
        dialog.engine.setCurrentText(OFFLINE_ENGINE)
        assert status in dialog.offline_help.text()
        assert lookup.called == dependencies


def test_logs_show_live_stage_cue_counts_and_terminal_state(window, qtbot, tmp_path):
    source = make_file(tmp_path, "lesson.srt")
    window.add_sources(tmp_path, [source])
    window.show()
    click(qtbot, window, "Logs")
    window.current_id = 0
    window.started = time.monotonic()
    window.on_progress("Preparing Docker", 1)
    window.on_activity("Starting Docker", -1, -1)
    assert window.activity.busy.isVisible()
    window.on_progress("Translating → KM", 58)
    window.on_activity("Translating subtitle cues", 4, 10)
    assert window.activity.progress.value() == 58
    assert "Translate\nIn progress" == window.activity.steps[2].text()
    assert "4/10 translated (40.0%)" in window.activity.detail.text()
    assert "6 remaining · Current cue #5" in window.activity.cues.text()
    window.open_monitor(0)
    monitor = window.job_monitors[0]
    assert monitor.cues.text() == window.activity.cues.text()
    assert "4/10 cues" in window.table.cellWidget(0, 5).format()
    monitor.close()
    assert "lesson.srt · Translating → KM · 58%" in window.activity.output.toPlainText()
    assert "Translating subtitle cues · 4/10" in window.activity.output.toPlainText()
    assert not window.activity.busy.isVisible()
    window.record(0, "Completed", 100)
    assert window.activity.progress.value() == 100
    assert window.activity.steps[2].text() == "Translate\nDone"
    assert "Completed" in window.activity.file.text()
    window.current_id = None


def test_per_file_monitor_pause_resume_cancel_and_remove(window, qtbot, tmp_path):
    files = [make_file(tmp_path, name) for name in ("active.mp4", "queued.mp4")]
    window.add_sources(tmp_path, files)
    reached, finish_work = Event(), Event()

    def run(pipeline, source, base, edited):
        reached.set()
        assert finish_work.wait(4)
        pipeline.control.checkpoint()

    with patch("app.media_pipeline.Pipeline.run", autospec=True, side_effect=run):
        window.start()
        try:
            qtbot.waitUntil(reached.is_set)
            window.open_monitor(0)
            active = window.job_monitors[0]
            qtbot.mouseClick(active.pause, Qt.MouseButton.LeftButton)
            assert active.pause.text() == "Resume"
            assert window.worker.control.paused
            assert not window.paused
            qtbot.mouseClick(active.pause, Qt.MouseButton.LeftButton)
            assert not window.worker.control.paused
            assert not active.remove.isVisible()
            window.open_monitor(1)
            queued = window.job_monitors[1]
            qtbot.mouseClick(queued.cancel, Qt.MouseButton.LeftButton)
            assert window.jobs[1].state == "Cancelled"
            assert not window.worker.control.cancelled
            qtbot.mouseClick(queued.remove, Qt.MouseButton.LeftButton)
            assert 1 not in window.jobs and files[1].exists()
            qtbot.mouseClick(active.cancel, Qt.MouseButton.LeftButton)
            assert "Cancelling" in active.state.text()
        finally:
            finish_work.set()
        qtbot.waitUntil(lambda: window.worker is None)
    assert window.jobs[0].state == "Cancelled"
    assert active.remove.isVisible()
    qtbot.mouseClick(active.remove, Qt.MouseButton.LeftButton)
    assert not window.jobs and files[0].exists()


def test_log_groups_cue_warnings_but_preserves_details(window, qtbot, tmp_path):
    source = make_file(tmp_path, "lesson.srt")
    window.add_sources(tmp_path, [source])
    window.current_id = 0
    window.log_job("Review cue #2: possible repeated phrase.")
    window.log_job("Subtitle review: 1 of 3 cues flagged.")
    window.open_activity_log()
    assert "1 of 3 cues flagged" in window.activity.output.toPlainText()
    assert "Review cue #2" not in window.activity.output.toPlainText()
    assert "Review cue #2" in "\n".join(line for line, _ in window.activity.entries)
    window.activity.review_details.setChecked(True)
    assert "Review cue #2" in window.activity.output.toPlainText()
    window.activity.close()
    window.current_id = None


def test_import_translated_srt_preserves_source_and_timing(window, tmp_path):
    source = make_file(tmp_path, "lesson.webm")
    window.add_sources(tmp_path, [source])
    editor = window.editor
    editor.populate(window.jobs[0], [Cue(0, 1000, "你想吃我們嗎", "old")])
    corrected = tmp_path / "corrected.km.srt"
    text = "តើឯងចង់ស៊ីពួកយើងមែនទេ?"
    corrected.write_text(f"1\n00:00:00,000 --> 00:00:01,000\n{text}\n", encoding="utf-8")
    with patch("app.widgets.subtitle_editor.QFileDialog.getOpenFileName", return_value=(str(corrected), "")):
        editor.import_translation()
    assert editor.collect() == [Cue(0, 1000, "你想吃我們嗎", text)]
    assert editor.dirty
    editor.dirty = False


def test_live_voice_render_and_save_progress(window, qtbot, tmp_path):
    window.add_sources(tmp_path, [make_file(tmp_path, "movie.mp4")])
    window.current_id = 0
    window.open_monitor(0)
    monitor = window.job_monitors[0]
    window.activity.open_window()
    window.on_progress("Synthesizing Voice", 75)
    window.on_activity("Generating translated narration", 29, 115)
    assert "29/115 cues" in window.table.cellWidget(0, 5).format()
    for panel in (monitor, window.activity):
        assert panel.stage_progress.value() == 25
        assert panel.progress.value() == 75
        assert "Current cue #30" in panel.cues.text()
    window.on_progress("Rendering Video", 84)
    assert not monitor.stage_progress.isVisible()
    assert "Voice" not in monitor.detail.text()
    window.on_activity("Rendering output 1 of 1", 90, 300)
    assert monitor.stage_progress.value() == 30
    assert "1:30 / 5:00" in window.activity.detail.text()
    assert "Voice\nDone" in monitor.steps[3][2].text()
    assert "Render\nIn progress" in monitor.steps[4][2].text()
    window.on_progress("Saving Files", 99)
    window.on_activity("Saving output files", 1, 1)
    assert monitor.progress.value() == 99
    assert monitor.stage_progress.value() == 100
    window.on_progress("Completed", 100)
    assert not monitor.stage_progress.isVisible()
    assert not window.activity.stage_progress.isVisible()
    window.current_id = None


def test_eta_uses_only_work_since_resume_and_resets_per_stage():
    from app.widgets.progress import WorkProgress

    work = WorkProgress()
    work.record("Translating subtitle cues", 100, 115, 5)
    assert "ETA" not in work.timing(8)
    work.record("Translating subtitle cues", 103, 115, 11)
    assert "30.0 cues/min" in work.timing(11)
    assert "ETA ≈ 0:24" in work.timing(11)
    work.record("Rendering output 1 of 1", 0, 120, 12)
    assert "ETA" not in work.timing(12)
    assert "Last update 6s ago" in work.timing(18)
    work.record("Rendering output 1 of 1", 30, 120, 27)
    assert "2.00× playback" in work.timing(27)
