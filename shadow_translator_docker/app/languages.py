"""Supported language codes and narration voices shared by the UI and engines."""
LANGUAGES = {
    "zh": ("Chinese", "zho", ("zh-CN-XiaoxiaoNeural", "zh-CN-YunxiNeural")),
    "en": ("English", "eng", ("en-US-JennyNeural", "en-US-GuyNeural")),
    "km": ("Khmer", "khm", ("km-KH-PisethNeural", "km-KH-SreymomNeural")),
    "th": ("Thai", "tha", ("th-TH-PremwadeeNeural", "th-TH-NiwatNeural")),
    "vi": ("Vietnamese", "vie", ("vi-VN-HoaiMyNeural", "vi-VN-NamMinhNeural")),
    "ja": ("Japanese", "jpn", ("ja-JP-NanamiNeural", "ja-JP-KeitaNeural")),
    "ko": ("Korean", "kor", ("ko-KR-SunHiNeural", "ko-KR-InJoonNeural")),
    "fr": ("French", "fra", ("fr-FR-DeniseNeural", "fr-FR-HenriNeural")),
    "es": ("Spanish", "spa", ("es-ES-ElviraNeural", "es-ES-AlvaroNeural")),
}
DEFAULT_PAIR = ("zh", "km")


def language_name(code):
    return LANGUAGES[code][0] if code in LANGUAGES else "Auto-detect"


def voices_for(code):
    return LANGUAGES[code][2]


def narration_voice(settings):
    voices = voices_for(settings.target_language)
    return settings.voice if settings.voice in voices else voices[0]


def review_suffix(pair):
    return ".shadow.json" if pair == DEFAULT_PAIR else f".{pair[0]}-{pair[1]}.shadow.json"
