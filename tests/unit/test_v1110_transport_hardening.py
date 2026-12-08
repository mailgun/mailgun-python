"""Unit tests for v1.11.0 transport, retry, and security hardening."""

from __future__ import annotations

import errno
import gc
import io
import socket
import ssl
import warnings
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import requests

import mailgun._json as mg_json
from mailgun.builders import ChunkedStreamer
from mailgun.client import AsyncClient, Client, _coerce_timeout
from mailgun.config import Config, RetryPolicy
from mailgun.endpoints import AsyncEndpoint, BaseEndpoint, Endpoint
from mailgun.security import (
    IdempotencyGuard,
    SecureHTTPAdapter,
    SecurityGuard,
    _create_tls_context,
)
from tests.conftest import requires_httpx2


if TYPE_CHECKING:
    import httpx2
else:
    from mailgun._httpx_compat import httpx as httpx2


class _UnseekableStream:
    """Minimal unseekable readable stream for retry-safety tests."""

    def __init__(self, payload: bytes) -> None:
        self._buf = payload
        self._pos = 0

    def read(self, size: int = -1) -> bytes:
        if self._pos >= len(self._buf):
            return b""
        if size < 0:
            chunk = self._buf[self._pos :]
            self._pos = len(self._buf)
            return chunk
        chunk = self._buf[self._pos : self._pos + size]
        self._pos += len(chunk)
        return chunk

    def seekable(self) -> bool:
        return False


