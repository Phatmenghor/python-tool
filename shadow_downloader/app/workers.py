"""yt-dlp integration and cooperative background tasks."""
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
import re
import shutil
from threading import Condition
from urllib.parse import urlsplit

import yt_dlp
from PySide6.QtCore import QObject, QRunnable, Signal

from .config import output_template
from .platforms import MIXED_PLATFORMS, platform_name

QUALITIES = ["Best Available (4K/1080p)", "1080p MP4", "720p MP4", "Audio Only MP3", "Audio Only M4A"]
ACTIVE = {"Queued", "Downloading", "Merging"}
TERMINAL = {"Completed", "Skipped (Exists)", "Failed", "Cancelled"}


def valid_url(value):
    try:
        url = urlsplit(value)
        return url.scheme in {"https", "http"} and bool(url.hostname) and not url.username and not url.password
    except ValueError:
        return False


def parse_links(text):
    return list(dict.fromkeys(line.strip() for line in text.splitlines()
                              if line.strip() and not line.lstrip().startswith("#")))


def clipboard_links(text):
    links = []
    for line in parse_links(text):
        for candidate in re.findall(r"""https?://[^\s<>"“”]+""", line, flags=re.IGNORECASE):
            candidate = candidate.rstrip(".,;!…’")
            for opening, closing in (("(", ")"), ("[", "]"), ("{", "}")):
                while candidate.endswith(closing) and candidate.count(closing) > candidate.count(opening):
                    candidate = candidate[:-1]
            if valid_url(candidate):
                links.append(candidate)
    return list(dict.fromkeys(links))


def import_links(path):
    return parse_links(Path(path).read_text(encoding="utf-8-sig"))


def export_links(path, links):
    Path(path).write_text("".join(f"{link}\n" for link in dict.fromkeys(links)), encoding="utf-8")


def upload_date(info):
    value = info.get("upload_date") or info.get("release_date")
    try:
        if value:
            return datetime.strptime(value, "%Y%m%d").date()
        if info.get("timestamp") is not None:
            return datetime.fromtimestamp(info["timestamp"], timezone.utc).date()
    except (TypeError, ValueError, OverflowError, OSError):
        pass
    return None


@dataclass
class Video:
    url: str
    title: str
    id: str
    creator: str = ""
    uploaded: date | None = None
    duration: float | None = None
    views: int | None = None
    thumbnail: str = ""
    resolution: str = ""
    extractor: str = ""
    checked: bool = True
    status: str = "Ready"
    progress: int = 0
    speed: float = 0
    eta: float | None = None
    path: Path | None = None
    error: str = ""

    @classmethod
    def from_info(cls, info, fallback):
        url = next((url for url in (info.get("webpage_url"), info.get("original_url"), info.get("url"), fallback)
                    if isinstance(url, str) and valid_url(url)), fallback)
        return cls(url, info.get("title") or url, str(info.get("id") or ""),
                   info.get("uploader_id") or info.get("channel_id") or info.get("uploader") or "",
                   upload_date(info), info.get("duration"), info.get("view_count"), info.get("thumbnail") or "",
                   info.get("resolution") or (f'{info["height"]}p' if info.get("height") else ""),
                   info.get("extractor_key") or info.get("ie_key") or info.get("extractor") or "")


class Cancelled(Exception):
    pass


class TaskControl:
    def __init__(self):
        self.condition = Condition()
        self.paused = False
        self.cancelled = False

    def pause(self, paused):
        with self.condition:
            self.paused = paused
            self.condition.notify_all()

    def cancel(self):
        with self.condition:
            self.cancelled = True
            self.condition.notify_all()

    def checkpoint(self):
        with self.condition:
            self.condition.wait_for(lambda: self.cancelled or not self.paused)
            if self.cancelled:
                raise Cancelled()


class Events(QObject):
    video = Signal(object)
    progress = Signal(str, int, float, object)
    result = Signal(str, object, str)
    log = Signal(str)
    done = Signal()


class Logger:
    def __init__(self, signal):
        self.signal = signal

    def debug(self, message):
        if not message.startswith("[debug]"):
            self.signal.emit(message)

    info = debug
    warning = debug
    error = debug


def options(settings, events):
    opts = {"logger": Logger(events.log), "quiet": True, "no_warnings": False,
            "socket_timeout": 15, "retries": 2, "extractor_retries": 2, "fragment_retries": 2}
    if settings.browser != "None":
        browser = settings.browser.lower()
        profile = settings.browser_profile.strip()
        opts["cookiesfrombrowser"] = (browser, profile) if profile else (browser,)
    return opts


