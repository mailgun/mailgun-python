"""Comprehensive unit tests for NSA PQC/P-384 TLS and security.py >=98.5% coverage."""

from __future__ import annotations

import errno
import io
import os
import socket
import ssl
import time
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from mailgun.security import (
    PREFERRED_TLS_GROUPS_DEFAULT,
    PREFERRED_TLS_GROUPS_STRICT,
    IdempotencyGuard,
    SecureHTTPAdapter,
    SecurityGuard,
    SpamGuard,
    _build_tls_context,
    _configure_tls_groups,
    _create_tls_context,
    _default_socket_options,
)


class _DummySSLNoSetGroups:
    pass


class _DummySSLWithGroups:
    def __init__(self, available: Any = None, *, raise_on_set: bool = False) -> None:
        self._available = available
        self._raise_on_set = raise_on_set
        self.set_calls: list[str] = []

    def get_groups(self) -> Any:
        return self._available

    def set_groups(self, groups: str) -> None:
        if self._raise_on_set:
            raise ssl.SSLError("set_groups failed")
        self.set_calls.append(groups)


class _DummySSLSetOnly:
    def __init__(self, *, raise_on_set: bool = False) -> None:
        self._raise_on_set = raise_on_set
        self.set_calls: list[str] = []

    def set_groups(self, groups: str) -> None:
        if self._raise_on_set:
            raise ValueError("bad groups")
        self.set_calls.append(groups)


