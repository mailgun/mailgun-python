"""Unit tests for mailgun._json and mailgun._httpx_compat 100% coverage."""

from __future__ import annotations

import builtins
import importlib
import importlib.util
import sys
from typing import Any

import pytest

import mailgun._httpx_compat as httpx_compat
import mailgun._json as mg_json


class TestJsonCoverage:
    """Tests covering all branches of mailgun._json."""

    def test_orjson_fallback_on_oversized_int_and_unserializable(self) -> None:
        # >64-bit int triggers TypeError in orjson.dumps and falls back to stdlib json
        huge = 2**100
        dumped = mg_json.dumps({"big": huge})
        assert str(huge) in dumped
        assert mg_json.loads(dumped)["big"] == huge

    def test_orjson_fallback_when_default_none_raises_typeerror(self) -> None:
        class _Custom:
            pass

        with pytest.raises(TypeError):
            mg_json.dumps({"x": _Custom()}, default=None)

    def test_stdlib_loads_str_and_bytes_when_orjson_absent(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(mg_json, "_orjson", None)
        assert mg_json.loads('{"k": 1}') == {"k": 1}
        assert mg_json.loads(b'{"k": 2}') == {"k": 2}
        assert mg_json.loads(bytearray(b'{"k": 3}')) == {"k": 3}


class TestHttpxCompatCoverage:
    """Tests covering both present and missing httpx2 branches."""

    def test_httpx2_missing_fallback_and_restore(self, monkeypatch: pytest.MonkeyPatch) -> None:
        real_import = builtins.__import__

        def _block_httpx2(
            name: str,
            globals: Any = None,
            locals: Any = None,
            fromlist: Any = (),
            level: int = 0,
        ) -> Any:
            if name == "httpx2" or name.startswith("httpx2."):
                raise ImportError("Simulated missing httpx2")
            return real_import(name, globals, locals, fromlist, level)

        saved_httpx2 = sys.modules.pop("httpx2", None)
        try:
            with monkeypatch.context() as mp:
                mp.setattr(builtins, "__import__", _block_httpx2)
                reloaded = importlib.reload(httpx_compat)
                assert reloaded.HAS_HTTPX2 is False
                assert reloaded.httpx is None
        finally:
            if saved_httpx2 is not None:
                sys.modules["httpx2"] = saved_httpx2
            importlib.reload(httpx_compat)

        expected_has_httpx2 = importlib.util.find_spec("httpx2") is not None
        assert httpx_compat.HAS_HTTPX2 is expected_has_httpx2
        assert (httpx_compat.httpx is not None) is expected_has_httpx2
