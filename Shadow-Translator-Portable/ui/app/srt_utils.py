"""SRT I/O, review projects, and ASS styling."""
from dataclasses import asdict, dataclass, replace
import json
from pathlib import Path
import re

from .config import Style, write_json

from .languages import DEFAULT_PAIR, review_suffix

TIME = re.compile(r"(\d{2,}):([0-5]\d):([0-5]\d)[,.](\d{3})")


@dataclass(frozen=True)
class Cue:
    start: int
    end: int
    chinese: str
    khmer: str = ""
    speaker: str = ""


def parse_time(value):
    match = TIME.fullmatch(value.strip())
    if not match:
        raise ValueError(f"Invalid timestamp: {value}")
    hour, minute, second, millisecond = map(int, match.groups())
    return ((hour * 60 + minute) * 60 + second) * 1000 + millisecond


def format_time(ms):
    if ms < 0:
        raise ValueError("Subtitle timestamps cannot be negative.")
    seconds, fraction = divmod(ms, 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{fraction:03d}"


def validate_cue(cue):
    if not isinstance(cue.start, int) or not isinstance(cue.end, int) or cue.start < 0 or cue.end <= cue.start:
        raise ValueError("Each subtitle must end after it starts.")
    if not isinstance(cue.chinese, str) or not isinstance(cue.khmer, str):
        raise ValueError("Subtitle text must be a string.")
    return cue


def read_srt(path):
    data = Path(path).read_bytes()
    text = data.decode("utf-16") if data.startswith((b"\xff\xfe", b"\xfe\xff")) else data.decode("utf-8-sig")
    cues = []
    for block in re.split(r"\r?\n[ \t]*\r?\n", text.strip()):
        lines = block.splitlines()
        if lines and lines[0].strip().isdigit():
            lines.pop(0)
        if not lines:
            continue
        times = re.fullmatch(r"\s*(\S+)\s*-->\s*(\S+)(?:\s+.*)?", lines[0])
        if not times or len(lines) < 2:
            raise ValueError(f"Invalid SRT cue {len(cues) + 1}.")
        cues.append(validate_cue(Cue(parse_time(times[1]), parse_time(times[2]), "\n".join(lines[1:]).strip())))
    if not cues:
        raise ValueError("The SRT file contains no subtitles.")
    return cues


def srt_text(cues, mode):
    if mode not in {"zh", "km", "zh-km"}:
        raise ValueError("Unknown subtitle language.")
    blocks = []
    for cue in cues:
        validate_cue(cue)
        lines = [cue.chinese] if mode == "zh" else [cue.khmer] if mode == "km" else [cue.chinese, cue.khmer]
        text = "\n".join(line for value in lines for line in value.splitlines() if line.strip())
        if text:
            blocks.append(f"{len(blocks) + 1}\n{format_time(cue.start)} --> {format_time(cue.end)}\n{text}\n")
    return "\n".join(blocks)


def write_srt(path, cues, mode):
    Path(path).write_text(srt_text(cues, mode), encoding="utf-8", newline="\n")


def project_path(base, pair=DEFAULT_PAIR):
    return base.with_name(base.name + review_suffix(pair))


def save_project(path, source, cues, words=()):
    write_json(path, {"source": str(source), "cues": [asdict(validate_cue(cue)) for cue in cues], "words": list(words)})


def load_project(path, source):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("source") != str(source) or not isinstance(data.get("cues"), list):
        raise ValueError("This review project does not match the input file.")
    return [validate_cue(Cue(**cue)) for cue in data["cues"]]


def edited_cue(cue, start, end, chinese, khmer):
    return validate_cue(replace(cue, start=parse_time(start), end=parse_time(end),
                                chinese=chinese.strip(), khmer=khmer.strip()))


def ass_time(ms, *, end=False):
    centiseconds = (ms + (9 if end else 0)) // 10
    seconds, part = divmod(centiseconds, 100)
    minutes, second = divmod(seconds, 60)
    hours, minute = divmod(minutes, 60)
    return f"{hours}:{minute:02d}:{second:02d}.{part:02d}"


def ass_text(cues, style: Style):
    style.validate()
    red, green, blue = (style.color[i:i + 2] for i in (1, 3, 5))
    primary = f"&H00{blue}{green}{red}"
    header = (
        "[Script Info]\nScriptType: v4.00+\nPlayResX: 1920\nPlayResY: 1080\n"
        "ScaledBorderAndShadow: yes\nWrapStyle: 0\n\n[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Khmer,{style.font},{style.size},{primary},&H00FFFFFF,&H00000000,&H80000000,"
        f"0,0,0,0,100,100,0,0,1,{style.outline},{style.shadow},2,60,60,{style.margin},1\n\n[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )
    events = []
    for cue in cues:
        validate_cue(cue)
        if cue.khmer.strip():
            # Prevent edited text from creating ASS override tags or dialogue lines.
            escaped = cue.khmer.replace("\\", "＼").replace("{", "｛").replace("}", "｝")
            escaped = r"\N".join(escaped.splitlines())
            events.append(f"Dialogue: 0,{ass_time(cue.start)},{ass_time(cue.end, end=True)},Khmer,,0,0,0,,{escaped}\n")
    return header + "".join(events)
