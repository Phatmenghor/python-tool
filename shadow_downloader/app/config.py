"""Persistent preferences, portable filenames, and download history."""
import json
import os
import re
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from string import Formatter
from tempfile import NamedTemporaryFile
from threading import Lock

CREATOR_TEMPLATE = "{Platform}/{Creator_Handle}/{Upload_Date}_{Sanitized_Title}_{ID}.{ext}"
DEFAULT_TEMPLATE = "{Platform}/{Source_Profile}/{Upload_Date}_{Sanitized_Title}_{ID}.{ext}"
QUALITIES = ["Best Available (4K/1080p)", "1080p MP4", "720p MP4", "Audio Only MP3", "Audio Only M4A"]
DEFAULT_TABS = ["TikTok", "Instagram", "YouTube", "X / Twitter", "Facebook"]
FIELDS = {"Platform", "Creator_Handle", "Source_Profile", "Upload_Date", "Sanitized_Title", "ID", "ext"}
BROWSERS = ["None", "Chrome", "Edge", "Brave", "Firefox", "Safari"]


def sanitize(value, limit=100):
    value = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(value)).strip(" .")
    if re.fullmatch(r"(?i)(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])", value.split(".")[0]):
        value = "_" + value
    # Bound UTF-8 bytes for APFS and other common filesystem limits.
    return value.encode("utf-8")[:limit].decode("utf-8", "ignore").rstrip(" .") or "_"


def validate_template(template):
    parts = template.split("/")
    if len(parts) > 6 or any(not part or part in {".", ".."} or "\\" in part or ":" in part for part in parts):
        raise ValueError("Use a relative template with up to six slash-separated components.")
    fields = []
    for _, name, spec, conversion in Formatter().parse(template):
        if name is not None:
            if name not in FIELDS or spec or conversion:
                raise ValueError("The template contains an unsupported field.")
            fields.append(name)
    if fields.count("ext") != 1 or not parts[-1].endswith(".{ext}") or "{ID}" not in parts[-1]:
        raise ValueError("The filename must contain {ID} and end in .{ext}.")


def output_template(root, template, **values):
    validate_template(template)
    fields = {name: sanitize(values.get(name) or "Unknown", 60) for name in FIELDS}
    fields["Source_Profile"] = sanitize(values.get("Source_Profile") or values.get("Creator_Handle") or "Unknown", 60)
    fields["ext"] = "SHADOWEXTTOKEN"
    parts = [sanitize(part.format_map(fields), 100) for part in template.split("/")[:-1]]
    stem = sanitize(template.split("/")[-1][:-6].format_map(fields), 150)
    path = Path(root).expanduser().resolve().joinpath(*parts, stem)
    if not path.resolve().is_relative_to(Path(root).expanduser().resolve()):
        raise ValueError("The output folder resolves outside the mapped root.")
    return str(path).replace("%", "%%") + ".%(ext)s"


@dataclass
class Settings:
    root: str = field(default_factory=lambda: str(Path.home() / "Downloads" / "Shadow"))
    template: str = DEFAULT_TEMPLATE
    concurrency: int = 2
    browser: str = "None"
    archive: bool = True
    browser_profile: str = ""
    font_size: int = 14
    wrap_titles: bool = True
    show_thumbnails: bool = True
    geometry: str = ""
    tabs: list = field(default_factory=lambda: DEFAULT_TABS.copy())
    active_tab: int = 0
    preferences: dict = field(default_factory=dict)
    quality: str = QUALITIES[0]
    prefer_clean: bool = True
    profiles: dict = field(default_factory=dict)
    output_layout_version: int = 1


def profile_download_options(settings, source):
    custom = settings.profiles.get(source)
    custom = custom if isinstance(custom, dict) else {}
    root = custom.get("root")
    template = custom.get("template")
    quality = custom.get("quality")
    clean = custom.get("prefer_clean")
    if isinstance(template, str):
        try:
            validate_template(template)
        except ValueError:
            template = None
    return replace(settings, root=root if isinstance(root, str) and root.strip() else settings.root,
                   template=template if isinstance(template, str) else settings.template,
                   quality=quality if quality in QUALITIES else settings.quality,
                   prefer_clean=clean if type(clean) is bool else settings.prefer_clean)


def profile_output_folder(settings, platform, profile):
    folders = settings.template.rsplit("/", 1)[0] if "/" in settings.template else ""
    names = {name for _, name, _, _ in Formatter().parse(folders) if name}
    if not names.issubset({"Platform", "Source_Profile"}):
        return Path(settings.root).expanduser()
    sample = output_template(settings.root, settings.template, Platform=platform, Source_Profile=profile, ID="preview")
    return Path(sample.replace("%%", "%")).parent


class Config:
    def __init__(self, path=None):
        self.path = Path(path) if path else Path.home() / ".shadow_downloader" / "config.json"

    def load(self):
        settings = Settings()
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return settings
        if not isinstance(raw, dict):
            return settings
        for key, default in asdict(settings).items():
            if type(raw.get(key)) is type(default):
                setattr(settings, key, raw[key])
        settings.tabs = list(dict.fromkeys(tab.strip() for tab in settings.tabs if isinstance(tab, str) and tab.strip()))
        settings.tabs = settings.tabs or DEFAULT_TABS.copy()
        settings.concurrency = max(1, min(5, settings.concurrency))
        if raw.get("output_layout_version", 0) == 0 and settings.template == CREATOR_TEMPLATE:
            settings.template = DEFAULT_TEMPLATE
        settings.quality = settings.quality if settings.quality in QUALITIES else QUALITIES[0]
        settings.font_size = max(12, min(20, settings.font_size))
        settings.browser = settings.browser if settings.browser in BROWSERS else "None"
        settings.root = settings.root.strip() or Settings().root
        try:
            validate_template(settings.template)
        except ValueError:
            settings.template = DEFAULT_TEMPLATE
        return settings

    def save(self, settings):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.path.parent, delete=False) as file:
            temporary = Path(file.name)
            try:
                json.dump(asdict(settings), file, indent=2, ensure_ascii=False)
                file.flush()
                os.fsync(file.fileno())
            except BaseException:
                file.close()
                temporary.unlink(missing_ok=True)
                raise
        try:
            temporary.replace(self.path)
        finally:
            temporary.unlink(missing_ok=True)