def fetch_options(start, end):
    opts = {"extract_flat": "in_playlist", "skip_download": True, "lazy_playlist": True}
    if start:
        opts["dateafter"] = start.strftime("%Y%m%d")
    if end:
        opts["datebefore"] = end.strftime("%Y%m%d")
    if start or end:
        opts["daterange"] = yt_dlp.utils.DateRange(opts.get("dateafter"), opts.get("datebefore"))
    return opts


def format_options(quality, clean, ffmpeg):
    if quality.startswith("Audio"):
        if not ffmpeg:
            raise ValueError("FFmpeg and FFprobe are required for audio extraction.")
        return {"format": "bestaudio/best", "postprocessors": [
            {"key": "FFmpegExtractAudio", "preferredcodec": quality.split()[-1].lower()}]}
    cap = {"1080p MP4": "[height<=1080]", "720p MP4": "[height<=720]"}.get(quality, "")
    combined = f"best{cap}[ext=mp4]/best{cap}" if clean or cap else "best"
    split = f"bestvideo{cap}[ext=mp4]+bestaudio[ext=m4a]" if clean or cap else "bestvideo+bestaudio"
    opts = {"format": f"{split}/{combined}" if ffmpeg else combined}
    if ffmpeg and (clean or cap):
        opts["merge_output_format"] = "mp4"
    if cap and ffmpeg:
        opts["postprocessors"] = [{"key": "FFmpegVideoConvertor", "preferedformat": "mp4"}]
    if cap and not ffmpeg:
        opts["format"] = f"best{cap}[ext=mp4]"
    return opts


class Worker(QRunnable):
    def __init__(self, settings, control=None):
        super().__init__()
        self.settings = settings
        self.control = control or TaskControl()
        self.events = Events()

    def run(self):
        try:
            self.execute()
        except Exception as error:
            if self.control.cancelled or isinstance(error, Cancelled):
                self.events.result.emit("Cancelled", None, "")
            else:
                self.events.log.emit(str(error))
                self.events.result.emit("Failed", None, str(error))
        finally:
            self.events.done.emit()


class FetchWorker(Worker):
    def __init__(self, settings, urls, start=None, end=None):
        super().__init__(settings)
        self.urls, self.start, self.end = urls, start, end

    def execute(self):
        base = options(self.settings, self.events)
        listing = fetch_options(self.start, self.end)
        for url in self.urls:
            self.control.checkpoint()
            if not valid_url(url):
                self.events.log.emit(f"Ignored invalid HTTP(S) URL: {url}")
                continue
            try:
                with yt_dlp.YoutubeDL(base | listing) as flat, yt_dlp.YoutubeDL(base | {"noplaylist": True}) as detail:
                    info = flat.extract_info(url, download=False)
                    if info:
                        self.emit_entries(info, url, detail)
            except Cancelled:
                raise
            except Exception as error:
                self.events.log.emit(f"{url}: {error}")

    def emit_entries(self, info, fallback, detail, depth=0):
        self.control.checkpoint()
        if "entries" in info:
            if depth < 10:
                ordered_uploads = (info.get("extractor_key") == "YoutubeTab"
                                   and str(info.get("id", "")).startswith("UU"))
                for entry in info["entries"] or ():
                    if entry:
                        uploaded = upload_date(entry)
                        if ordered_uploads and self.start and uploaded and uploaded < self.start:
                            break
                        uploaded = self.emit_entries(entry, fallback, detail, depth + 1)
                        if ordered_uploads and self.start and uploaded and uploaded < self.start:
                            break
            return
        video = Video.from_info(info, fallback)
        if info.get("_type") in {"url", "url_transparent"} and video.url != fallback:
            # Flat records often omit dates, dimensions and view counts.
            if not all((video.uploaded, video.resolution, video.thumbnail, video.views is not None,
                        video.duration is not None, video.creator)):
                try:
                    full = detail.extract_info(video.url, download=False, ie_key=info.get("ie_key"))
                    if full and "entries" not in full:
                        video = Video.from_info(info | {k: v for k, v in full.items() if v is not None}, video.url)
                except Exception as error:
                    self.events.log.emit(f"Metadata unavailable for {video.url}: {error}")
        if self.start and (not video.uploaded or video.uploaded < self.start):
            return video.uploaded
        if self.end and (not video.uploaded or video.uploaded > self.end):
            return video.uploaded
        if video.id or video.url != fallback or info.get("webpage_url"):
            self.events.video.emit(video)
        return video.uploaded