class TestNSAPQCTLSAndCertVerify:
    """Tests for PQC/P-384 TLS groups, strict mode, socket options, and cert_verify."""

    def test_configure_tls_groups_all_branches(self) -> None:
        assert _configure_tls_groups(_DummySSLNoSetGroups()) == ()  # type: ignore[arg-type]

        # Available groups intersect with candidates
        ctx_avail = _DummySSLWithGroups(available=["X25519MLKEM768", "secp384r1", "secp256r1"])
        selected = _configure_tls_groups(ctx_avail, allow_256bit_ecc=False)  # type: ignore[arg-type]
        assert selected == ("X25519MLKEM768", "secp384r1")
        assert ctx_avail.set_calls == ["X25519MLKEM768:secp384r1"]

        # Available groups have zero overlap with strict candidates
        ctx_empty_overlap = _DummySSLWithGroups(available=["ffdhe2048"])
        assert _configure_tls_groups(ctx_empty_overlap, allow_256bit_ecc=False) == ()  # type: ignore[arg-type]

        # Available groups overlap but set_groups raises SSLError
        ctx_set_err = _DummySSLWithGroups(available=["secp384r1"], raise_on_set=True)
        assert _configure_tls_groups(ctx_set_err, allow_256bit_ecc=False) == ()  # type: ignore[arg-type]

        # No get_groups -> falls back to full candidate list
        ctx_no_get = _DummySSLSetOnly()
        res = _configure_tls_groups(ctx_no_get, allow_256bit_ecc=True)  # type: ignore[arg-type]
        assert res == PREFERRED_TLS_GROUPS_DEFAULT
        assert ctx_no_get.set_calls == [":".join(PREFERRED_TLS_GROUPS_DEFAULT)]

        # No get_groups and set_groups raises ValueError
        ctx_no_get_err = _DummySSLSetOnly(raise_on_set=True)
        assert _configure_tls_groups(ctx_no_get_err, allow_256bit_ecc=False) == ()  # type: ignore[arg-type]

    def test_get_groups_not_implemented_on_old_openssl(self) -> None:
        """Python 3.15+ get_groups() raises NotImplementedError with OpenSSL < 3.5 (issue #94)."""
        error = NotImplementedError("Getting implemented groups requires OpenSSL 3.5 or later.")

        # OpenSSL accepts the full candidate list
        ctx_accepts = MagicMock()
        ctx_accepts.get_groups.side_effect = error
        assert _configure_tls_groups(ctx_accepts) == PREFERRED_TLS_GROUPS_DEFAULT
        ctx_accepts.set_groups.assert_called_once_with(":".join(PREFERRED_TLS_GROUPS_DEFAULT))

        # OpenSSL rejects the unknown ML-KEM group names -> no-op
        ctx_rejects = MagicMock()
        ctx_rejects.get_groups.side_effect = error
        ctx_rejects.set_groups.side_effect = ssl.SSLError("unsupported group")
        assert _configure_tls_groups(ctx_rejects) == ()

        # The full context build must succeed, whatever Python/OpenSSL runs the tests
        with (
            patch.object(ssl.SSLContext, "get_groups", side_effect=error, create=True),
            patch.object(
                ssl.SSLContext,
                "set_groups",
                side_effect=ssl.SSLError("unsupported group"),
                create=True,
            ) as set_groups,
        ):
            assert isinstance(_build_tls_context(), ssl.SSLContext)
            set_groups.assert_called_once()

    def test_strict_pqc_env_and_create_tls_context(self, monkeypatch: pytest.MonkeyPatch) -> None:
        cache_clear = getattr(_create_tls_context, "cache_clear", None)
        if callable(cache_clear):
            cache_clear()
        try:
            monkeypatch.setenv("MAILGUN_TLS_STRICT_PQC", "1")
            ctx = SecurityGuard.create_tls_context()
            assert isinstance(ctx, ssl.SSLContext)
            assert ctx.minimum_version == ssl.TLSVersion.TLSv1_2

            ctx_explicit = SecurityGuard.create_tls_context(allow_256bit_ecc=True)
            assert ctx_explicit is not ctx
            assert PREFERRED_TLS_GROUPS_STRICT[0] == "SecP384r1MLKEM1024"
        finally:
            if callable(cache_clear):
                cache_clear()

    def test_default_socket_options_and_op_no_compression_absent(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        opts = _default_socket_options()
        if hasattr(socket, "SO_KEEPALIVE"):
            assert (socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1) in opts
            # Calling again with keepalive already in default_socket_options
            with patch(
                "mailgun.security.HTTPConnection.default_socket_options",
                [(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)],
            ):
                opts2 = _default_socket_options()
                assert opts2.count((socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)) == 1

        monkeypatch.delattr(ssl, "OP_NO_COMPRESSION", raising=False)
        ctx = _build_tls_context()
        assert isinstance(ctx, ssl.SSLContext)

    def test_secure_http_adapter_cert_verify_ca_and_client_cert(self, tmp_path: Path) -> None:
        import certifi

        ca_file = certifi.where()
        cert_file = tmp_path / "client.pem"
        cert_file.write_text("dummy cert")
        key_file = tmp_path / "client.key"
        key_file.write_text("dummy key")

        adapter = SecureHTTPAdapter()
        conn = MagicMock()

        with (
            patch("requests.adapters.HTTPAdapter.cert_verify") as mock_super_verify,
            patch.object(ssl.SSLContext, "load_cert_chain") as mock_load_cert,
        ):
            # Tuple (cert, key) with custom CA
            adapter.cert_verify(
                conn, "https://api.mailgun.net", ca_file, (str(cert_file), str(key_file))
            )
            mock_super_verify.assert_called_once()
            mock_load_cert.assert_called_once_with(certfile=str(cert_file), keyfile=str(key_file))
            assert isinstance(conn.ssl_context, ssl.SSLContext)
            assert conn.ca_certs is None
            assert conn.ca_cert_dir is None

            # Single cert path with verify=True
            mock_load_cert.reset_mock()
            adapter.cert_verify(conn, "https://api.mailgun.net", True, str(cert_file))
            mock_load_cert.assert_called_once_with(certfile=str(cert_file))

            # CA bundle without client cert reuses cached SSLContext; with cert isolates it
            adapter.cert_verify(conn, "https://api.mailgun.net", ca_file, None)
            ctx_first = conn.ssl_context
            adapter.cert_verify(conn, "https://api.mailgun.net", ca_file, None)
            assert conn.ssl_context is ctx_first

            adapter.cert_verify(conn, "https://api.mailgun.net", ca_file, str(cert_file))
            assert conn.ssl_context is not ctx_first

            # Custom adapter ssl_context with verify=True preserves custom ctx & clears ca_certs
            custom_ctx = ssl.create_default_context()
            custom_adapter = SecureHTTPAdapter(ssl_context=custom_ctx)
            custom_adapter.cert_verify(conn, "https://api.mailgun.net", True, None)
            assert conn.ssl_context is custom_ctx
            assert conn.ca_certs is None
            assert conn.ca_cert_dir is None


class TestSecurityGuardValidationBranches:
    """Tests covering remaining branches in SecurityGuard and helpers."""

    def test_resolve_tls_verify_all_branches(self, tmp_path: Path) -> None:
        assert SecurityGuard.resolve_tls_verify(True) is True
        with pytest.raises(ValueError, match="CWE-295"):
            SecurityGuard.resolve_tls_verify(False)
        with pytest.raises(ValueError, match="CWE-295"):
            SecurityGuard.resolve_tls_verify(None)
        with pytest.raises(ValueError, match="cannot be empty"):
            SecurityGuard.resolve_tls_verify("   ")
        with pytest.raises(ValueError, match="does not exist"):
            SecurityGuard.resolve_tls_verify(tmp_path / "missing.pem")
        with pytest.raises(ValueError, match="Invalid TLS verify value"):
            SecurityGuard.resolve_tls_verify(123)

        pem = tmp_path / "ca.pem"
        pem.write_text("cert")
        assert SecurityGuard.resolve_tls_verify(pem) == str(pem)

    def test_sanitize_api_url_and_domain_encoding_edges(self) -> None:
        with pytest.raises(ValueError, match="Protocol-relative"):
            SecurityGuard.sanitize_api_url("//evil.com")
        with pytest.raises(ValueError, match="Forbidden URL scheme"):
            SecurityGuard.sanitize_api_url("ftp://api.mailgun.net")

        # Triple URL-encoded domain triggers CWE-116
        triple_encoded = "example%25252Ecom"
        with pytest.raises(ValueError, match="Excessive URL encoding"):
            SecurityGuard.sanitize_domain(triple_encoded)

    def test_sanitize_headers_none_and_non_latin1(self) -> None:
        raw: dict[Any, Any] = {None: "ignored", "X-Empty": None, "X-List": ["a", None, "b"]}
        sanitized = SecurityGuard.sanitize_headers(raw)
        assert sanitized == {"X-Empty": "", "X-List": "a, b"}

        with pytest.raises(UnicodeEncodeError, match="ISO-8859-1"):
            SecurityGuard.sanitize_headers({"X-Bad": "привіт"})

        # Without sys in sys.modules branch
        with patch.dict("sys.modules"):
            import sys

            sys.modules.pop("sys", None)
            with pytest.raises(ValueError, match="CRLF injection"):
                SecurityGuard.sanitize_headers({"X-Bad": "val\r\n"})
            with pytest.raises(ValueError, match="Control characters"):
                SecurityGuard.validate_no_control_characters("bad\x00", "ctx")

    def test_sanitize_path_segment_and_validate_url_edges(self) -> None:
        with patch.dict("sys.modules"):
            import sys

            sys.modules.pop("sys", None)
            with pytest.raises(ValueError, match="Forbidden control characters"):
                SecurityGuard.sanitize_path_segment("abc\x00")
            with pytest.raises(ValueError, match="Path traversal"):
                SecurityGuard.sanitize_path_segment("a..b")
            with pytest.raises(ValueError, match="Forbidden URL scheme"):
                SecurityGuard.validate_mailgun_url("ftp://api.mailgun.net")
            with pytest.raises(ValueError, match="Untrusted external hostname"):
                SecurityGuard.validate_mailgun_url("https://evil.example.com")

        with pytest.raises(ValueError, match="Control characters detected in URL"):
            SecurityGuard.validate_mailgun_url("https://api.mailgun.net/\n")
        with pytest.raises(ValueError, match="Embedded URL userinfo"):
            SecurityGuard.validate_mailgun_url(
                "https://user:pass@api.mailgun.net"  # pragma: allowlist secret
            )  # pragma: allowlist secret
        with pytest.raises(ValueError, match="Plaintext HTTP is forbidden"):
            SecurityGuard.validate_mailgun_url("http://api.mailgun.net")

    def test_validate_attachment_path_sensitive_components(self, tmp_path: Path) -> None:
        # Nested directory named 'etc' outside /tmp triggers forbidden_components check
        etc_dir = tmp_path / "etc"
        etc_dir.mkdir()
        secret_file = etc_dir / "passwd"
        secret_file.write_text("x")

        # Force tempfile.gettempdir() to a different path so temp_dir bypass does not trigger
        other_tmp = tmp_path / "other_tmp"
        other_tmp.mkdir()
        with (
            patch("mailgun.security.tempfile.gettempdir", return_value=str(other_tmp)),
            pytest.raises(ValueError, match="sensitive OS system directories"),
        ):
            SecurityGuard.validate_attachment_path(secret_file)

    def test_verify_webhook_signature_empty_key_and_bool_timestamp(self) -> None:
        with pytest.raises(ValueError, match="Signing key cannot be empty"):
            SecurityGuard.verify_webhook("   ", "tok", int(time.time()), "sig")
        with pytest.raises(TypeError, match="cannot be a boolean"):
            SecurityGuard.verify_webhook("key", "tok", True, "sig")  # type: ignore[arg-type]

    def test_open_safe_file_enosys_and_not_implemented_fallbacks(self, tmp_path: Path) -> None:
        f = tmp_path / "sample.txt"
        f.write_bytes(b"hello")

        real_open = os.open

        # 1. ENOSYS fallback when not a symlink -> succeeds via os.O_RDONLY
        def _enosys_then_ok(path: Any, flags: int, *args: Any, **kwargs: Any) -> int:
            if hasattr(os, "O_NOFOLLOW") and (flags & os.O_NOFOLLOW):
                raise OSError(errno.ENOSYS, "not supported")
            return real_open(path, flags, *args, **kwargs)

        with (
            patch("mailgun.security.os.open", side_effect=_enosys_then_ok),
            SecurityGuard.open_safe_file(f) as fh,
        ):
            assert fh.read() == b"hello"

        # 2. ENOSYS when is_symlink becomes True (TOCTOU) -> raises ValueError
        with (
            patch("mailgun.security.os.O_NOFOLLOW", 0x20000, create=True),
            patch("mailgun.security.os.open", side_effect=OSError(errno.ENOSYS, "not supported")),
            patch.object(Path, "is_symlink", side_effect=[False, True]),
            pytest.raises(ValueError, match="CWE-59"),
        ):
            SecurityGuard.open_safe_file(f)

        # 3. Other OSError -> re-raises
        with (
            patch("mailgun.security.os.open", side_effect=OSError(errno.EACCES, "denied")),
            pytest.raises(OSError, match="denied"),
        ):
            SecurityGuard.open_safe_file(f)

        # 4. NotImplementedError when is_symlink becomes True -> raises ValueError
        with (
            patch("mailgun.security.os.open", side_effect=NotImplementedError("virtual fs")),
            patch.object(Path, "is_symlink", side_effect=[False, True]),
            pytest.raises(ValueError, match="CWE-59"),
        ):
            SecurityGuard.open_safe_file(f)


class TestSpamGuardAndIdempotencyBranches:
    """Tests for SpamGuard and IdempotencyGuard uncovered branches."""

    def test_spam_guard_bytes_empty_and_multibyte_100kb(self) -> None:
        rep_empty = SpamGuard.check_html(b"   \n\t ")
        assert rep_empty["is_safe"] is False
        assert "empty" in rep_empty["issues"][0].lower()

        # >100KB in char length
        rep_over_chars = SpamGuard.check_html("a" * (SpamGuard.MAX_HTML_SIZE_BYTES + 1))
        assert rep_over_chars["is_safe"] is False
        assert "Validation aborted" in rep_over_chars["issues"][0]

        # <=100KB in chars, >100KB in UTF-8 bytes (2-byte/3-byte chars)
        multibyte = "я" * 60000  # 60,000 chars (< 102,400), 120,000 bytes (> 102,400)
        rep_over_bytes = SpamGuard.check_html(multibyte)
        assert rep_over_bytes["is_safe"] is False
        assert "Validation aborted" in rep_over_bytes["issues"][0]

    def test_idempotency_guard_stream_and_file_item_branches(self) -> None:
        class _Unseekable:
            def read(self, n: int = -1) -> bytes:
                return b""

            def seekable(self) -> bool:
                return False

        h1 = IdempotencyGuard._hash_readable_stream(_Unseekable())
        assert len(h1) == 64

        class _SeekRaises:
            def seekable(self) -> bool:
                return True

            def tell(self) -> int:
                return 0

            def seek(self, pos: int) -> None:
                raise OSError("cannot seek")

        h2 = IdempotencyGuard._hash_readable_stream(_SeekRaises())
        assert len(h2) == 64

        # Non-tuple/single-element file item fallback
        fp = IdempotencyGuard._fingerprint_file_item(b"raw-bytes")
        assert fp.startswith("attachment_")
        fp_stream = IdempotencyGuard._fingerprint_file_item(io.BytesIO(b"hello"))
        assert fp_stream.startswith("attachment_")


def test_round5_security_hardening_guards() -> None:
    """Verify webhook bounds, case-insensitive idempotency header, and SSLContext validation."""
    import math
    import ssl

    with pytest.raises(ValueError, match="finite"):
        SecurityGuard.verify_webhook(
            "secret-key",
            "tok",
            "1700000000",
            "sig",
            max_age_seconds=float("inf"),  # type: ignore[arg-type]
        )
    with pytest.raises(TypeError, match="finite int or float"):
        SecurityGuard.verify_webhook(
            "secret-key",
            "tok",
            "1700000000",
            "sig",
            max_age_seconds="900",  # type: ignore[arg-type]
        )
    with pytest.raises(ValueError, match="negative"):
        SecurityGuard.verify_webhook(
            "secret-key",
            "tok",
            "-1",
            "sig",
            max_age_seconds=0,
        )
    assert math.isfinite(900)

    k1 = IdempotencyGuard.generate_key(
        "example.com",
        {"from": "a@b.com", "to": "c@d.com", "h:x-idempotency-key": "abc"},
    )
    k2 = IdempotencyGuard.generate_key(
        "example.com",
        {"from": "a@b.com", "to": "c@d.com", "h:X-Idempotency-Key": "xyz"},
    )
    assert k1 == k2

    insecure_no_verify = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    insecure_no_verify.check_hostname = False
    insecure_no_verify.verify_mode = ssl.CERT_NONE
    with pytest.raises(ValueError, match="CERT_REQUIRED"):
        SecureHTTPAdapter(ssl_context=insecure_no_verify)

    insecure_no_host = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    insecure_no_host.check_hostname = False
    with pytest.raises(ValueError, match="check_hostname=True"):
        SecureHTTPAdapter(ssl_context=insecure_no_host)

    custom_ca_ctx = ssl.create_default_context()
    adapter = SecureHTTPAdapter(ssl_context=custom_ca_ctx)
    assert adapter._ssl_context is custom_ca_ctx


def test_security_guard_attachment_size_and_webhook_edge_branches(tmp_path: Path) -> None:
    """Cover remaining path validation, file size, and webhook timestamp edge branches."""
    # Empty path and control characters in validate_attachment_path (lines 804-805)
    with pytest.raises(ValueError, match="control characters"):
        SecurityGuard.validate_attachment_path("")
    with pytest.raises(ValueError, match="control characters"):
        SecurityGuard.validate_attachment_path("bad\x00file.txt")

    # OSError during target_path resolution (lines 810-812)
    with (
        patch.object(Path, "resolve", side_effect=OSError("resolve boom")),
        pytest.raises(ValueError, match="OS resolution error"),
    ):
        SecurityGuard.validate_attachment_path(tmp_path / "a.txt")

    # OSError during safe_base_dir resolution (lines 821-823)
    valid_file = tmp_path / "ok.txt"
    valid_file.write_text("ok")
    with (
        patch.object(
            Path,
            "resolve",
            side_effect=[valid_file, OSError("bad base")],
        ),
        pytest.raises(ValueError, match="Invalid safe_base_dir path"),
    ):
        SecurityGuard.validate_attachment_path(valid_file, safe_base_dir=tmp_path)

    # Non-temp file without forbidden components returns resolved path (branch 859->864)
    safe_non_temp = Path("/opt/mailgun_uploads/ok.txt")
    with (
        patch.object(Path, "resolve", side_effect=[safe_non_temp, Path("/opt/mailgun_other_tmp")]),
        patch.object(Path, "exists", return_value=True),
        patch.object(Path, "is_file", return_value=True),
    ):
        assert SecurityGuard.validate_attachment_path(safe_non_temp) == safe_non_temp

    # OSError during check_file_size stat/is_file (lines 881-883)
    with (
        patch.object(Path, "is_file", side_effect=OSError("stat boom")),
        pytest.raises(ValueError, match="Invalid or inaccessible file path"),
    ):
        SecurityGuard.check_file_size(valid_file)

    # Non-int/non-str timestamp (line 951) and oversized digit string ValueError (lines 972-973)
    with pytest.raises(TypeError, match="valid integer"):
        SecurityGuard.verify_webhook("secret-key", "tok", 123.45, "sig")  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="valid integer"):
        SecurityGuard.verify_webhook("secret-key", "tok", "1" * 5000, "sig")
