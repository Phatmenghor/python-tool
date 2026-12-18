from io import StringIO
import json
from unittest.mock import Mock, patch

from app.config import Settings
from app.docker_worker import DockerControl, run_docker


def test_desktop_docker_worker_maps_exports_back_to_host(tmp_path):
    source = tmp_path / "clip.srt"
    source.touch()
    base = tmp_path / "exports" / "clip"
    events = [["progress", "Rendering Video", 80], ["activity", "Saving output files", 1, 1],
              ["result", ["clip.km.srt"], "clip.shadow.json"]]
    process = Mock(stdin=StringIO(), stdout=StringIO("\n".join(map(json.dumps, events))), returncode=0)
    worker = Mock(source=source, base=base, settings=Settings(), edited=None, control=DockerControl())
    with patch("app.docker_worker.DOCKER_PROJECT", str(tmp_path)), patch("app.docker_worker.subprocess.Popen") as popen:
        popen.return_value.__enter__.return_value = process
        run_docker(worker)
    request = json.loads(process.stdin.getvalue())
    assert request["source"] == str(source.resolve())
    assert request["filename"] == "clip.srt"
    assert f"{source.parent.resolve()}:/desktop/input:ro" in popen.call_args.args[0]
    assert [call.args for call in worker.progress.emit.call_args_list] == [
        ("Preparing Docker", 0), ("Rendering Video", 80),
    ]
    result, = worker.succeeded.emit.call_args.args
    assert result.files == (base.parent.resolve() / "clip.km.srt",)
    assert result.review == base.parent.resolve() / "clip.shadow.json"


def test_native_window_shows_auto_qwen_model(qtbot, config, monkeypatch):
    from app import main_window
    from app.widgets import settings_dialog

    monkeypatch.setenv("SHADOW_TRANSLATOR_QWEN_MODEL", "qwen3:8b")
    monkeypatch.setattr(main_window, "DOCKER_PROJECT", "/docker/project")
    monkeypatch.setattr(settings_dialog, "DOCKER_PROJECT", "/docker/project")
    window = main_window.MainWindow(config)
    qtbot.addWidget(window)
    dialog = settings_dialog.SettingsDialog(window.settings, window)
    qtbot.addWidget(dialog)
    assert window.docker_model_status.text() == "Qwen Auto · qwen3:8b"
    assert dialog.llm_model.text() == ""
    assert dialog.llm_model.placeholderText() == "Qwen Auto · qwen3:8b"


def test_export_mp4_reuses_auto_review_after_relaunch(qtbot, config, tmp_path, monkeypatch):
    from app import main_window
    from app.config import output_base
    from app.srt_utils import Cue, project_path, save_project

    monkeypatch.setattr(main_window, "DOCKER_PROJECT", "/docker/project")
    window = main_window.MainWindow(config)
    qtbot.addWidget(window)
    source = tmp_path / "movie.webm"
    source.touch()
    window.add_sources(tmp_path, [source])
    window.source_language.setCurrentIndex(window.source_language.findData("zh"))
    pair = ("auto", "km")
    base = output_base(source, tmp_path, window.output_path.text(), window.mirror.isChecked(), pair)
    review = project_path(base, pair)
    cues = [Cue(0, 500, "你好", "សួស្តី")]
    save_project(review, source, cues)
    with patch.object(window, "start") as start:
        window.export_selected_mp4()
    start.assert_called_once_with(keys=[0], edited=cues)
    assert window.jobs[0].pair == pair
    assert window.jobs[0].review == review


def test_retranslate_selected_queues_checked_completed_jobs(qtbot, config, tmp_path, monkeypatch):
    from app import main_window
    from PySide6.QtCore import Qt

    monkeypatch.setattr(main_window, "DOCKER_PROJECT", "/docker/project")
    window = main_window.MainWindow(config)
    qtbot.addWidget(window)
    sources = [tmp_path / f"{index}.webm" for index in range(3)]
    for path in sources:
        path.touch()
    window.add_sources(tmp_path, sources)
    for job in window.jobs.values():
        job.state = "Completed"
    window.table.item(1, 0).setCheckState(Qt.CheckState.Unchecked)
    with patch.object(window, "schedule"):
        window.retranslate_button.click()
    assert [key for key, _ in window.pending] == [0, 2]
    assert all(window.jobs[key].retranslate for key in (0, 2))
    assert window.jobs[1].state == "Completed"


def test_one_start_uses_matching_corrected_subtitles_per_video(qtbot, config, tmp_path, monkeypatch):
    from app import main_window
    from app.srt_utils import Cue

    project = tmp_path / "docker"
    reviewed = project / "output"
    reviewed.mkdir(parents=True)
    monkeypatch.setattr(main_window, "DOCKER_PROJECT", str(project))
    window = main_window.MainWindow(config)
    qtbot.addWidget(window)
    first, second = [tmp_path / name for name in ("first.webm", "second.webm")]
    for path in (first, second):
        path.touch()
    info = first.stat()
    cue = Cue(0, 500, "你好", "សួស្តី")
    (reviewed / "first.reviewed.auto-km.shadow.json").write_text(json.dumps({
        "source": str(first.resolve()), "source_fingerprint": [info.st_size, info.st_mtime_ns],
        "pair": ["auto", "km"], "cues": [vars(cue)],
    }), encoding="utf-8")
    window.add_sources(tmp_path, [first, second])
    with patch.object(window, "schedule"):
        window.start()
    assert [key for key, _ in window.pending] == [0, 1]
    assert window.jobs[0].edits == [cue]
    assert window.jobs[1].edits is None
    assert all(settings.dubbing for _, settings in window.pending)
