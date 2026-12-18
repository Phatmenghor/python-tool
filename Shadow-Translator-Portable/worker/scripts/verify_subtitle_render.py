"""Smoke-test the shaping and font fallback used by burned-in exports."""
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from app.config import Style
from app.media_pipeline import hard_sub_command
from app.srt_utils import Cue, ass_text


def glyphs(font, text):
    result = subprocess.check_output(
        ["hb-shape", "--script=khmr", "--no-glyph-names", "--output-format=json", font, text],
        text=True,
    )
    return {glyph["g"] for glyph in json.loads(result)}


def main():
    font = subprocess.check_output(
        ["fc-match", "-f", "%{file}", "Noto Sans Khmer:charset=1780 17c4 25cc"], text=True,
    )
    dotted_circle = glyphs(font, "◌")
    shaped = glyphs(font, "ពិភពលោក")
    if not dotted_circle or 0 in dotted_circle or 0 in shaped or shaped & dotted_circle:
        raise SystemExit("Khmer shaping failed for ពិភពលោក. Check the worker font and HarfBuzz.")

    with TemporaryDirectory() as directory:
        path = Path(directory) / "captions.ass"
        samples = [
            "សួស្តី ពិភពលោក ខ្ញុំស្រឡាញ់កម្ពុជា ១២៣",
            "你好，世界！繁體中文 简体中文",
            "こんにちは世界 日本語 カタカナ",
            "안녕하세요 한국어", "สวัสดีประเทศไทย", "Tiếng Việt Nguyễn",
            "Français cœur été", "¡Buenos días! ¿Español?", "English — £ € $",
            "العربية فارسی اردو עברית", "हिन्दी বাংলা தமிழ் తెలుగు",
            "မြန်မာ ສະບາຍດີ සිංහල", "Ελληνικά Українська Русский",
        ]
        cues = [Cue(i * 1000, (i + 1) * 1000, "", sample) for i, sample in enumerate(samples)]
        path.write_text(ass_text(cues, Style()), encoding="utf-8")
        args = hard_sub_command(Path("input.mp4"), path, Path("output.mp4"))
        expression = args[args.index("-vf") + 1]
        result = subprocess.run(
            ["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "info",
             "-f", "lavfi", "-i", f"color=s=1280x720:r=1:d={len(samples)}",
             "-vf", expression, "-frames:v", str(len(samples)), "-pix_fmt", "gray", "-f", "rawvideo", "-"],
            capture_output=True,
        )
        log = result.stderr.decode(errors="replace")
        if result.returncode or "failed to find any fallback with glyph" in log.lower():
            raise SystemExit(log)
        size = 1280 * 720
        for i, sample in enumerate(samples):
            frame = result.stdout[i * size:(i + 1) * size]
            if len(frame) != size or max(frame) < 128:
                raise SystemExit(f"Blank subtitle frame for {sample}")
    print("Multilingual subtitle render passed.")


if __name__ == "__main__":
    main()
