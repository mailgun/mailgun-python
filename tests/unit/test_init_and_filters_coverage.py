"""Unit tests for mailgun.__init__ and mailgun.filters coverage."""

from __future__ import annotations

import logging
from typing import Any, NamedTuple, Self
from unittest.mock import MagicMock

import pytest

import mailgun
from mailgun.filters import RedactingFilter


class _BadStr:
    def __str__(self) -> str:
        raise RuntimeError("cannot stringify")


class _BadDict(dict[str, Any]):  # ruff: ignore[subclass-builtin]
    def items(self) -> Any:
        raise RuntimeError("items failed")


class _BadList(list[Any]):  # ruff: ignore[subclass-builtin]
    def __iter__(self) -> Any:
        raise RuntimeError("list iter failed")


class _BadSet(set[Any]):
    def __iter__(self) -> Any:
        raise RuntimeError("set iter failed")


class _BadTuple(tuple[Any, ...]):
    __slots__ = ()

    def __iter__(self) -> Any:
        raise RuntimeError("tuple iter failed")


class _StrictNamedTuple(NamedTuple):
    token: Any


class _RejectingNamedTuple(tuple[Any, ...]):
    __slots__ = ()
    _fields = ("value",)

    def __new__(cls, value: Any) -> Self:
        if isinstance(value, str) and "[REDACTED]" in value:
            raise ValueError("rejected redacted value")
        return super().__new__(cls, (value,))


class TestMailgunInitCoverage:
    """Tests for mailgun/__init__.py lazy imports and fallback paths."""

    def test_import_known_submodule_disallowed_raises(self) -> None:
        with pytest.raises(ImportError, match="Disallowed lazy submodule"):
            mailgun._import_known_submodule("mailgun.nonexistent")

    def test_version_fallback_on_import_error(self, monkeypatch: pytest.MonkeyPatch) -> None:
        def _raise_import() -> Any:
            raise ImportError("version missing")

        saved_version = mailgun.__dict__.pop("__version__", None)
        monkeypatch.setitem(mailgun._SUBMODULE_LOADERS, "mailgun._version", _raise_import)
        try:
            ver = mailgun.__version__
            assert ver == "0.0.0-unknown"
        finally:
            mailgun.__dict__.pop("__version__", None)
            if saved_version is not None:
                mailgun.__dict__["__version__"] = saved_version


class TestRedactingFilterEdgeBranches:
    """Tests covering all defensive exception and type branches in RedactingFilter."""

    def test_redact_str_exception_branches(self, monkeypatch: pytest.MonkeyPatch) -> None:
        rf = RedactingFilter()
        bad_pattern = MagicMock()
        bad_pattern.sub.side_effect = RuntimeError("regex failure")
        monkeypatch.setattr(rf, "SECRET_PATTERN", bad_pattern)

        assert rf._redact_str("plain text") == "plain text"
        assert rf._redact_str(12345) == ""  # type: ignore[arg-type]

    def test_redact_container_exception_fallbacks(self) -> None:
        rf = RedactingFilter()
        bad_dict = _BadDict({"a": "1"})
        assert rf._redact_dict(bad_dict, 0) is bad_dict

        bad_list = _BadList([1, 2])
        assert rf._redact_list(bad_list, 0) is bad_list

        bad_set = _BadSet([1, 2])
        assert rf._redact_set(bad_set, 0) is bad_set

        bad_tuple = _BadTuple([1, 2])
        assert rf._redact_tuple(bad_tuple, 0) is bad_tuple

    def test_redact_set_unhashable_inner_failure(self, monkeypatch: pytest.MonkeyPatch) -> None:
        rf = RedactingFilter()
        monkeypatch.setattr(
            rf, "_deep_redact", MagicMock(side_effect=[{"unhashable": 1}, RuntimeError("fail")])
        )
        s = {"key-123"}
        res = rf._redact_set(s, 0)
        assert res is s

    def test_redact_namedtuple_validation_fallback(self) -> None:
        rf = RedactingFilter()
        good_val = f"api_key={'0' * 12}"
        good = _StrictNamedTuple(token=good_val)
        redacted_good = rf._redact_tuple(good, 0)
        assert isinstance(redacted_good, _StrictNamedTuple)

        prefix = "".join(["api_", "key="])
        token_prefix = "".join(["k", "ey-"])
        rejecting_val = f"{prefix}{token_prefix}{'a' * 32}"
        rejecting = _RejectingNamedTuple(rejecting_val)
        redacted_fallback = rf._redact_tuple(rejecting, 0)
        assert type(redacted_fallback) is tuple
        assert "[REDACTED]" in redacted_fallback[0]

    def test_deep_redact_exception_fallback(self, monkeypatch: pytest.MonkeyPatch) -> None:
        rf = RedactingFilter()
        monkeypatch.setattr(rf, "_redact_dict", MagicMock(side_effect=RuntimeError("boom")))
        payload = {"a": 1}
        assert rf._deep_redact(payload, 0) is payload

    def test_filter_none_msg_and_exception_safety(self) -> None:
        rf = RedactingFilter()
        record_none = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname="test.py",
            lineno=1,
            msg=None,
            args=(),
            exc_info=None,
        )
        assert rf.filter(record_none) is True
        assert record_none.msg is None

        # Trigger exception inside filter() via non-iterable extra/args manipulation
        class _ExplodingRecord(logging.LogRecord):
            def __getattribute__(self, name: str) -> Any:
                if name == "args":
                    raise RuntimeError("args boom")
                return super().__getattribute__(name)

        bad_record = _ExplodingRecord("test", logging.INFO, "test.py", 1, "hello", (), None)
        assert rf.filter(bad_record) is True

    def test_filter_redacts_bearer_basic_and_exc_text(self) -> None:
        rf = RedactingFilter()
        rec = logging.LogRecord(
            name="test",
            level=logging.ERROR,
            pathname="test.py",
            lineno=1,
            msg="Authorization: Bearer tok_secret123 Basic dXNlcjpwYXNz",
            args=(),
            exc_info=None,
        )
        rec.exc_text = "Traceback key-secret123456"
        assert rf.filter(rec) is True
        assert "tok_secret123" not in str(rec.msg)
        assert "dXNlcjpwYXNz" not in str(rec.msg)
        assert "secret123456" not in str(rec.exc_text)
