import json
from unittest.mock import Mock, patch

import pytest

from app.translator_engine import OllamaTranslator, installed_models, ollama_request, resolve_model, strip_thinking


def test_model_selection_prefers_family_then_size():
    models = ["qwen2.5:72b", "qwen3:32b", "qwen3.8:8b", "qwen4:4b", "qwen4:14b"]
    assert resolve_model("", models) == "qwen4:14b"
    assert resolve_model("", models[:-2]) == "qwen3.8:8b"
    assert resolve_model("qwen2.5:72b", models) == "qwen2.5:72b"
    with pytest.raises(ValueError, match="No local Qwen"):
        resolve_model("", ["gemma:4b"])
    assert resolve_model("", {"qwen4:latest": "32.1B", "qwen4:8b": "8.0B"}) == "qwen4:latest"
    assert resolve_model("qwen3", ["qwen3:latest"]) == "qwen3:latest"
    with pytest.raises(ValueError, match="No local Qwen"):
        resolve_model("", [])
    with pytest.raises(ValueError, match="unavailable"):
        resolve_model("future:8b", models)


def test_chat_uses_internal_host_and_disables_thinking(monkeypatch):
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://ollama:11434")
    monkeypatch.delenv("SHADOW_QWEN_TIMEOUT", raising=False)
    with patch("app.translator_engine.HTTPConnection") as connect:
        channel = connect.return_value
        channel.getresponse.return_value = Mock(status=200, read=lambda: json.dumps({
            "message": {"content": "<think>private reasoning\n</think>សួស្តី"}
        }).encode())
        assert OllamaTranslator("qwen4:8b").translate("你好") == "សួស្តី"
    connect.assert_called_once_with("ollama", 11434, timeout=120)
    verb, path, body, _headers = channel.request.call_args.args
    assert (verb, path) == ("POST", "/api/chat")
    assert json.loads(body)["think"] is False
    assert json.loads(body)["options"]["repeat_penalty"] > 1


def test_tags_filters_cloud_and_rejects_remote_url(monkeypatch):
    with patch("app.translator_engine.ollama_request", return_value={
        "models": [{"name": "qwen3:8b"}, {"name": "qwen3:cloud"}, {"name": "gemma:4b"}]
    }) as request:
        assert installed_models() == {"qwen3:8b": ""}
    request.assert_called_once_with("/api/tags")
    monkeypatch.setenv("OLLAMA_BASE_URL", "https://example.org")
    with pytest.raises(ValueError, match="local HTTP"):
        ollama_request("/api/tags")
    assert strip_thinking("hello<think>incomplete") == "hello"


def test_qwen_retries_suspicious_output_with_shorter_budget():
    repeated = "អ្នក មាន អារម្មណ៍ ថា " * 20
    with patch("app.translator_engine.ollama_request", side_effect=[
        {"message": {"content": repeated}},
        {"message": {"content": "មក។"}},
    ]) as request:
        assert OllamaTranslator("qwen3:8b").translate("來") == "មក។"
    first, second = [call.args[1] for call in request.call_args_list]
    assert second["options"]["num_predict"] < first["options"]["num_predict"]
    assert "Never repeat" in second["messages"][0]["content"]


def test_khmer_auto_selects_strongest_multilingual_model_and_enforces_script():
    from app.translator_engine import translation_prompt

    models = ["qwen3:8b", "qwen4:14b", "gemma3:12b", "gemma4:26b", "translategemma:12b"]
    assert resolve_model("", models, target_language="km") == "translategemma:12b"
    assert resolve_model("", models[:-1], target_language="km") == "gemma4:26b"
    assert resolve_model("", models[:-2], target_language="km") == "gemma3:12b"
    assert resolve_model("", ["qwen3:8b"], target_language="km") == "qwen3:8b"
    prompt = translation_prompt("auto", "km")
    assert "Never output Thai, Lao, or Chinese characters" in prompt


def test_khmer_translation_uses_adjacent_dialogue_as_context_only():
    with patch("app.translator_engine.ollama_request", return_value={
        "message": {"content": "តើអ្នកចង់ស៊ីពួកយើងមែនទេ?"}
    }) as request:
        translator = OllamaTranslator("qwen3:8b", source="auto", target="km")
        assert "ស៊ី" in translator.translate_cue("你想吃我們嗎", before=("別怕",), after=("快跑",))
        translator.translate("你好")
    first, second = [call.args[1]["messages"] for call in request.call_args_list]
    assert "standard written Khmer spelling" in first[0]["content"]
    assert json.loads(first[1]["content"]) == {
        "previous_cues": ["別怕"], "current_cue": "你想吃我們嗎", "next_cues": ["快跑"],
    }
    assert second[1]["content"] == "你好"


def test_slow_cpu_timeout_only_changes_inference(monkeypatch):
    monkeypatch.setenv("SHADOW_QWEN_TIMEOUT", "360")
    with patch("app.translator_engine.HTTPConnection") as connect:
        connect.return_value.getresponse.return_value = Mock(status=200, read=lambda: b"{}")
        ollama_request("/api/chat", {"model": "qwen3:8b"})
        assert connect.call_args.kwargs["timeout"] == 360
        ollama_request("/api/tags")
        assert connect.call_args.kwargs["timeout"] == 5
    monkeypatch.setenv("SHADOW_QWEN_TIMEOUT", "0")
    with pytest.raises(ValueError, match="SHADOW_QWEN_TIMEOUT"):
        ollama_request("/api/chat", {})
