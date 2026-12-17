"""Unit tests for v1.12.0 orjson quarantine, Ruff selectors, and Client timeout parity."""

from __future__ import annotations

import importlib
import sys
import tomllib
import types
import warnings
from pathlib import Path

import pytest

import mailgun._json as mg_json
from mailgun.client import Client


ROOT_DIR = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(
    ("version_val", "expected"),
    [
        ("3.10.0", False),
        ("3.13.0", False),
        ("3.13.0rc1", False),
        ("3.13.1rc1", False),
        ("3.13.1", True),
        ("3.13.1.post1", True),
        ("3.14.0", True),
        ("invalid", False),
        (31301, False),
    ],
)
def test_is_safe_orjson_version_matrix(version_val: object, expected: bool) -> None:
    assert mg_json.MIN_SAFE_ORJSON_VERSION == (3, 13, 1)
    assert mg_json._is_safe_orjson(None) is False
    mod = types.ModuleType("orjson")
    mod.__version__ = version_val  # type: ignore[attr-defined]
    assert mg_json._is_safe_orjson(mod) is expected


def test_quarantine_reload_and_synthetic_stub(monkeypatch: pytest.MonkeyPatch) -> None:
    assert mg_json._is_safe_orjson(types.ModuleType("orjson")) is True
    vuln = types.ModuleType("orjson")
    vuln.__version__ = "3.13.0"  # type: ignore[attr-defined]
    try:
        with monkeypatch.context() as mp:
            mp.setitem(sys.modules, "orjson", vuln)
            reloaded = importlib.reload(mg_json)
            assert reloaded.HAS_ORJSON is False
            assert reloaded.dumps({"b": 1, "a": 2}, sort_keys=True) == '{"a":2,"b":1}'
    finally:
        importlib.reload(mg_json)


def test_client_zero_warning_bool_timeout_and_packaging() -> None:
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        with Client(("api", "key-test")) as client:
            assert client.timeout == 60.0
        with pytest.raises(TypeError):
            Client(("api", "key-test"), timeout=True, warn_unclosed=False)
    assert [w for w in caught if issubclass(w.category, DeprecationWarning)] == []

    opt = tomllib.loads((ROOT_DIR / "pyproject.toml").read_text(encoding="utf-8"))["project"][
        "optional-dependencies"
    ]
    assert opt["speedups"] == []
    assert all("orjson" not in dep for dep in opt["all"])
