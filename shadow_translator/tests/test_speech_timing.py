from types import SimpleNamespace

from app.media_pipeline import speech_end_ms


def test_whisper_silent_tail_does_not_hold_caption_for_two_minutes():
    spoken = SimpleNamespace(start=117.15, end=117.89)
    silent = SimpleNamespace(start=236.87, end=236.87)
    assert speech_end_ms(116110, 236870, [spoken, silent]) == 117890


def test_real_speech_and_short_or_missing_timestamps_keep_segment_end():
    first = SimpleNamespace(start=0, end=1)
    last = SimpleNamespace(start=5, end=5.5)
    assert speech_end_ms(0, 5500, [first, last]) == 5500
    assert speech_end_ms(0, 2000, [first, SimpleNamespace(start=2, end=2)]) == 2000
    assert speech_end_ms(0, 5500, None) == 5500
