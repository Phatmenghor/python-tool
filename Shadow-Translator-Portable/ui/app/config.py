"""Settings and deterministic, portable output paths."""
from dataclasses import asdict, dataclass, field
from hashlib import blake2s
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

from .languages import DEFAULT_PAIR, LANGUAGES, narration_voice, review_suffix

VIDEO = {".mp4", ".mkv", ".mov", ".avi", ".webm"}
AUDIO = {".mp3", ".wav", ".m4a"}
SUPPORTED = VIDEO | AUDIO | {".srt"}
MODELS = ("tiny", "base", "small", "medium", "large-v3")
VOICES = ("km-KH-PisethNeural", "km-KH-SreymomNeural")
VARIANTS = ("Auto-Detect Chinese", "Simplified Chinese", "Traditional Chinese")
GOOGLE_ENGINE = "Google Translate (Free · may rate-limit)"
OLLAMA_ENGINE = "Local Ollama (Free, Offline)"
OFFLINE_ENGINE = "Offline NLLB (Local Model)"
OLLAMA_ENDPOINT = "http://localhost:11434/v1"
ENGINES = (OFFLINE_ENGINE, OLLAMA_ENGINE, GOOGLE_ENGINE)
FONTS = ("Kantumruy Pro", "Noto Sans Khmer", "Khmer OS", "Khmer Sangam MN", "Leelawadee UI")
OUTPUT_FOLDER = "translated"


@dataclass
class Style:
    font: str = "Noto Sans Khmer"
    size: int = 40
    color: str = "#FFFFFF"
    outline: int = 3
    shadow: int = 1
    margin: int = 40

    def validate(self):
        if not self.font.strip() or any(char in self.font for char in ",\r\n"):
            raise ValueError("Choose a valid subtitle font family.")
        if not re.fullmatch(r"#[0-9A-Fa-f]{6}", self.color):
            raise ValueError("Select a subtitle text color.")
        for value, limits in ((self.size, (12, 120)), (self.outline, (0, 12)),
                              (self.shadow, (0, 12)), (self.margin, (0, 300))):
            if type(value) is not int or not limits[0] <= value <= limits[1]:
                raise ValueError("A subtitle style setting is outside its supported range.")


@dataclass
class Settings:
    input_file: str = ""
    input_folder: str = ""
    output_folder: str = ""
    batch: bool = False
    recursive: bool = True
    mirror: bool = True
    source_language: str = DEFAULT_PAIR[0]
    target_language: str = DEFAULT_PAIR[1]
    variant: str = VARIANTS[0]
    model: str = "base"
    engine: str = OFFLINE_ENGINE
    llm_model: str = ""
    voice: str = VOICES[0]
    hard: bool = True
    soft: bool = False
    chinese: bool = False
    khmer: bool = True
    bilingual: bool = True
    dubbing: bool = False
    docker_voiceover: bool = True
    geometry: str = ""
    style: Style = field(default_factory=Style)


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as handle:
            temp = Path(handle.name)
            json.dump(value, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        temp.replace(path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


class Config:
    def __init__(self, path=None):
        self.path = Path(path) if path else Path.home() / ".shadow_translator" / "config.json"

    def load(self):
        settings = Settings()
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return settings
        if not isinstance(data, dict):
            return settings
        for name, default in asdict(settings).items():
            if name != "style" and type(data.get(name)) is type(default):
                setattr(settings, name, data[name])
        if isinstance(data.get("style"), dict):
            style = Style(**{name: data["style"][name] for name, default in asdict(Style()).items()
                             if type(data["style"].get(name)) is type(default)})
            try:
                style.validate()
                settings.style = style
            except ValueError:
                pass
        if settings.engine not in ENGINES:
            settings.llm_model = ""
        for name, choices, default in (
            ("model", MODELS, "base"), ("engine", ENGINES, OFFLINE_ENGINE),
            ("variant", VARIANTS, VARIANTS[0]),
        ):
            if getattr(settings, name) not in choices:
                setattr(settings, name, default)
        if settings.source_language not in (*LANGUAGES, "auto"):
            settings.source_language = DEFAULT_PAIR[0]
        if settings.target_language not in LANGUAGES:
            settings.target_language = DEFAULT_PAIR[1]
        settings.voice = narration_voice(settings)
        return settings

    def save(self, settings):
        write_json(self.path, asdict(settings))


def safe_component(text, limit=90):
    value = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", text).strip(" .")
    if re.fullmatch(r"(?i)(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])", value.split(".")[0]):
        value = "_" + value
    return value.encode("utf-8")[:limit].decode("utf-8", "ignore").rstrip(" .") or "_"


def path_hash(text):
    return blake2s(text.encode("utf-8"), digest_size=5).hexdigest()


def portable_component(text):
    safe = safe_component(text)
    return safe if safe == text else f"{safe}-{path_hash(text)}"


def scan_inputs(source, *, batch=False, recursive=True, excluded=None):
    source = Path(source).expanduser().resolve()
    if not batch:
        if not source.is_file() or source.suffix.lower() not in SUPPORTED:
            raise ValueError("Select an existing supported video, audio, or SRT file.")
        return [source]
    if not source.is_dir():
        raise ValueError("Select an existing input folder.")
    excluded = Path(excluded).expanduser().resolve() if excluded else None
    if excluded == source:
        raise ValueError("Choose an output folder different from the input folder.")
    files = []

    def on_error(error):
        raise error

    for folder, directories, names in os.walk(source, onerror=on_error):
        directory = Path(folder)
        directories[:] = [name for name in directories if recursive and name.casefold() not in {OUTPUT_FOLDER, "translated_khmer"}
                          and not (directory / name).is_symlink() and (directory / name).resolve() != excluded]
        for name in names:
            path = directory / name
            if path.suffix.lower() in SUPPORTED and not path.is_symlink() and path.is_file():
                files.append(path)
    return sorted(files, key=lambda item: (item.relative_to(source).as_posix().casefold(), str(item)))


def output_base(source, input_root, output_root=None, mirror=True, pair=DEFAULT_PAIR):
    source = Path(source).resolve()
    input_root = Path(input_root).resolve()
    root = Path(output_root).expanduser().resolve() if output_root else input_root / OUTPUT_FOLDER
    if not output_root and not root.exists() and (input_root / "translated_khmer").is_dir():
        root = input_root / "translated_khmer"
    relative = source.relative_to(input_root)
    parents = [portable_component(part) for part in relative.parts[:-1]] if mirror else []
    # Include the input extension and a stable discriminator for flattened subfolders.
    name = portable_component(source.name)
    if not mirror and relative.parent != Path("."):
        name = f"{name}-{path_hash(relative.as_posix())}"
    target = root.joinpath(*parents, name)
    suffix = review_suffix(pair)
    artifacts = (suffix, review_suffix(DEFAULT_PAIR), suffix.removesuffix(".json") + ".working.json")
    for ending in dict.fromkeys(artifacts):
        review = target.with_name(target.name + ending)
        try:
            owner = json.loads(review.read_text(encoding="utf-8")).get("source")
        except (OSError, ValueError, AttributeError):
            continue
        if owner and owner != str(source):
            target = target.with_name(f"{target.name}-{path_hash(str(source))}")
            break
    if not target.resolve().is_relative_to(root.resolve()):
        raise ValueError("The output path resolves outside the chosen output folder.")
    return target
