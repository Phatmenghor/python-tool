"""Measured stage counters, elapsed time and queue progress."""
from dataclasses import dataclass

from PySide6.QtWidgets import QProgressBar

STEPS = ("Prepare", "Transcribe", "Translate", "Voice", "Render", "Save")


def step_index(stage):
    if stage in {"Preparing input", "Preparing Docker", "Extracting Audio"}:
        return 0
    if stage.startswith("Transcribing"):
        return 1
    if stage.startswith(("Translating", "Reviewing")):
        return 2
    if stage in {"Synthesizing Voice", "Synchronizing Audio"}:
        return 3
    if stage == "Rendering Video":
        return 4
    if stage in {"Exporting Subtitles", "Saving Files", "Validating output"}:
        return 5
    return None



def job_step_states(job):
    active = job.last_step if job.state in {"Failed", "Cancelled"} else step_index(job.state)
    states = []
    for index in range(len(STEPS)):
        if (index == 1 and job.timeline.get(3, {}).get("status") == "Cached"
                or index == 2 and job.timeline.get(4, {}).get("status") == "Cached"
                or index == 3 and job.timeline.get(6, {}).get("status") == "Cached"):
            state = "Cached"
        elif index == active:
            if job.state in {"Failed", "Cancelled"}:
                state = job.state
            else:
                state = "Cancelling" if job.cancelling else "Paused" if job.paused else "In progress"
        elif index in job.steps:
            state = "Done"
        elif (active is not None and index < active) or job.state == "Completed":
            state = "Skipped"
        else:
            state = "Waiting"
        states.append(state)
    return states


def cue_progress_text(job):
    if job.work.label in {"Generating translated narration", "Synthesizing narration"} and job.work.total:
        remaining = job.work.total - job.work.done
        if remaining:
            return f"Voice · Current cue #{job.work.done + 1:,} · {remaining:,} remaining"
        return "Voice · All cues processed"
    if not job.cues_total or job.work.label == "Repairing flagged subtitles":
        return ""
    done, total = job.cues_done, job.cues_total
    detail = f"Translation: {done:,}/{total:,} cues ({done / total:.1%}) · {total - done:,} remaining"
    if job.state.startswith("Translating") and done < total:
        detail += f" · Current cue #{done + 1:,}"
    return detail


def format_elapsed(seconds):
    minutes, remaining = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02d}:{remaining:02d}" if hours else f"{minutes}:{remaining:02d}"


@dataclass
class WorkProgress:
    label: str = ""
    total: int = 0
    done: int = 0
    baseline: int = 0
    started: float = 0
    updated: float = 0

    def record(self, label, done, total, elapsed):
        done = max(0, min(done, total))
        if (label, total) != (self.label, self.total) or done < self.done:
            self.started, self.baseline = elapsed, done
        self.label, self.total, self.done, self.updated = label, total, done, elapsed

    @property
    def media(self):
        return self.label in {"Extracting audio", "Decoding audio", "Recognizing speech"} or self.label.startswith("Rendering output")

    @property
    def counts(self):
        if self.media:
            return f"{format_elapsed(self.done)} / {format_elapsed(self.total)}"
        return f"{self.done:,}/{self.total:,}"

    def summary(self):
        if self.total <= 0:
            return self.label
        suffix = " translated" if self.label == "Translating subtitle cues" else ""
        return f"{self.label} · {self.counts}{suffix} ({self.done / self.total:.1%})"

    def eta(self, elapsed):
        delta = self.done - self.baseline
        span = elapsed - self.started
        if self.total <= self.done or delta < 2 or span < 2 or self.label == "Saving output files":
            return None
        return max(1, round((self.total - self.done) * span / delta))

    def timing(self, elapsed):
        parts = [f"Elapsed {format_elapsed(elapsed)}"]
        delta = self.done - self.baseline
        span = elapsed - self.started
        eta = self.eta(elapsed)
        if eta is not None:
            speed = delta / span
            parts.append(f"{speed:.2f}× playback" if self.media else f"{60 * speed:.1f} cues/min")
            parts.append(f"Stage ETA ≈ {format_elapsed(eta)}")
        elif self.total > self.done:
            parts.append("Remaining Calculating...")
        if self.label and elapsed - self.updated >= 5:
            parts.append(f"Last update {int(elapsed - self.updated)}s ago")
        return " · ".join(parts)


def refresh_stage(bar, job):
    work = job.work
    visible = work.total > 0 and step_index(job.state) is not None
    bar.setVisible(visible)
    if visible:
        bar.setValue(100 * work.done // work.total)
        bar.setFormat(f"{work.label} · {work.done / work.total:.1%}")


class SmoothProgress(QProgressBar):
    """Paint the latest worker value immediately."""
    def __init__(self):
        super().__init__()
        self.setValue(0)


TIMELINE = ("Preparing", "Docker and models", "Audio extraction", "Whisper transcription",
            "Translation", "Translation review", "Voice generation", "Audio synchronization",
            "Video rendering", "Output validation", "Saving", "Completed")


def phase(state):
    for prefix, index in (("Preparing Docker", 1), ("Preparing", 0), ("Extracting", 2),
                          ("Transcribing", 3), ("Translating", 4), ("Reviewing", 5),
                          ("Synthesizing", 6), ("Synchronizing", 7), ("Rendering", 8),
                          ("Validating", 9), ("Saving", 10), ("Exporting", 10), ("Completed", 11)):
        if state.startswith(prefix):
            return index
    return None


def batch_progress(batch, jobs):
    # Duration is stable for a known playlist. Use bytes until all durations are available.
    duration = all(jobs[k].duration for k in batch)
    weights = {k: jobs[k].duration if duration else max(1, jobs[k].size) for k in batch}
    return int(sum(weights[k] * (100 if state == "Completed" else min(99, pct))
                   for k, (state, pct) in batch.items()) / (sum(weights.values()) or 1))
