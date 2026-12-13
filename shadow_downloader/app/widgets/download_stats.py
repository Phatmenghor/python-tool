"""Download counts and progress shared by the profile list and detail windows."""
from dataclasses import dataclass

from ..workers import ACTIVE, TERMINAL

SAVED = {"Completed", "Skipped (Exists)"}


@dataclass(frozen=True)
class DownloadStats:
    videos: int = 0
    queued: int = 0
    saved: int = 0
    processed: int = 0
    failed: int = 0
    cancelled: int = 0
    speed: float = 0.0
    percent: int = 0


def download_stats(videos):
    batch = [video for video in videos if video.status in ACTIVE | TERMINAL]
    points = sum(100 if video.status in SAVED else video.progress if video.status in ACTIVE else 0
                 for video in batch)
    return DownloadStats(
        videos=len(videos),
        queued=len(batch),
        saved=sum(video.status in SAVED for video in batch),
        processed=sum(video.status in TERMINAL for video in batch),
        failed=sum(video.status == "Failed" for video in batch),
        cancelled=sum(video.status == "Cancelled" for video in batch),
        speed=sum(video.speed for video in batch),
        percent=min(100, points // len(batch)) if batch else 0,
    )
