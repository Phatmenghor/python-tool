import json
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from app.config import Style, VARIANTS
from app.srt_utils import Cue, ass_text, edited_cue, format_time, load_project, parse_time, read_srt, save_project, write_srt
from app.translator_engine import GoogleTranslator, LLMTranslator, Translator, chinese_variant, chunks


@pytest.mark.parametrize(("timestamp", "milliseconds"), [
    ("00:00:00,000", 0), ("01:02:03,456", 3_723_456), ("120:00:00,001", 432_000_001),
])
def test_timestamp_round_trip(timestamp, milliseconds):
    assert parse_time(timestamp) == milliseconds
    assert format_time(milliseconds) == timestamp


@pytest.mark.parametrize("timestamp", ["-1:00:00,000", "00:61:00,000", "00:00:01,3"])
def test_invalid_timestamps(timestamp):
    with pytest.raises(ValueError):
        parse_time(timestamp)


def test_bilingual_srt_and_edits(tmp_path):
    source = tmp_path / "video.srt"
    source.write_bytes("1\r\n00:00:00,100 --> 00:00:02,350\r\n你好\r\n多行\r\n\r\n2\r\n00:00:03,000 --> 00:00:04,000\r\n謝謝\r\n".encode("utf-8-sig"))
    first, second = read_srt(source)
    first = edited_cue(first, "00:00:00,200", "00:00:02,350", first.chinese, "សួស្តី")
    second = Cue(second.start, second.end, second.chinese, "អរគុណ")
    path = tmp_path / "video.zh-km.srt"
    write_srt(path, [first, second], "zh-km")
    assert read_srt(path)[0].chinese == "你好\n多行\nសួស្តី"
    assert path.read_text(encoding="utf-8").endswith("謝謝\nអរគុណ\n")
    project = tmp_path / "video.shadow.json"
    save_project(project, source, [first, second])
    assert load_project(project, source) == [first, second]
    with pytest.raises(ValueError, match="does not match"):
        load_project(project, tmp_path / "different.srt")
    with pytest.raises(ValueError, match="end after"):
        edited_cue(first, "00:00:03,000", "00:00:01,000", "你", "អ្នក")


def test_utf16_subtitles_and_invalid_cues(tmp_path):
    path = tmp_path / "test.srt"
    path.write_text("1\n00:00:00.000 --> 00:00:01.004 position:50%\n繁體中文", encoding="utf-16")
    assert read_srt(path) == [Cue(0, 1004, "繁體中文")]
    path.write_text("1\ninvalid", encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid SRT cue"):
        read_srt(path)


def test_ass_style_and_override_safety():
    value = ass_text([Cue(1001, 2001, "你好", "{\\fs100}សួស្តី\nអរគុណ")],
                     Style("Noto Sans Khmer", 44, "#A123BC", 4, 2, 51))
    assert "Style: Khmer,Noto Sans Khmer,44,&H00BC23A1" in value
    assert "0:00:01.00,0:00:02.01" in value
    assert "4,2,2,60,60,51" in value
    assert "{\\fs100}" not in value
    assert "សួស្តី\\Nអរគុណ" in value


def test_chunks_retry_and_log():
    class Provider(Translator):
        replies = iter([TimeoutError("temporary"), "សួស្តី", "អរគុណ"])

        def request(self, text):
            seen.append(text)
            response = next(self.replies)
            if isinstance(response, Exception):
                raise response
            return response

    seen, logs = [], []
    translator = Provider(sleeper=lambda _: None, log=logs.append)
    assert list(chunks("你好吗。谢谢你。", 4)) == ["你好吗。", "谢谢你。"]
    assert translator.translate("你好吗。谢谢你。", maximum=4) == "សួស្តី\nអរគុណ"
    assert seen == ["你好吗。", "你好吗。", "谢谢你。"]
    assert "Retrying" in logs[0]


@pytest.mark.parametrize(("text", "variant", "expected"), [
    ("這個國家", VARIANTS[0], "zh-TW"), ("这个国家", VARIANTS[0], "zh-CN"),
    ("這個國家", VARIANTS[1], "zh-CN"), ("这个国家", VARIANTS[2], "zh-TW"),
])
def test_google_routes_variant_and_khmer_response(text, variant, expected):
    result = subprocess.CompletedProcess([], 0, json.dumps("សួស្តី").encode(), b"")
    with patch("app.translator_engine.subprocess.run", return_value=result) as request:
        assert GoogleTranslator(variant).translate(text) == "សួស្តី"
    assert json.loads(request.call_args.kwargs["input"]) == [expected, "km", text]
    assert request.call_args.kwargs["timeout"] == 25
    assert chinese_variant("繁體中文") == "zh-TW"


def test_llm_provider_uses_context_and_local_ollama():
    client = MagicMock()
    client.chat.completions.create.return_value = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content="សួស្តី"))])
    factory = MagicMock(return_value=client)
    with patch.dict(sys.modules, {"openai": SimpleNamespace(OpenAI=factory)}):
        translator = LLMTranslator("http://localhost:11434/v1", "qwen2.5")
        assert translator.translate("你好") == "សួស្តី"
        translator.close()
        with pytest.raises(ValueError, match="HTTPS"):
            LLMTranslator("http://example.org/v1", "model", api_key="secret")
    assert factory.call_args.kwargs["base_url"] == "http://localhost:11434/v1"
    arguments = client.chat.completions.create.call_args.kwargs
    assert "natural Cambodian Khmer" in arguments["messages"][0]["content"]
    assert arguments["messages"][1] == {"role": "user", "content": "你好"}
    client.close.assert_called_once()


def test_google_uses_selected_target_language():
    result = subprocess.CompletedProcess([], 0, json.dumps("Hello").encode(), b"")
    with patch("app.translator_engine.subprocess.run", return_value=result) as request:
        assert GoogleTranslator(source="zh", target="en").translate("你好") == "Hello"
    assert json.loads(request.call_args.kwargs["input"]) == ["zh-CN", "en", "你好"]


def test_provider_rate_limit_uses_longer_retry_intervals():
    logs = []
    translator = GoogleTranslator(log=logs.append)
    with patch.object(translator, "request", side_effect=[
        RuntimeError("Too many requests"), RuntimeError("HTTP 429"), "Hello",
    ]), patch.object(translator, "delay") as delay:
        assert translator.translate("你好") == "Hello"
    assert [call.args[0] for call in delay.call_args_list] == [10, 30]
    assert all("Provider rate limit" in message for message in logs)
