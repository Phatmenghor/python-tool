"""Run a fresh, serial translation in a dedicated QA output directory."""
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from app.config import Settings
from app.media_pipeline import Control, Pipeline
from app.srt_utils import load_project, read_srt
from app.translator_engine import installed_models, resolve_model, subtitle_warnings


def log(*args):
    print(datetime.now().isoformat(timespec="seconds"), *args, flush=True)


def validate(source, video, cues):
    def probe(path):
        data = subprocess.check_output([
            "ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)
        ])
        return json.loads(data)

    original, result = probe(source), probe(video)
    duration = float(original["format"]["duration"])
    if abs(duration - float(result["format"]["duration"])) > 0.5:
        raise ValueError("Output duration differs from the input")
    streams = {s["codec_type"]: s for s in result["streams"]}
    if streams["video"]["codec_name"] != "h264" or streams["audio"]["codec_name"] != "aac":
        raise ValueError("Expected H.264 and AAC")
    subprocess.run(["ffmpeg", "-v", "error", "-xerror", "-i", str(video), "-map", "0:v:0",
                    "-map", "0:a:0", "-f", "null", "-"], check=True)
    if not cues:
        raise ValueError("No subtitles")
    for i, cue in enumerate(cues):
        if not (0 <= cue.start < cue.end <= duration * 1000 + 100):
            raise ValueError(f"Invalid timing in cue {i + 1}")
        if not any("\u1780" <= ch <= "\u17ff" for ch in cue.khmer):
            raise ValueError(f"Missing Khmer text in cue {i + 1}")
    return duration


def main():
    source = Path("/input/Mr-Dongguo-1955.webm")
    dest = Path("/qa")
    flags = []
    def diagnostic(message):
        log(message)
        if any(t in message.lower() for t in ("left this time slot silent", "voiceover unavailable",
                                               "failed to find any fallback with glyph", "could not fit")):
            flags.append(message)

    model = resolve_model("qwen3:8b", installed_models(target_language="km"), target_language="km")
    options = Settings(source_language="zh", target_language="km", llm_model=model,
                       hard=True, dubbing=True, chinese=True, khmer=True, bilingual=True)
    log("Fresh translation", model)
    worker = Pipeline(options, Control(), log, diagnostic, activity=log)
    result = worker.run(source, dest / source.name, source_identity=sys.argv[1])
    cues = load_project(result.review, sys.argv[1])
    video = next(p for p in result.files if p.suffix == ".mp4")
    duration = validate(source, video, cues)
    for f in result.files:
        if f.suffix == ".srt" and len(read_srt(f)) != len(cues):
            raise ValueError(f"Subtitle count mismatch in {f.name}")
    review = {}
    for i, c in enumerate(cues):
        warnings = list(subtitle_warnings(c.chinese, c.khmer, "km"))
        if c.end - c.start > 8000 or (i and c.start < cues[i-1].end):
            warnings.append("Check timing")
        if warnings:
            review[i+1] = warnings
    report = dict(duration=duration, video=video.name, cues=len(cues), review=review, errors=flags)
    (dest / "validation.json").write_text(json.dumps(report, indent=2, ensure_ascii=False))
    log(report)
    if flags:
        raise RuntimeError("Voice or subtitle rendering needs attention. See validation.json")
    log("Full decode passed. Review flagged cues before approving translation quality.")


if __name__ == "__main__":
    main()
