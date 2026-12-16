"""Unit tests for v1.12.0 security, TLS, and RedactingFilter hardening."""

from __future__ import annotations

import logging
import ssl
from types import MappingProxyType, SimpleNamespace
from typing import TYPE_CHECKING
from unittest.mock import MagicMock

import pytest

from mailgun.filters import RedactingFilter
from mailgun.security import (
    ALLOWED_HOSTS,
    ALLOWED_SCHEMES,
    ALLOWED_SUFFIXES,
    LOOPBACK_HOSTS,
    PREFERRED_TLS12_CIPHERS,
    SecureHTTPAdapter,
    SecurityGuard,
    SpamGuard,
    _build_tls_context,
)


if TYPE_CHECKING:
    from pathlib import Path


class _NoEncodeAsciiStr(str):  # ruff: ignore[subclass-builtin]
    """String subclass that fails if encode() is called on an ASCII fast path."""

    __slots__ = ()

    def encode(self, encoding: str = "utf-8", errors: str = "strict") -> bytes:
        msg = f"Unexpected encode({encoding!r}, {errors!r}) on ASCII HTML"
        raise AssertionError(msg)


class TestSecurityConstantsAndUrlGuards:
    """Verify consolidated URL constants and unified host/scheme/userinfo guards."""

    def test_consolidated_module_and_class_constants(self) -> None:
        assert frozenset({"localhost", "127.0.0.1", "::1"}) == LOOPBACK_HOSTS
        assert SecurityGuard.LOOPBACK_HOSTS is LOOPBACK_HOSTS
        assert SecurityGuard.ALLOWED_SCHEMES is ALLOWED_SCHEMES
        assert SecurityGuard.ALLOWED_SUFFIXES is ALLOWED_SUFFIXES
        assert "::1" in ALLOWED_HOSTS
        assert "::1" in SecurityGuard.ALLOWED_API_HOSTS

    @pytest.mark.parametrize(
        "bad_url",
        [
            "https://user:pass@api.mailgun.net/v3",  # pragma: allowlist secret
            "http://user:pass@localhost:8000/v3",  # pragma: allowlist secret
            "https://api_key@api.mailgun.net/v3",
        ],
    )
    def test_userinfo_rejected_in_both_url_guards(self, bad_url: str) -> None:
        with pytest.raises(ValueError, match="userinfo"):
            SecurityGuard.sanitize_api_url(bad_url)
        with pytest.raises(ValueError, match="userinfo"):
            SecurityGuard.validate_mailgun_url(bad_url)

    @pytest.mark.parametrize(
        "spoofed_host",
        [
            "evil.localhost",
            "1.127.0.0.1",
            "evilmailgun.net",
        ],
    )
    def test_spoofed_suffixes_rejected(
        self,
        spoofed_host: str,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        with pytest.raises(ValueError, match="CWE-918"):
            SecurityGuard.validate_mailgun_url(f"https://{spoofed_host}/v3")
        with pytest.raises(ValueError, match="CWE-319"):
            SecurityGuard.sanitize_api_url(f"http://{spoofed_host}/v3")

        with caplog.at_level(logging.WARNING):
            SecurityGuard.sanitize_api_url(f"https://{spoofed_host}/v3")
        assert f"Invalid API host '{spoofed_host}'" in caplog.text

    def test_ipv6_loopback_http_allowed_in_both_guards(self) -> None:
        assert SecurityGuard.sanitize_api_url("http://[::1]:8000/") == "http://[::1]:8000"
        assert SecurityGuard.validate_mailgun_url("http://[::1]:8000/v3") == "http://[::1]:8000/v3"


class TestTlsHardeningAndMtlsIsolation:
    """Verify AEAD cipher enforcement, SSLContext bounds, and mTLS isolation."""

    def test_build_tls_context_enforces_documented_aead_ciphers(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        assert (
            PREFERRED_TLS12_CIPHERS
            == "ECDHE+AESGCM:ECDHE+CHACHA20:DHE+AESGCM:!aNULL:!eNULL:!MD5:!3DES:!RC4:!SHA1:!kRSA"
        )
        real_create_default = ssl.create_default_context
        recorded_ciphers: list[str] = []

        def _spy_default_context(*args: object, **kwargs: object) -> ssl.SSLContext:
            ctx = real_create_default(*args, **kwargs)  # type: ignore[arg-type]
            orig_set_ciphers = ctx.set_ciphers

            def _spy_set_ciphers(cipherlist: str) -> None:
                recorded_ciphers.append(cipherlist)
                orig_set_ciphers(cipherlist)

            monkeypatch.setattr(ctx, "set_ciphers", _spy_set_ciphers)
            return ctx

        monkeypatch.setattr("mailgun.security.ssl.create_default_context", _spy_default_context)
        ctx = _build_tls_context()
        assert recorded_ciphers == [PREFERRED_TLS12_CIPHERS]
        assert ctx.minimum_version >= ssl.TLSVersion.TLSv1_2

    @pytest.mark.filterwarnings("ignore:ssl.TLSVersion.TLSv1_1 is deprecated:DeprecationWarning")
    def test_validate_ssl_context_type_and_tls_version_bounds(self) -> None:
        fake_ctx = SimpleNamespace(
            verify_mode=ssl.CERT_REQUIRED,
            check_hostname=True,
            minimum_version=ssl.TLSVersion.TLSv1_2,
            maximum_version=ssl.TLSVersion.TLSv1_3,
        )
        with pytest.raises(TypeError, match=r"ssl\.SSLContext"):
            SecurityGuard.validate_ssl_context(fake_ctx)  # type: ignore[arg-type]

        low_min_ctx = ssl.create_default_context()
        low_min_ctx.minimum_version = ssl.TLSVersion.TLSv1_1
        with pytest.raises(ValueError, match="TLSv1_2"):
            SecurityGuard.validate_ssl_context(low_min_ctx)

        low_max_ctx = ssl.create_default_context()
        low_max_ctx.maximum_version = ssl.TLSVersion.TLSv1_1
        with pytest.raises(ValueError, match="TLSv1_2"):
            SecurityGuard.validate_ssl_context(low_max_ctx)

        valid_ctx = ssl.create_default_context()
        valid_ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        valid_ctx.maximum_version = ssl.TLSVersion.MAXIMUM_SUPPORTED
        assert SecurityGuard.validate_ssl_context(valid_ctx) is valid_ctx

    def test_cert_verify_preserves_custom_ssl_context_with_per_call_cert(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        cert_file = tmp_path / "client.pem"
        key_file = tmp_path / "client.key"
        cert_file.write_text("cert", encoding="utf-8")
        key_file.write_text("key", encoding="utf-8")

        custom_ctx = _build_tls_context()
        custom_ctx.minimum_version = ssl.TLSVersion.TLSv1_3
        custom_load_spy = MagicMock()
        monkeypatch.setattr(custom_ctx, "load_cert_chain", custom_load_spy)

        loaded_on_clone: list[tuple[object, object]] = []
        orig_load_cert_chain = ssl.SSLContext.load_cert_chain

        def _intercept_load(
            self_ctx: ssl.SSLContext,
            certfile: object,
            keyfile: object = None,
            password: object = None,
        ) -> None:
            if self_ctx is custom_ctx:
                raise AssertionError("Shared custom _ssl_context must not be mutated")
            loaded_on_clone.append((certfile, keyfile))

        monkeypatch.setattr(ssl.SSLContext, "load_cert_chain", _intercept_load)
        assert orig_load_cert_chain is not None

        adapter = SecureHTTPAdapter(ssl_context=custom_ctx)
        try:
            conn = SimpleNamespace(ssl_context=None, ca_certs="orig", ca_cert_dir="orig")
            adapter.cert_verify(
                conn,
                "https://api.mailgun.net/v3",
                True,
                (str(cert_file), str(key_file)),
            )
            assert conn.ssl_context is not custom_ctx
            assert isinstance(conn.ssl_context, ssl.SSLContext)
            assert conn.ssl_context.minimum_version == ssl.TLSVersion.TLSv1_3
            assert loaded_on_clone == [(str(cert_file), str(key_file))]
            custom_load_spy.assert_not_called()
        finally:
            adapter.close()


class TestSpamGuardAsciiFastPath:
    """Verify SpamGuard.check_html skips UTF-8 encoding for ASCII payloads."""

    def test_ascii_html_skips_encode_allocation(self) -> None:
        html = _NoEncodeAsciiStr("<p>Hello <b>world</b></p>")
        report = SpamGuard.check_html(html)
        assert report["is_safe"] is True
        assert report["score"] == 100.0

    def test_non_ascii_html_still_enforces_utf8_byte_limit(self) -> None:
        # 60,000 chars < 100KB char count, but 120,000 bytes > 100KB UTF-8 limit
        html = "é" * 60_000
        report = SpamGuard.check_html(html)
        assert report["is_safe"] is False
        assert "exceeds 100KB" in report["issues"][0]


class TestRedactingFilterHardening:
    """Verify MappingProxyType args and cross-boundary %s redaction."""

    def test_mapping_proxy_args_redacted_without_breaking_formatting(self) -> None:
        rf = RedactingFilter()
        record = logging.LogRecord(
            name="mailgun.test",
            level=logging.INFO,
            pathname="test.py",
            lineno=1,
            msg="User %(user)s key %(secret)s",
            args=MappingProxyType({"user": "alice", "secret": "key-1234567890abcdef"}),  # type: ignore[arg-type]  # pragma: allowlist secret
            exc_info=None,
        )
        assert rf.filter(record) is True
        assert isinstance(record.args, dict)
        assert record.getMessage() == "User alice key key-[REDACTED]"

    def test_cross_boundary_percent_s_secret_redaction(self) -> None:
        rf = RedactingFilter()
        record = logging.LogRecord(
            name="mailgun.test",
            level=logging.INFO,
            pathname="test.py",
            lineno=1,
            msg="Authorization: Bearer %s",
            args=("tok_secret_value_12345",),  # pragma: allowlist secret
            exc_info=None,
        )
        assert rf.filter(record) is True
        assert record.getMessage() == "Authorization: Bearer [REDACTED]"

        userinfo_record = logging.LogRecord(
            name="mailgun.test",
            level=logging.INFO,
            pathname="test.py",
            lineno=1,
            msg="https://%s:%s@api.mailgun.net/v3",
            args=("alice", "s3cr3t"),
            exc_info=None,
        )
        assert rf.filter(userinfo_record) is True
        assert userinfo_record.getMessage() == "https://alice:[REDACTED]@api.mailgun.net/v3"

        benign_record = logging.LogRecord(
            name="mailgun.test",
            level=logging.INFO,
            pathname="test.py",
            lineno=1,
            msg="Normal %s message",
            args=("hello",),
            exc_info=None,
        )
        assert rf.filter(benign_record) is True
        assert benign_record.args == ("hello",)
        assert benign_record.getMessage() == "Normal hello message"
