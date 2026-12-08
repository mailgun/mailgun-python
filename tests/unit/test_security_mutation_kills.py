from __future__ import annotations

import contextlib
import errno
import hashlib
import hmac
import io
import logging
import os
import socket
import ssl
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from mailgun.security import (
    PREFERRED_TLS_GROUPS_DEFAULT,
    PREFERRED_TLS_GROUPS_STRICT,
    IdempotencyGuard,
    SecretAuth,
    SecureHTTPAdapter,
    SecurityGuard,
    SpamGuard,
    _build_tls_context,
    _configure_tls_groups,
    _create_tls_context,
    _default_socket_options,
)


def _capture_audits(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, tuple[object, ...]]]:
    events: list[tuple[str, tuple[object, ...]]] = []
    monkeypatch.setattr(sys, "audit", lambda event, *args: events.append((event, args)))
    return events


def _clear_tls_cache() -> None:
    cache_clear = getattr(_create_tls_context, "cache_clear", None)
    if callable(cache_clear):
        cache_clear()


class TestTlsAndAdapterMutations:
    def test_configure_tls_groups_default_and_strict(self) -> None:
        applied: list[str] = []
        ctx = SimpleNamespace(
            get_groups=lambda: ["prime256v1", "secp384r1", "X25519"],
            set_groups=applied.append,
        )
        res_default = _configure_tls_groups(ctx)  # type: ignore[arg-type]
        assert res_default == ("secp384r1", "X25519", "prime256v1")
        assert applied[-1] == "secp384r1:X25519:prime256v1"

        res_strict = _configure_tls_groups(ctx, allow_256bit_ecc=False)  # type: ignore[arg-type]
        assert res_strict == ("secp384r1",)
        assert applied[-1] == "secp384r1"
        assert "prime256v1" in PREFERRED_TLS_GROUPS_DEFAULT
        assert "prime256v1" not in PREFERRED_TLS_GROUPS_STRICT

    def test_configure_tls_groups_edge_cases(self) -> None:
        assert _configure_tls_groups(object()) == ()  # type: ignore[arg-type]

        no_overlap = SimpleNamespace(
            get_groups=lambda: ["secp224r1"],
            set_groups=MagicMock(),
        )
        assert _configure_tls_groups(no_overlap) == ()  # type: ignore[arg-type]
        no_overlap.set_groups.assert_not_called()

        failing_set = SimpleNamespace(
            get_groups=lambda: ["secp384r1"],
            set_groups=MagicMock(side_effect=ssl.SSLError("unsupported")),
        )
        assert _configure_tls_groups(failing_set) == ()  # type: ignore[arg-type]

        non_iterable_groups = SimpleNamespace(
            get_groups=lambda: 123,
            set_groups=MagicMock(),
        )
        assert _configure_tls_groups(non_iterable_groups) == PREFERRED_TLS_GROUPS_DEFAULT  # type: ignore[arg-type]

    def test_build_and_create_tls_context(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        _clear_tls_cache()
        ca_bundle_path = str(tmp_path / "custom-ca.pem")
        captured_ca: list[str | None] = []
        real_create = ssl.create_default_context

        def fake_create_default_context(*, cafile: str | None = None) -> ssl.SSLContext:
            captured_ca.append(cafile)
            return real_create(cafile=None)

        monkeypatch.setattr(ssl, "create_default_context", fake_create_default_context)
        try:
            ctx = _build_tls_context(ca_bundle=ca_bundle_path, allow_256bit_ecc=False)
            assert captured_ca == [ca_bundle_path]
            assert ctx.minimum_version == ssl.TLSVersion.TLSv1_2
            if hasattr(ssl, "OP_NO_COMPRESSION"):
                assert ctx.options & ssl.OP_NO_COMPRESSION

            cached_1 = SecurityGuard.create_tls_context(ca_bundle=None, allow_256bit_ecc=True)
            cached_2 = SecurityGuard.create_tls_context(ca_bundle=None, allow_256bit_ecc=True)
            assert cached_1 is cached_2
        finally:
            _clear_tls_cache()

    def test_default_socket_options_and_adapter_wiring(self) -> None:
        opts = _default_socket_options()
        keepalive = (socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        assert opts.count(keepalive) == 1

        custom_ctx = _build_tls_context()
        adapter = SecureHTTPAdapter(ssl_context=custom_ctx)
        try:
            assert adapter._get_secure_ssl_context() is custom_ctx
            pm = adapter.proxy_manager_for("http://127.0.0.1:8888")
            assert pm.connection_pool_kw["ssl_context"] is custom_ctx
            assert pm.connection_pool_kw["socket_options"] == opts
        finally:
            adapter.close()

    def test_cert_verify_isolates_ca_and_client_cert(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        ca_file = tmp_path / "ca.pem"
        ca_file.write_text("dummy", encoding="utf-8")
        cert_file = tmp_path / "client.pem"
        key_file = tmp_path / "client.key"
        cert_file.write_text("cert", encoding="utf-8")
        key_file.write_text("key", encoding="utf-8")

        loaded: list[tuple[object, object]] = []
        fake_isolated = MagicMock()

        def _record_cert_chain(certfile: object, keyfile: object = None) -> None:
            loaded.append((certfile, keyfile))

        fake_isolated.load_cert_chain.side_effect = _record_cert_chain

        adapter = SecureHTTPAdapter()
        try:
            conn = SimpleNamespace(ssl_context="orig", ca_certs="orig_ca", ca_cert_dir="orig_dir")
            monkeypatch.setattr(
                "mailgun.security._build_tls_context",
                lambda ca_bundle=None, **kwargs: fake_isolated,
            )

            adapter.cert_verify(conn, "https://api.mailgun.net/v3", True, None)
            assert conn.ssl_context == "orig"

            adapter.cert_verify(
                conn,
                "https://api.mailgun.net/v3",
                str(ca_file),
                (str(cert_file), str(key_file)),
            )
            assert conn.ssl_context is fake_isolated
            assert conn.ca_certs is None
            assert conn.ca_cert_dir is None
            assert loaded[-1] == (str(cert_file), str(key_file))

            adapter.cert_verify(conn, "https://api.mailgun.net/v3", True, str(cert_file))
            assert loaded[-1] == (str(cert_file), None)
        finally:
            adapter.close()


class TestSecurityGuardBoundaries:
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
        with pytest.raises(ValueError, match="type int"):
            SecurityGuard.resolve_tls_verify(1)

        ca = tmp_path / "ca.pem"
        ca.write_text("ok", encoding="utf-8")
        assert SecurityGuard.resolve_tls_verify(ca) == str(ca)

    def test_sanitize_api_url_and_domain_and_auth(self, caplog: pytest.LogCaptureFixture) -> None:
        assert (
            SecurityGuard.sanitize_api_url("  api.mailgun.net/v3/\r\n ")
            == "https://api.mailgun.net/v3"
        )
        assert SecurityGuard.sanitize_api_url("http://localhost:8000/") == "http://localhost:8000"
        assert SecurityGuard.sanitize_api_url("http://127.0.0.1:8000/") == "http://127.0.0.1:8000"

        with pytest.raises(ValueError, match="CWE-918"):
            SecurityGuard.sanitize_api_url("//evil.example.com")
        with pytest.raises(ValueError, match="Forbidden URL scheme"):
            SecurityGuard.sanitize_api_url("ftp://mailgun.net")
        with pytest.raises(ValueError, match="CWE-319"):
            SecurityGuard.sanitize_api_url("http://api.mailgun.net")

        with caplog.at_level(logging.WARNING):
            assert (
                SecurityGuard.sanitize_api_url("https://proxy.example.org/")
                == "https://proxy.example.org"
            )
        assert "Invalid API host 'proxy.example.org'" in caplog.text

        assert SecurityGuard.validate_auth(None) is None
        auth = SecurityGuard.validate_auth((" api ", " key-123 "))
        assert isinstance(auth, SecretAuth)
        assert tuple(auth) == ("api", "key-123")
        assert str(auth) == "('api', '***REDACTED***')"
        with pytest.raises(ValueError, match="Header Injection"):
            SecurityGuard.validate_auth(("api", "bad\rkey"))

        assert SecurityGuard.sanitize_domain("") is None
        assert SecurityGuard.sanitize_domain("  sub.example.com/\r\n ") == "sub.example.com"
        assert SecurityGuard.sanitize_domain("%2561.com") == "a.com"
        with pytest.raises(ValueError, match="CWE-116"):
            SecurityGuard.sanitize_domain("%25252e%25252e")
        with pytest.raises(ValueError, match="Path traversal"):
            SecurityGuard.sanitize_domain("\uff0e\uff0e")

    def test_sanitize_timeout_exact_boundaries(self) -> None:
        assert SecurityGuard.sanitize_timeout(300.0) == 300.0
        assert SecurityGuard.sanitize_timeout(0.001) == 0.001
        assert SecurityGuard.sanitize_timeout((5, 30)) == (5.0, 30.0)
        assert SecurityGuard.sanitize_timeout(SimpleNamespace(connect=2, read=10)) == (2.0, 10.0)  # type: ignore[arg-type]

        with pytest.raises(ValueError, match="Infinite timeouts are forbidden"):
            SecurityGuard.sanitize_timeout(None)
        with pytest.raises(ValueError, match="exceeds maximum scalar float capacity"):
            SecurityGuard.sanitize_timeout(10**400)
        with pytest.raises(ValueError, match="must be a finite number"):
            SecurityGuard.sanitize_timeout(float("nan"))
        with pytest.raises(ValueError, match="must be a finite number"):
            SecurityGuard.sanitize_timeout(float("inf"))
        with pytest.raises(ValueError, match="strictly positive finite number"):
            SecurityGuard.sanitize_timeout(0)
        with pytest.raises(ValueError, match="strictly positive finite number"):
            SecurityGuard.sanitize_timeout(-1.0)
        with pytest.raises(ValueError, match="maximum allowed boundary of 300 seconds"):
            SecurityGuard.sanitize_timeout(300.01)
        with pytest.raises(ValueError, match=r"exactly two elements: \(connect, read\)"):
            SecurityGuard.sanitize_timeout((1.0,))  # type: ignore[arg-type]
        with pytest.raises(ValueError, match=r"exactly two elements: \(connect, read\)"):
            SecurityGuard.sanitize_timeout((1.0, 2.0, 3.0))  # type: ignore[arg-type]

        for bad_type in (True, False, "10"):
            with pytest.raises(TypeError, match="Timeout must be a numeric value"):
                SecurityGuard.sanitize_timeout(bad_type)  # type: ignore[arg-type]

    def test_headers_path_url_and_files(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        audits = _capture_audits(monkeypatch)
        assert SecurityGuard.sanitize_headers(None) is None
        res = SecurityGuard.sanitize_headers(
            {None: "skip", "X-Empty": None, "X-Tab": "a\tb", "X-List": ["1", None, "2"]},
        )
        assert res == {"X-Empty": "", "X-Tab": "a\tb", "X-List": "1, 2"}

        with pytest.raises(ValueError, match="CRLF injection"):
            SecurityGuard.sanitize_headers({"X-Bad": "val\x00"})
        with pytest.raises(UnicodeEncodeError):
            SecurityGuard.sanitize_headers({"X-Uni": "\u0100"})
        with pytest.raises(ValueError, match="CWE-20"):
            SecurityGuard.validate_no_control_characters("bad\x1f", context="header")
        assert [e[0] for e in audits] == [
            "mailgun.security.header_injection",
            "mailgun.security.header_encoding_divergence",
            "mailgun.security.control_characters",
        ]

        assert SecurityGuard.sanitize_path_segment(None) == ""
        assert SecurityGuard.sanitize_path_segment("a b") == "a%20b"
        assert SecurityGuard.sanitize_path_segment("%2561") == "a"
        with pytest.raises(TypeError, match="Invalid segment type"):
            SecurityGuard.sanitize_path_segment(True)
        with pytest.raises(ValueError, match="CWE-116"):
            SecurityGuard.sanitize_path_segment("%252561")
        with pytest.raises(ValueError, match="CWE-20"):
            SecurityGuard.sanitize_path_segment("a\x00b")
        with pytest.raises(ValueError, match="CWE-22"):
            SecurityGuard.sanitize_path_segment("../etc")
        with pytest.raises(ValueError, match="CWE-94"):
            SecurityGuard.sanitize_path_segment("{{7*7}}")
        with pytest.raises(ValueError, match="CWE-79"):
            SecurityGuard.sanitize_path_segment("<svg onload=alert(1)>")

        assert (
            SecurityGuard.validate_mailgun_url("http://127.0.0.1:8080/v3")
            == "http://127.0.0.1:8080/v3"
        )
        with pytest.raises(ValueError, match="CWE-113"):
            SecurityGuard.validate_mailgun_url("https://api.mailgun.net/\t")
        with pytest.raises(ValueError, match=r"CWE-918.*userinfo"):
            SecurityGuard.validate_mailgun_url(
                "https://user:pass@api.mailgun.net/v3"  # pragma: allowlist secret
            )
        with pytest.raises(ValueError, match="Missing hostname"):
            SecurityGuard.validate_mailgun_url("https:///v3")
        with pytest.raises(ValueError, match=r"CWE-319.*Forbidden URL scheme"):
            SecurityGuard.validate_mailgun_url("ftp://api.mailgun.net/v3")
        with pytest.raises(ValueError, match=r"CWE-319.*Plaintext HTTP"):
            SecurityGuard.validate_mailgun_url("http://api.mailgun.net/v3")
        with pytest.raises(ValueError, match=r"CWE-918.*Untrusted external hostname"):
            SecurityGuard.validate_mailgun_url("https://evil.com/v3")

        exact_25mb = tmp_path / "exact.bin"
        exact_25mb.write_bytes(b"xxxx")
        os.truncate(exact_25mb, 25 * 1024 * 1024)
        SecurityGuard.check_file_size(exact_25mb)

        over_25mb = tmp_path / "over.bin"
        over_25mb.write_bytes(b"xxxx")
        os.truncate(over_25mb, 25 * 1024 * 1024 + 1)
        with pytest.raises(ValueError, match="25MB limit"):
            SecurityGuard.check_file_size(over_25mb)
        with pytest.raises(ValueError, match="not a regular file"):
            SecurityGuard.check_file_size(tmp_path)

        assert SecurityGuard.sanitize_log_trace("ok\r\n\x00") == "ok___"

        link = tmp_path / "link.txt"
        try:
            link.symlink_to(exact_25mb)
        except OSError as exc:
            pytest.skip(f"Symlinks unavailable: {exc}")
        with pytest.raises(ValueError, match="CWE-59"):
            SecurityGuard.open_safe_file(link)

        fallback_fd = os.open(exact_25mb, os.O_RDONLY)
        try:
            monkeypatch.setattr("mailgun.security.os.O_NOFOLLOW", 0x20000, raising=False)
            monkeypatch.setattr(
                "mailgun.security.os.open",
                MagicMock(side_effect=[OSError(errno.ENOSYS, "nosys"), fallback_fd]),
            )
            with SecurityGuard.open_safe_file(exact_25mb) as fh:
                assert fh.read(4) == b"xxxx"
        finally:
            with contextlib.suppress(OSError):
                os.close(fallback_fd)

    def test_verify_webhook_and_normalize_domain(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(
            "mailgun.security.time.time",
            lambda: 1_000_000.0,
        )
        key = "secret-signing-key"
        token = "tok123"
        ts = "999100"  # exactly 900s old -> allowed by > max_age_seconds

        expected_sig = hmac.new(key.encode(), f"{ts}{token}".encode(), hashlib.sha256).hexdigest()
        assert (
            SecurityGuard.verify_webhook(key, token, ts, expected_sig, max_age_seconds=900) is True
        )
        assert (
            SecurityGuard.verify_webhook(key, token, "999099", expected_sig, max_age_seconds=900)
            is False
        )
        assert (
            SecurityGuard.verify_webhook(
                key.encode(),
                token,
                "999099",
                hmac.new(key.encode(), f"999099{token}".encode(), hashlib.sha256).hexdigest(),
                max_age_seconds=0,
            )
            is True
        )

        with pytest.raises(ValueError, match="cannot be empty"):
            SecurityGuard.verify_webhook("   ", token, ts, expected_sig)
        for bad_ts in (True, "12.34", "123\u0661", ""):
            with pytest.raises(TypeError):
                SecurityGuard.verify_webhook(key, token, bad_ts, expected_sig)  # type: ignore[arg-type]

        assert SecurityGuard.normalize_domain(None) == ""
        assert SecurityGuard.normalize_domain("user@пример.рф") == "user@xn--e1afmkfd.xn--p1ai"
        with pytest.raises(ValueError, match="Invalid domain name encoding"):
            SecurityGuard.normalize_domain("user@")
        with pytest.raises(ValueError, match="illegal control characters"):
            SecurityGuard.normalize_domain("bad\x00.com")


class TestSpamAndIdempotencyMutations:
    def test_spam_guard_boundaries_and_scoring(self) -> None:
        assert SpamGuard.check_html(b"   \n\t ")["is_safe"] is False

        exact_100kb = "a" * (100 * 1024)
        assert SpamGuard.check_html(exact_100kb)["is_safe"] is True
        assert SpamGuard.check_html(exact_100kb + "a")["is_safe"] is False

        multibyte = "\u00e9" * (60 * 1024)
        assert SpamGuard.check_html(multibyte)["is_safe"] is False

        assert SpamGuard.check_html("a" * (5 * 1024 * 1024))["is_safe"] is False
        with pytest.raises(ValueError, match="absolute safety limits"):
            SpamGuard.check_html("a" * (5 * 1024 * 1024 + 1))

        missing_alt = SpamGuard.check_html('<img src="x.png">')
        assert missing_alt["score"] == 85.0
        assert missing_alt["is_safe"] is True

        with_alt_and_onload = SpamGuard.check_html(
            '<img src="x.png" alt="ok"><div onclick="x()"></div>',
        )
        assert with_alt_and_onload["score"] == 50.0
        assert with_alt_and_onload["is_safe"] is False

        script_tag = SpamGuard.check_html("<SCRIPT>alert(1)</SCRIPT>")
        assert any("<script> tags" in issue for issue in script_tag["issues"])

    def test_idempotency_guard_depth_streams_and_headers(self) -> None:
        cyclic: dict[str, object] = {}
        cyclic["self"] = cyclic
        assert IdempotencyGuard._deep_sanitize(cyclic) == {"self": "[Circular]"}

        deep: dict[str, object] = {}
        cur = deep
        for _ in range(52):
            nxt: dict[str, object] = {}
            cur["n"] = nxt
            cur = nxt
        node: object = IdempotencyGuard._deep_sanitize(deep)
        for _ in range(51):
            node = node["n"]  # type: ignore[index]
        assert node == "[MaxDepth]"

        payload_bytes = b"0123456789abcdef" * 5000  # 80,000 bytes (> 65536 chunk)
        stream = io.BytesIO(payload_bytes)
        stream.seek(42)
        expected_digest = hashlib.sha256(payload_bytes).hexdigest()
        fp = IdempotencyGuard._fingerprint_file_item(("attachment", ("report.bin", stream)))
        assert fp == f"attachment_{expected_digest}"
        assert stream.tell() == 42

        non_seekable = SimpleNamespace(read=lambda n=-1: b"", seekable=lambda: False)
        assert IdempotencyGuard._fingerprint_file_item(non_seekable).startswith("attachment_")

        base_payload: dict[str, object] = {
            "from": "a@example.com",
            "to": "b@example.com",
            "cc": "c@example.com",
            "bcc": "d@example.com",
            "subject": "Subj",
            "template": "welcome",
            "text": "plain",
            "html": "<p>hi</p>",
            "v:plan": "pro",
            "h:X-Custom": "1",
            "h:X-Idempotency-Key": "id-1",
        }
        base_key = IdempotencyGuard.generate_key(
            "example.com",
            base_payload,
            files=[("attachment", b"file-1")],
        )
        same_key = IdempotencyGuard.generate_key(
            "example.com",
            {**base_payload, "h:X-Idempotency-Key": "id-2"},
            files=[("attachment", b"file-1")],
        )
        assert base_key == same_key
        assert base_key != IdempotencyGuard.generate_key(
            "other.com",
            base_payload,
            files=[("attachment", b"file-1")],
        )
        assert base_key != IdempotencyGuard.generate_key(
            "example.com",
            base_payload,
            files=[("attachment", b"file-2")],
        )
        for field in (
            "from",
            "to",
            "cc",
            "bcc",
            "subject",
            "template",
            "text",
            "html",
            "v:plan",
            "h:X-Custom",
        ):
            mutated = {**base_payload, field: "changed-value"}
            assert (
                IdempotencyGuard.generate_key(
                    "example.com",
                    mutated,
                    files=[("attachment", b"file-1")],
                )
                != base_key
            )
