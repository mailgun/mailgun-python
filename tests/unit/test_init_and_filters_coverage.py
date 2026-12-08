"""Unit tests for mailgun.__init__ and mailgun.filters coverage."""

from __future__ import annotations

import logging
from typing import Any, NamedTuple, Self
from unittest.mock import MagicMock

import pytest

import mailgun
from mailgun.filters import RedactingFilter


class _BadDict(dict[str, Any]):  # ruff: ignore[subclass-builtin]
    def items(self) -> Any:
        raise RuntimeError("items failed")


class _BadList(list[Any]):  # ruff: ignore[subclass-builtin]
    def __iter__(self) -> Any:
        raise TypeError("list iter failed")


class _BadSet(set[Any]):
    def __iter__(self) -> Any:
        raise TypeError("set iter failed")


class _UnconstructibleSet(set[Any]):
    def __init__(self, iterable: Any = (), *, allow: bool = False) -> None:
        if not allow:
            raise RuntimeError("set init failed")
        super().__init__(iterable)


class _BadTuple(tuple[Any, ...]):
    __slots__ = ()

    def __iter__(self) -> Any:
        raise TypeError("tuple iter failed")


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

    def test_redact_set_constructor_runtime_error_fallback(self) -> None:
        rf = RedactingFilter()
        s = _UnconstructibleSet(["plain_item"], allow=True)
        res = rf._redact_set(s, 0)
        assert res is s

    def test_redact_plain_tuple_without_fields(self) -> None:
        rf = RedactingFilter()
        payload = ("secret_val", {"api_key": "key-secretval123"})  # pragma: allowlist secret
        res = rf._redact_tuple(payload, 0)
        assert type(res) is tuple
        assert res == ("secret_val", {"api_key": "key-[REDACTED]"})  # pragma: allowlist secret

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

        # Trigger AttributeError inside filter() via record.args access
        class _ExplodingRecord(logging.LogRecord):
            def __getattribute__(self, name: str) -> Any:
                if name == "args":
                    raise AttributeError("args boom")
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

    def test_filter_redacts_full_jwt_hex_key_and_avoids_reentrant_logging(self) -> None:
        rf = RedactingFilter()
        jwt = (
            "eyJhbGciOiJIUzI1NiJ9."
            "eyJzdWIiOiIxMjM0NTY3ODkwIn0."
            "SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c"  # pragma: allowlist secret
        )
        hex_key = f"{'a1b2c3d4' * 4}-12345678-9abcdef0"
        sample_uuid = "12345678-1234-5678-1234-567812345678"
        rec = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname="test.py",
            lineno=1,
            msg=f"Authorization: Bearer {jwt}. Key={hex_key} id={sample_uuid}",
            args=(),
            exc_info=None,
        )
        assert rf.filter(rec) is True
        assert rec.msg == f"Authorization: Bearer [REDACTED_JWT]. Key=[REDACTED] id={sample_uuid}"
        assert rf._redact_str(f"token={jwt}") == "token=[REDACTED_JWT]"

        class _ExplodingModel:
            def model_dump(self) -> dict[str, Any]:
                raise RuntimeError("dump failed")

        captured: list[logging.LogRecord] = []

        class _CaptureHandler(logging.Handler):
            def emit(self, record: logging.LogRecord) -> None:
                captured.append(record)

        filters_logger = logging.getLogger("mailgun.filters")
        prev_level = filters_logger.level
        handler = _CaptureHandler()
        filters_logger.setLevel(logging.DEBUG)
        filters_logger.addHandler(handler)
        try:
            assert rf._redact_object(_ExplodingModel(), 0) == {}
            assert captured == []
        finally:
            filters_logger.removeHandler(handler)
            filters_logger.setLevel(prev_level)

    def test_redacts_url_userinfo_dict_keys_and_exc_info(self) -> None:
        rf = RedactingFilter()
        url_with_secret = (
            "https://api:supersecretpass@api.mailgun.net/v3"  # pragma: allowlist secret
        )
        assert rf._redact_str(url_with_secret) == "https://api:[REDACTED]@api.mailgun.net/v3"
        redacted_dict = rf._deep_redact({"key-secretkey123": "val"}, 0)  # pragma: allowlist secret
        assert redacted_dict == {"key-[REDACTED]": "val"}

        try:
            raise ValueError("boom key-excsecret123")  # pragma: allowlist secret
        except ValueError:
            import sys

            exc_info = sys.exc_info()
            record = logging.LogRecord(
                name="mailgun.client",
                level=logging.ERROR,
                pathname=__file__,
                lineno=1,
                msg="failed",
                args=(),
                exc_info=exc_info,
            )
            assert rf.filter(record) is True
            formatted = logging.Formatter().format(record)
            assert "excsecret123" not in formatted
            assert "key-[REDACTED]" in formatted
