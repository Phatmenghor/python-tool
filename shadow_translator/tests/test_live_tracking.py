from app.main_window import Job
from app.widgets.progress import batch_progress


def test_batch_uses_duration_and_holds_partial_work_on_failure(tmp_path):
    jobs = {i: Job(tmp_path / f"{i}.mp4", tmp_path, 20, duration=d) for i, d in enumerate((10, 90))}
    batch = {0: ("Completed", 100), 1: ("Failed", 20)}
    assert batch_progress(batch, jobs) == 28
    jobs[1].duration = 0
    assert batch_progress(batch, jobs) == 60
    batch[1] = ("Saving Files", 100)
    assert batch_progress(batch, jobs) < 100


def test_cached_monitor_restores_and_log_filter_is_reversible(window, qtbot, tmp_path):
    source = tmp_path / "movie.webm"
    source.touch()
    window.add_sources(tmp_path, [source])
    window.current_id = 0
    window.on_progress("Preparing Docker", 0)
    window.log_job("Using cached transcription")
    window.log_job("Using saved translation")
    window.on_progress("Synthesizing Voice", 0)
    window.on_activity("Generating translated narration", 4, 115)
    window.open_monitor(0)
    window.job_monitors[0].close()
    window.open_monitor(0)
    monitor = window.job_monitors[0]
    assert monitor.timeline.item(3, 1).text() == "Cached"
    assert monitor.timeline.item(4, 1).text() == "Cached"
    assert monitor.timeline.item(6, 3).text() == "3.5%"
    assert monitor.progress.value() == 0
    window.activity.search.setText("saved translation")
    assert "Using cached" not in window.activity.output.toPlainText()
    window.activity.search.clear()
    assert "Using cached" in window.activity.output.toPlainText()
    window.log_job("error token=neverprint")
    assert "neverprint" not in window.activity.output.toPlainText()
    window.current_id = None


def test_log_matches_monitor_before_first_ten_percent(window, tmp_path):
    source = tmp_path / "movie.webm"
    source.touch()
    window.add_sources(tmp_path, [source])
    window.current_id = 0
    try:
        window.on_progress("Translating → KM", 0)
        for n in (0, 1, 2, 2):
            window.on_activity("Translating subtitle cues", n, 112)
        text = window.activity.output.toPlainText()
        assert "1/112 translated" in text
        assert text.count("2/112 translated") == 1
        window.on_progress("Synthesizing Voice", 0)
        for n in (0, 1, 2):
            window.on_activity("Generating translated narration", n, 112)
        assert "Generating translated narration · 2/112" in window.activity.output.toPlainText()
    finally:
        window.current_id = None
