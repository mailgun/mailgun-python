from __future__ import annotations

import ast
import io
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import httpx2
import pytest
import requests

from mailgun import Client, endpoints
from mailgun.config import Config, RetryPolicy
from mailgun.handlers import domains_handler
from mailgun.handlers.error_handler import ApiError
from mailgun.security import SecurityGuard


class _FailingRewindStream(io.BytesIO):
    def __init__(self, data: bytes) -> None:
        super().__init__(data)
        self._fail_next_seek = False

    def seek(self, pos: int, whence: int = 0) -> int:
        if self._fail_next_seek:
            raise OSError("disk seek failure")
        return super().seek(pos, whence)


class TestEndpointsConsolidationAndParity:
    def test_handler_specs_table_and_credentials_mapping(self) -> None:
        specs = endpoints._HANDLER_SPECS
        assert isinstance(specs, Mapping)
        assert "credentials" in specs
        endpoints._load_handler.cache_clear()
        handler = endpoints._load_handler("credentials")
        assert handler is domains_handler.handle_mailboxes_credentials

        client = Client(auth=("api", "key-123"))
        url = client.credentials.build_url(
            client.credentials._url,
            domain="example.com",
            method="get",
            login="alice",
        )
        assert url == "https://api.mailgun.net/v3/domains/example.com/credentials/alice"

    def test_asyncio_not_imported_at_module_top_level(self) -> None:
        src = Path(endpoints.__file__).read_text(encoding="utf-8")
        tree = ast.parse(src)
        top_level_imports = {
            alias.name
            for node in tree.body
            if isinstance(node, ast.Import)
            for alias in node.names
        }
        assert "asyncio" not in top_level_imports

    def test_base_endpoint_shared_helpers_and_retry_policy_kwarg(self) -> None:
        policy = RetryPolicy(max_retries=2, base_delay=0.0, max_delay=0.0)
        base = endpoints.BaseEndpoint(
            url={"base": "https://api.mailgun.net/v3/", "keys": ["domains"]},
            headers={"User-agent": "test"},
            auth=("api", "key"),
            retry_policy=policy,
        )
        assert base.retry_policy is policy
        assert frozenset({429, 500, 502, 503, 504}) == base._TRANSIENT_STATUS_CODES

        kw: dict[str, Any] = {"timeout": 5}
        merged = base._prepare_verb_headers(kw, headers={"X-Custom": "1"})
        assert merged["X-Custom"] == "1"
        assert "headers" not in kw

        req_exc = requests.HTTPError("boom")
        req_exc.response = MagicMock(status_code=502, url="https://api.mailgun.net/v3/events")
        with pytest.raises(ApiError, match="HTTP 502 on GET"):
            base._raise_stream_http_error(req_exc)

    def test_mimemessage_missing_domain_fails_fast(self) -> None:
        client = Client(auth=("api", "key-123"))
        with pytest.raises(ApiError, match="Domain is required"):
            client.mimemessage.create(data={"to": "a@b.com"})

    def test_sync_retry_fails_fast_when_stream_rewind_raises(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr("mailgun.endpoints.time.sleep", lambda _: None)
        stream = _FailingRewindStream(b"hello")
        session = MagicMock(spec=requests.Session)

        def fake_post(*_args: Any, **_kwargs: Any) -> MagicMock:
            stream._fail_next_seek = True
            return MagicMock(status_code=503, headers={})

        session.post.side_effect = fake_post
        ep = endpoints.Endpoint(
            url={"base": "https://api.mailgun.net/v3/", "keys": ["messages"]},
            headers={"User-agent": "test"},
            auth=("api", "key"),
            session=session,
            retry_policy=RetryPolicy(max_retries=2, base_delay=0.0, max_delay=0.0),
        )
        with pytest.raises(ApiError, match="Failed to rewind"):
            ep.create(domain="example.com", files={"attachment": ("a.txt", stream)})
        assert session.post.call_count == 1

    @pytest.mark.asyncio
    async def test_async_retry_fails_fast_when_stream_rewind_raises(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        async def _noop_sleep(_delay: float) -> None:
            return None

        monkeypatch.setattr("asyncio.sleep", _noop_sleep)
        stream = _FailingRewindStream(b"hello")
        mock_client = MagicMock()

        async def fake_request(**_kwargs: Any) -> MagicMock:
            stream._fail_next_seek = True
            return MagicMock(status_code=503, headers={}, aclose=AsyncMock())

        mock_client.request = AsyncMock(side_effect=fake_request)
        ep = endpoints.AsyncEndpoint(
            url={"base": "https://api.mailgun.net/v3/", "keys": ["messages"]},
            headers={"User-agent": "test"},
            auth=("api", "key"),
            client=mock_client,
            retry_policy=RetryPolicy(max_retries=2, base_delay=0.0, max_delay=0.0),
        )
        with pytest.raises(ApiError, match="Failed to rewind"):
            await ep.create(domain="example.com", files={"attachment": ("a.txt", stream)})
        assert mock_client.request.call_count == 1

    @pytest.mark.asyncio
    async def test_async_per_call_cert_and_proxies_use_ephemeral_client_and_close(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        shared_client = MagicMock()
        shared_client.request = AsyncMock()
        created_clients: list[dict[str, Any]] = []

        class _FakeEphemeralClient:
            def __init__(self, **kwargs: Any) -> None:
                self.kwargs = kwargs
                self.closed = False
                created_clients.append({"instance": self, "kwargs": kwargs})

            async def request(self, **_kwargs: Any) -> httpx2.Response:
                raise httpx2.ConnectError("boom")

            async def aclose(self) -> None:
                self.closed = True

        monkeypatch.setattr(endpoints.httpx2, "AsyncClient", _FakeEphemeralClient)
        ep = endpoints.AsyncEndpoint(
            url={"base": "https://api.mailgun.net/v3/", "keys": ["domains"]},
            headers={"User-agent": "test"},
            auth=("api", "key"),
            client=shared_client,
            retry_policy=RetryPolicy(max_retries=0, base_delay=0.0, max_delay=0.0),
        )
        with pytest.raises(ApiError, match="Network routing failed"):
            await ep.get(cert=("cert.pem", "key.pem"), proxies="http://127.0.0.1:8888")

        assert shared_client.request.call_count == 0
        assert len(created_clients) == 1
        assert created_clients[0]["kwargs"]["cert"] == ("cert.pem", "key.pem")
        assert created_clients[0]["kwargs"]["proxy"] == "http://127.0.0.1:8888"
        assert created_clients[0]["instance"].closed is True


class TestDomainsHandlerAndConfigConsolidation:
    def test_domains_webhooks_requires_domain_while_account_webhooks_preserved(self) -> None:
        assert hasattr(domains_handler, "_build_domain_webhook_url")
        client = Client(auth=("api", "key-123"))

        with pytest.raises(ApiError, match="Domain is missing!"):
            client.domains_webhooks.build_url(
                client.domains_webhooks._url,
                domain=None,
                method="get",
            )

        acct_url = client.account_webhooks.build_url(
            client.account_webhooks._url,
            domain=None,
            method="get",
        )
        assert acct_url == "https://api.mailgun.net/v1/webhooks"

    def test_handle_domains_does_not_double_sanitize_target_domain(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        calls: list[Any] = []
        orig = SecurityGuard.sanitize_path_segment

        def spy(value: Any) -> str:
            calls.append(value)
            return orig(value)

        monkeypatch.setattr(SecurityGuard, "sanitize_path_segment", staticmethod(spy))
        url = {"base": "https://api.mailgun.net/v3/domains", "keys": ["domains", "tracking"]}
        result = domains_handler.handle_domains(url, domain="example.com", _method="GET")
        assert result == "https://api.mailgun.net/v3/domains/example.com/tracking"
        assert calls.count("example.com") == 1

    def test_handle_sending_queues_missing_domain_raises(self) -> None:
        url = {"base": "https://api.mailgun.net/v3/domains", "keys": ["sending_queues"]}
        with pytest.raises(ApiError, match="Domain is missing!"):
            domains_handler.handle_sending_queues(url, None, "GET")

    def test_config_available_endpoints_includes_route_aliases(self) -> None:
        cfg = Config()
        assert "domains_webhooks" in cfg.available_endpoints
        with pytest.raises(KeyError, match="domains_webhooks"):
            _ = cfg["nonexistent_route_xyz"]
        with pytest.raises(KeyError, match="domains_webhooks"):
            _ = cfg["domains__webhooks"]
