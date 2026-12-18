import json
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from app.config import Style, VARIANTS
from app.srt_utils import Cue, ass_text, edited_cue, format_time, load_project, parse_time, read_srt, save_project, write_srt
from app.translator_engine import GoogleTranslator, OllamaTranslator, Translator, chinese_variant, chunks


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


def test_ollama_provider_uses_only_loopback_and_preserves_context():
    response = SimpleNamespace(status=200, read=lambda: json.dumps(
        {"choices": [{"message": {"content": "សួស្តី"}}]}
    ).encode())
    with patch("app.translator_engine.HTTPConnection") as connection:
        client = connection.return_value
        client.getresponse.return_value = response
        assert OllamaTranslator("qwen2.5").translate("你好") == "សួស្តី"
    connection.assert_called_once_with("localhost", 11434, timeout=35)
    method, path, body, headers = client.request.call_args.args
    assert (method, path) == ("POST", "/v1/chat/completions")
    messages = json.loads(body)["messages"]
    assert "natural Cambodian Khmer" in messages[0]["content"]
    assert messages[1] == {"role": "user", "content": "你好"}
    assert headers == {"Content-Type": "application/json"}
    client.close.assert_called_once()


@pytest.mark.parametrize("endpoint", [
    "https://example.org/v1", "http://localhost:1234/v1", "http://localhost.example.org:11434/v1",
    "http://127.0.0.1:11434/v1",
])
def test_ollama_rejects_alternate_endpoints(endpoint):
    with pytest.raises(ValueError, match="localhost:11434"):
        OllamaTranslator("model", endpoint=endpoint)


def test_ollama_rejects_cloud_models_and_does_not_follow_redirects():
    with pytest.raises(ValueError, match="locally installed"):
        OllamaTranslator("model:cloud")
    with patch("app.translator_engine.HTTPConnection") as connection:
        connection.return_value.getresponse.return_value.status = 302
        with pytest.raises(RuntimeError, match="HTTP 302"):
            OllamaTranslator("model").request("hello")
        connection.assert_called_once()
        connection.return_value.request.assert_called_once()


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


def test_offline_translator_uses_cached_model_and_chinese_scripts():
    import sys
    from contextlib import nullcontext
    from types import SimpleNamespace
    from unittest.mock import Mock

    from app.config import VARIANTS
    from app.translator_engine import OfflineTranslator

    tokenizer = Mock(return_value={"input_ids": [1, 2]})
    tokenizer.convert_tokens_to_ids.return_value = 123
    tokenizer.decode.return_value = "សួស្តី"
    model = Mock()
    model.eval.return_value = model
    model.generate.return_value = [[1, 2]]
    transformers = SimpleNamespace(AutoTokenizer=Mock(), AutoModelForSeq2SeqLM=Mock())
    transformers.AutoTokenizer.from_pretrained.return_value = tokenizer
    transformers.AutoModelForSeq2SeqLM.from_pretrained.return_value = model
    with patch.dict(sys.modules, {"torch": SimpleNamespace(inference_mode=nullcontext), "transformers": transformers}):
        adapter = OfflineTranslator(VARIANTS[0], source="zh", target="km")
    assert adapter.translate("這個國家") == "សួស្តី"
    assert tokenizer.src_lang == "zho_Hant"
    assert adapter.translate("这个国家") == "សួស្តី"
    assert tokenizer.src_lang == "zho_Hans"
    tokenizer.convert_tokens_to_ids.assert_called_once_with("khm_Khmr")
    assert model.generate.call_args.kwargs["forced_bos_token_id"] == 123
    assert model.generate.call_args.kwargs["no_repeat_ngram_size"] == 3
    assert model.generate.call_args.kwargs["repetition_penalty"] == 1.15
    assert model.generate.call_args.kwargs["max_new_tokens"] == 32
    assert transformers.AutoTokenizer.from_pretrained.call_args.kwargs["local_files_only"]
    assert transformers.AutoModelForSeq2SeqLM.from_pretrained.call_args.kwargs["local_files_only"]


@pytest.mark.parametrize("speaker", [None, "", "narrator"])
def test_worker_review_speaker_survives_desktop_edits(tmp_path, speaker):
    source = tmp_path / "video.webm"
    review = tmp_path / "video.shadow.json"
    item = dict(start=100, end=900, chinese="你好", khmer="សួស្តី")
    if speaker is not None:
        item["speaker"] = speaker
    review.write_text(json.dumps({"source": str(source), "cues": [item]}))
    cue, = load_project(review, source)
    edited = edited_cue(cue, format_time(100), format_time(950), cue.chinese, "សួស្តី!")
    save_project(review, source, [edited], [])
    saved, = load_project(review, source)
    assert saved.speaker == (speaker or "")
    assert saved.khmer == "សួស្តី!"