# Serializes identical items across tabs while allowing unrelated downloads in parallel.
_archive_gate = Condition()
_active_keys = set()


class DownloadWorker(Worker):
    def __init__(self, settings, video, platform, quality, clean, control=None):
        super().__init__(settings, control)
        self.video, self.platform, self.quality, self.clean = video, platform, quality, clean
        self.final_path = None

    def progress(self, info):
        self.control.checkpoint()
        if info["status"] == "downloading":
            total = info.get("total_bytes") or info.get("total_bytes_estimate")
            percent = min(99, int(100 * (info.get("downloaded_bytes") or 0) / total)) if total else 0
            self.events.progress.emit("Downloading", percent, info.get("speed") or 0, info.get("eta"))

    def postprocess(self, info):
        self.control.checkpoint()
        self.events.progress.emit("Merging", 99, 0, None)

    def capture_path(self, filename):
        self.final_path = Path(filename)

    def execute(self):
        if not valid_url(self.video.url):
            raise ValueError("Enter a valid HTTP(S) video URL.")
        root = Path(self.settings.root).expanduser().resolve()
        root.mkdir(parents=True, exist_ok=True)
        archive = root / "download_archive.txt"
        if self.settings.archive and archive.is_file() and self.video.extractor and self.video.id:
            known = {"extractor_key": self.video.extractor, "id": self.video.id}
            with yt_dlp.YoutubeDL({"download_archive": str(archive), "quiet": True}) as history:
                if history.in_download_archive(known):
                    self.events.result.emit("Skipped (Exists)", None, "")
                    return
        ffmpeg = shutil.which("ffmpeg") and shutil.which("ffprobe")
        opts = options(self.settings, self.events) | format_options(self.quality, self.clean, ffmpeg)
        self.events.progress.emit("Downloading", 0, 0, None)
        opts.update(noplaylist=True, windowsfilenames=True, continuedl=True, overwrites=False,
                    progress_hooks=[self.progress], postprocessor_hooks=[self.postprocess],
                    post_hooks=[self.capture_path])
        # Resolve canonical extractor/id even for metadata that came from a URL alias.
        with yt_dlp.YoutubeDL(options(self.settings, self.events) | {"noplaylist": True, "ignore_no_formats_error": True}) as probe:
            info = probe.extract_info(self.video.url, download=False)
            if not info or "entries" in info:
                raise ValueError("This link did not resolve to a single video.")
            identity = probe._make_archive_id(info)
        key = (root, identity or self.video.url)
        with _archive_gate:
            while key in _active_keys:
                if self.control.cancelled:
                    raise Cancelled()
                _archive_gate.wait(timeout=0.2)
            _active_keys.add(key)
        try:
            self.control.checkpoint()
            if self.settings.archive:
                opts["download_archive"] = str(archive)
            metadata = Video.from_info(info, self.video.url)
            platform = (platform_name(metadata.extractor, metadata.url)
                        if self.platform in MIXED_PLATFORMS else self.platform)
            if self.clean and metadata.extractor.lower() in {"tiktok", "douyin"} and not self.quality.startswith("Audio"):
                # Native extractors rank clean playback formats above watermarked download formats.
                opts["format_sort"] = ["hasvid", "preference", "res", "fps"]
            opts["outtmpl"] = {"default": output_template(
                root, self.settings.template, Platform=platform,
                Creator_Handle=metadata.creator or self.video.creator,
                Upload_Date=metadata.uploaded or self.video.uploaded,
                Sanitized_Title=metadata.title, ID=metadata.id or self.video.id)}
            with yt_dlp.YoutubeDL(opts) as engine:
                if self.settings.archive and engine.in_download_archive(info):
                    self.events.result.emit("Skipped (Exists)", None, "")
                    return
                engine.extract_info(self.video.url, download=True)
            if self.final_path is None or not self.final_path.is_file():
                raise RuntimeError("yt-dlp returned without a finished media file. Check the activity log.")
            self.events.progress.emit("Completed", 100, 0, None)
            self.events.result.emit("Completed", self.final_path, "")
        finally:
            with _archive_gate:
                _active_keys.discard(key)
                _archive_gate.notify_all()
