"""Check startup with cached and missing voice weights without network access."""
import sys
from unittest.mock import Mock, call

import pytest

from scripts import cache_khmer_tts as cache


@pytest.mark.parametrize("cached", [True, False])
def test_voice_cache_checks_local_weights_first(monkeypatch, cached):
    transformers = Mock()
    monkeypatch.setitem(sys.modules, "torch", Mock())
    monkeypatch.setitem(sys.modules, "transformers", transformers)
    load = transformers.VitsModel.from_pretrained
    if not cached:
        load.side_effect = [OSError("missing weights"), Mock()]
    cache.main()
    expected = [call(cache.MODEL, local_files_only=True)]
    if not cached:
        expected.append(call(cache.MODEL))
    assert load.call_args_list == expected
    assert transformers.AutoTokenizer.from_pretrained.call_args_list == expected