class TestJsonHelper:
    """Tests for mailgun._json fast-path and stdlib fallback."""

    def test_dumps_loads_roundtrip(self) -> None:
        payload = {"b": 1, "a": [2, 3]}
        dumped = mg_json.dumps(payload, sort_keys=True)
        assert " " not in dumped
        loaded = mg_json.loads(dumped)
        assert loaded == {"a": [2, 3], "b": 1}

        non_str = mg_json.dumps({"a": 1, 42: "non-str-key"})
        assert mg_json.loads(non_str)["42"] == "non-str-key"

    def test_stdlib_fallback_when_orjson_absent(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(mg_json, "_orjson", None)
        dumped = mg_json.dumps({"z": 1, "a": 2}, sort_keys=True)
        assert dumped == '{"a":2,"z":1}'
        assert mg_json.loads(bytearray(b'{"ok":true}')) == {"ok": True}


class TestSecurityHardening:
    """Tests for TLS caching, TCPKeepAlive, cycle detection, and CWE-59 safe file open."""

    def test_tls_context_cached_and_tls12_minimum(self) -> None:
        cache_clear = getattr(_create_tls_context, "cache_clear", None)
        if callable(cache_clear):
            cache_clear()
        try:
            ctx1 = _create_tls_context()
            ctx2 = _create_tls_context()
            assert isinstance(ctx1, ssl.SSLContext)
            assert ctx1 is ctx2
            assert ctx1.minimum_version == ssl.TLSVersion.TLSv1_2
        finally:
            if callable(cache_clear):
                cache_clear()

    def test_secure_http_adapter_sets_keepalive_socket_options(self) -> None:
        adapter = SecureHTTPAdapter()
        with patch("requests.adapters.HTTPAdapter.init_poolmanager") as mock_init:
            adapter.init_poolmanager(10, 10)
            kwargs = mock_init.call_args.kwargs
            assert isinstance(kwargs["ssl_context"], ssl.SSLContext)
            if hasattr(socket, "SO_KEEPALIVE"):
                assert (socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1) in kwargs["socket_options"]

        with patch(
            "requests.adapters.HTTPAdapter.proxy_manager_for", return_value="proxy"
        ) as mock_pm:
            res = adapter.proxy_manager_for("https://proxy.local:8443")
            assert res == "proxy"
            kwargs = mock_pm.call_args.kwargs
            assert isinstance(kwargs["ssl_context"], ssl.SSLContext)
            if hasattr(socket, "SO_KEEPALIVE"):
                assert (socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1) in kwargs["socket_options"]

    def test_deep_sanitize_allows_shared_non_cyclic_refs_and_catches_cycles(self) -> None:
        shared = {"k": "v"}
        dag = {"first": shared, "second": shared, "list": [shared, shared]}
        sanitized_dag = IdempotencyGuard._deep_sanitize(dag)
        assert sanitized_dag == {
            "first": {"k": "v"},
            "second": {"k": "v"},
            "list": [{"k": "v"}, {"k": "v"}],
        }

        cyclic: dict[str, Any] = {}
        cyclic["self"] = cyclic
        sanitized_cycle = IdempotencyGuard._deep_sanitize(cyclic)
        assert sanitized_cycle == {"self": "[Circular]"}

    def test_open_safe_file_reads_regular_file_and_rejects_symlink(self, tmp_path: Path) -> None:
        real_file = tmp_path / "attach.txt"
        real_file.write_bytes(b"hello-mailgun")
        with SecurityGuard.open_safe_file(real_file) as handle:
            assert handle.read() == b"hello-mailgun"

        link_file = tmp_path / "link.txt"
        try:
            link_file.symlink_to(real_file)
        except OSError as exc:
            pytest.skip(f"Symlinks unavailable: {exc}")
        with pytest.raises(ValueError, match="CWE-59"):
            SecurityGuard.open_safe_file(link_file)

    def test_open_safe_file_eloop_and_enosys_fallbacks(self, tmp_path: Path) -> None:
        real_file = tmp_path / "attach.txt"
        real_file.write_bytes(b"fallback-ok")

        with (
            patch("mailgun.security.os.open", side_effect=OSError(errno.ELOOP, "Too many levels")),
            pytest.raises(ValueError, match="CWE-59"),
        ):
            SecurityGuard.open_safe_file(real_file)

        with (
            patch("mailgun.security.os.open", side_effect=NotImplementedError),
            SecurityGuard.open_safe_file(real_file) as handle,
        ):
            assert handle.read() == b"fallback-ok"

        real_os_open = __import__("os").open
        calls = {"n": 0}

        def _enosys_then_open(path: Any, flags: int) -> int:
            calls["n"] += 1
            if calls["n"] == 1:
                raise OSError(errno.ENOSYS, "not supported")
            return real_os_open(path, flags)

        with (
            patch("mailgun.security.os.O_NOFOLLOW", 0x20000, create=True),
            patch("mailgun.security.os.open", side_effect=_enosys_then_open),
            SecurityGuard.open_safe_file(real_file) as handle,
        ):
            assert handle.read() == b"fallback-ok"
            assert calls["n"] == 2

    def test_chunked_streamer_uses_open_safe_file(self, tmp_path: Path) -> None:
        target = tmp_path / "doc.bin"
        target.write_bytes(b"abcdef")
        streamer = ChunkedStreamer(target, safe_base_dir=tmp_path, chunk_size=3)
        assert streamer.read(3) == b"abc"
        assert streamer.read(3) == b"def"
        streamer.close()


class TestRetryPolicyAndConfig:
    """Tests for RetryPolicy validation/parsing and Config user_agent."""

    def test_retry_policy_validation_and_clamping(self) -> None:
        with pytest.raises(ValueError, match="non-negative"):
            RetryPolicy(max_retries=-1)
        with pytest.raises(ValueError, match="non-negative"):
            RetryPolicy(max_retry_after=-0.5)
        capped = RetryPolicy(max_retries=99, max_retry_after=30.0)
        assert capped.max_retries == 20
        assert capped.max_retry_after == 30.0

    def test_parse_retry_after_numeric_and_http_date(self) -> None:
        policy = RetryPolicy(max_retry_after=15.0)
        assert policy.parse_retry_after(None) is None
        assert policy.parse_retry_after("   ") is None
        assert policy.parse_retry_after("not-a-date") is None
        assert policy.parse_retry_after("nan") is None
        assert policy.parse_retry_after("inf") is None
        assert policy.parse_retry_after("-5") == 0.0
        assert policy.parse_retry_after("4.5") == 4.5
        assert policy.parse_retry_after("120") == 15.0

        future_dt = datetime.now(UTC) + timedelta(seconds=10)
        parsed_future = policy.parse_retry_after(format_datetime(future_dt, usegmt=True))
        assert parsed_future is not None
        assert 5.0 <= parsed_future <= 15.0

        past_dt = datetime.now(UTC) - timedelta(seconds=30)
        assert policy.parse_retry_after(format_datetime(past_dt, usegmt=True)) == 0.0

    def test_config_user_agent_validation_and_non_mutation(self) -> None:
        with pytest.raises(ValueError, match="CRLF"):
            Config(user_agent="my-app/1.0\r\nX-Evil: 1")

        base_before = dict(Config._HEADERS_BASE)
        json_before = dict(Config._HEADERS_JSON)

        cfg = Config(user_agent="my-app/2.0")
        _, msg_headers = cfg["messages"]
        _, analytics_headers = cfg["analytics"]
        assert msg_headers["User-agent"] == f"my-app/2.0 {Config.USER_AGENT}"
        assert analytics_headers["User-agent"] == f"my-app/2.0 {Config.USER_AGENT}"
        assert dict(Config._HEADERS_BASE) == base_before
        assert dict(Config._HEADERS_JSON) == json_before


class TestClientHardening:
    """Tests for trust_env, user_agent, warn_unclosed, _coerce_timeout, self-heal, AsyncClient retries."""

    def test_coerce_timeout(self) -> None:
        assert _coerce_timeout(10) == 10.0
        assert _coerce_timeout(12.5) == 12.5
        assert _coerce_timeout((5, 30.5)) == (5.0, 30.5)
        with pytest.raises(ValueError):
            _coerce_timeout(0)
        with pytest.raises(ValueError):
            _coerce_timeout(301)

    def test_client_trust_env_user_agent_and_no_del(self) -> None:
        assert "__del__" not in Client.__dict__
        assert "__del__" not in AsyncClient.__dict__

        client = Client(auth=("api", "key"), user_agent="app/1.0", warn_unclosed=False)
        assert client._session is not None
        assert client._session.trust_env is False
        assert client.domains.headers["User-agent"] == f"app/1.0 {Config.USER_AGENT}"
        client.close()

        client_env = Client(auth=("api", "key"), trust_env=True, warn_unclosed=False)
        assert client_env._session is not None
        assert client_env._session.trust_env is True
        client_env.close()

    def test_client_warn_unclosed_false_suppresses_warning(self) -> None:
        gc.collect()
        with warnings.catch_warnings(record=True) as recorded:
            warnings.simplefilter("always")
            client = Client(auth=("api", "key"), warn_unclosed=False)
            del client
            gc.collect()
        resource_warnings = [w for w in recorded if issubclass(w.category, ResourceWarning)]
        assert resource_warnings == []

    def test_client_session_self_heal_after_close(self) -> None:
        client = Client(auth=("api", "key"), trust_env=False, warn_unclosed=False)
        first_session = client._session
        client.close()
        assert client._closed is True
        assert client._session is None

        ep: Any = client.domains
        assert bool(client._closed) is False
        rehealed_session: Any = client._session
        assert rehealed_session is not None
        assert rehealed_session is not first_session
        assert rehealed_session.trust_env is False
        assert isinstance(
            rehealed_session.get_adapter("https://api.mailgun.net"), SecureHTTPAdapter
        )
        assert ep._session is rehealed_session
        client.close()

        with client as healed:
            assert healed._closed is False
            assert healed._session is not None

    @requires_httpx2
    def test_async_client_disables_transport_retries_when_policy_retries_active(self) -> None:
        with (
            patch("mailgun.client.httpx2.AsyncHTTPTransport") as mock_transport,
            patch("mailgun.client.httpx2.AsyncClient") as mock_httpx,
        ):
            ac = AsyncClient(auth=("api", "key"), warn_unclosed=False)
            _ = ac._client
            assert mock_transport.call_args.kwargs["retries"] == 0
            assert mock_httpx.call_args.kwargs["trust_env"] is False

        with (
            patch("mailgun.client.httpx2.AsyncHTTPTransport") as mock_transport,
            patch("mailgun.client.httpx2.AsyncClient"),
        ):
            ac_no_retry = AsyncClient(
                auth=("api", "key"),
                retry_policy=RetryPolicy(max_retries=0),
                warn_unclosed=False,
            )
            _ = ac_no_retry._client
            assert mock_transport.call_args.kwargs["retries"] == 0


class TestEndpointRetryAndStreamRewind:
    """Tests for 429/503 Retry-After, stream offset snapshot/rewind, and unseekable guard."""

    def test_compute_retry_delay_429_and_503(self) -> None:
        policy = RetryPolicy(max_retries=2, max_retry_after=20.0)
        resp_429 = MagicMock(headers={"Retry-After": "7"})
        resp_503 = MagicMock(headers={"Retry-After": "12"})
        assert BaseEndpoint._compute_retry_delay(policy, 429, resp_429, 0) == 7.0
        assert BaseEndpoint._compute_retry_delay(policy, 503, resp_503, 0) == 12.0

    def test_snapshot_and_rewind_streams_preserves_initial_offset(self) -> None:
        bio = io.BytesIO(b"0123456789")
        bio.seek(4)
        files = [("attachment", ("data.bin", bio))]
        snapshots = BaseEndpoint._snapshot_stream_offsets(files)
        assert snapshots == [(bio, 4)]
        bio.read()
        assert bio.tell() == 10
        BaseEndpoint._rewind_streams(snapshots)
        assert bio.tell() == 4

    def test_sync_endpoint_does_not_retry_unseekable_stream(self) -> None:
        mock_session = MagicMock(spec=requests.Session)
        resp_503 = MagicMock(status_code=503, headers={"Retry-After": "0"})
        mock_session.post.return_value = resp_503

        ep = Endpoint(
            url={"base": "https://api.mailgun.net/v3/", "keys": ["messages"]},
            headers={"User-agent": "test"},
            auth=("api", "key"),
            session=mock_session,
        )
        ep.retry_policy = RetryPolicy(max_retries=3, base_delay=0.0, max_delay=0.0)

        unseekable = _UnseekableStream(b"payload")
        result = ep.create(
            data={"from": "a@b.com"},
            files=[("attachment", ("a.txt", unseekable))],
            domain="example.com",
        )
        assert result is resp_503
        assert mock_session.post.call_count == 1

    @requires_httpx2
    @pytest.mark.asyncio
    async def test_async_endpoint_rewinds_seekable_and_skips_unseekable_retry(self) -> None:
        mock_client = MagicMock(spec=httpx2.AsyncClient)
        resp_503 = httpx2.Response(
            503,
            headers={"Retry-After": "0"},
            request=httpx2.Request("POST", "https://api.mailgun.net/v3/example.com/messages"),
        )
        resp_200 = httpx2.Response(
            200, request=httpx2.Request("POST", "https://api.mailgun.net/v3/example.com/messages")
        )

        observed_reads: list[bytes] = []

        async def _fake_request(**kwargs: Any) -> httpx2.Response:
            files = kwargs["files"]
            observed_reads.append(files[0][1][1].read())
            return resp_503 if len(observed_reads) == 1 else resp_200

        mock_client.request = _fake_request
        ep = AsyncEndpoint(
            url={"base": "https://api.mailgun.net/v3/", "keys": ["messages"]},
            headers={"User-agent": "test"},
            auth=("api", "key"),
            client=mock_client,
        )
        ep.retry_policy = RetryPolicy(max_retries=2, base_delay=0.0, max_delay=0.0)

        bio = io.BytesIO(b"hello-world")
        bio.seek(6)
        res = await ep.create(
            data={"from": "a@b.com"}, files=[("attachment", ("a.txt", bio))], domain="example.com"
        )
        assert res.status_code == 200
        assert observed_reads == [b"world", b"world"]

        # Unseekable should not retry
        mock_client.request = AsyncMock(return_value=resp_503)
        unseekable = _UnseekableStream(b"once")
        res_unseekable = await ep.create(
            data={"from": "a@b.com"},
            files=[("attachment", ("a.txt", unseekable))],
            domain="example.com",
        )
        assert res_unseekable.status_code == 503
        assert mock_client.request.call_count == 1

    @requires_httpx2
    @pytest.mark.asyncio
    async def test_endpoint_and_async_endpoint_patch(self) -> None:
        sync_ep = Endpoint(
            url={"base": "https://api.mailgun.net/v3/", "keys": ["domains"]},
            headers={"User-agent": "test"},
            dry_run=True,
        )
        sync_res = sync_ep.patch(data={"spam_action": "tag"}, domain="example.com")
        assert sync_res.status_code == 200

        async_ep = AsyncEndpoint(
            url={"base": "https://api.mailgun.net/v3/", "keys": ["domains"]},
            headers={"User-agent": "test"},
            auth=None,
            client=MagicMock(spec=httpx2.AsyncClient),
            dry_run=True,
        )
        async_res = await async_ep.patch(data={"spam_action": "tag"}, domain="example.com")
        assert async_res.status_code == 200
