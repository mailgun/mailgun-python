"""Wave 1 regression tests for mailgun v1.11.0 core transport, routing, and exports."""

from __future__ import annotations

import warnings
from pathlib import Path
from types import MappingProxyType
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
import requests

import mailgun
import mailgun.client
import mailgun.endpoints
from mailgun._httpx_compat import HAS_HTTPX2
from mailgun.builders import MailgunMessageBuilder
from mailgun.config import Config
from mailgun.handlers import domains_handler, error_handler
from mailgun.handlers.ip_pools_handler import handle_ippools
from mailgun.handlers.ips_handler import handle_ips


class TestOptionalHttpx2:
    def test_httpx_compat_exposes_flag(self) -> None:
        assert isinstance(HAS_HTTPX2, bool)

    def test_sync_client_works_without_httpx2(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(mailgun.client, "httpx2", None)
        monkeypatch.setattr(mailgun.endpoints, "httpx2", None)
        with mailgun.client.Client(auth=("api", "key-test")) as client:
            ep = client.domains
            assert ep is not None

    def test_async_client_raises_clear_error_without_httpx2(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr(mailgun.client, "httpx2", None)
        with pytest.raises(ImportError, match=r"mailgun\[async\]"):
            mailgun.client.AsyncClient(auth=("api", "key-test"))

    def test_async_endpoint_raises_clear_error_without_httpx2(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr(mailgun.endpoints, "httpx2", None)
        with pytest.raises(ImportError, match=r"mailgun\[async\]"):
            mailgun.endpoints.AsyncEndpoint(
                url={"base": "https://api.mailgun.net/v3/", "keys": ["domains"]},
                headers={},
                auth=("api", "key-test"),
            )

    def test_handle_api_error_without_httpx2(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(mailgun.endpoints, "httpx2", None)
        with pytest.raises(error_handler.MailgunTimeoutError):
            mailgun.endpoints.BaseEndpoint._handle_api_error(
                requests.Timeout("timed out"),
                "GET",
                "https://api.mailgun.net/v3/domains",
            )


class TestExportsAndRouting:
    def test_deliverability_error_exported(self) -> None:
        assert mailgun.DeliverabilityError is error_handler.DeliverabilityError
        assert "DeliverabilityError" in mailgun.__all__
        assert "DeliverabilityError" in error_handler.__all__

    def test_lazy_submodules_ext_and_examples_resolve(self) -> None:
        for sub in ("ext", "examples"):
            mod = getattr(mailgun, sub)
            assert mod.__name__ == f"mailgun.{sub}"

    @pytest.mark.parametrize(
        ("key", "expected_base", "expected_keys"),
        [
            ("preview_v2_tests", "https://api.mailgun.net/v2/", ["preview", "tests"]),
            (
                "reputationanalytics_v2_ips",
                "https://api.mailgun.net/v2/",
                ["reputationanalytics", "ips"],
            ),
            ("ip_pools_ips", "https://api.mailgun.net/v3/", ["ip_pools", "ips"]),
            ("dynamic_pools_ips", "https://api.mailgun.net/v3/", ["dynamic_pools", "ips"]),
            ("ip_warmups_ips", "https://api.mailgun.net/v3/", ["ip_warmups", "ips"]),
            ("ip_whitelist_ips", "https://api.mailgun.net/v2/", ["ip_whitelist", "ips"]),
            (
                "maverick_score_summary",
                "https://api.mailgun.net/v1/",
                ["maverick-score", "summary"],
            ),
        ],
    )
    def test_multiword_prefix_routes_do_not_misroute(
        self,
        key: str,
        expected_base: str,
        expected_keys: list[str],
    ) -> None:
        config = Config()
        url, _ = config[key]
        assert url["base"] == expected_base
        assert url["keys"] == expected_keys

    def test_empty_double_underscore_domain_route_raises_keyerror(self) -> None:
        config = Config()
        with pytest.raises(KeyError, match="Invalid API endpoint requested"):
            _ = config["domains__tags"]

    def test_bounce_classification_exact_route_has_json_header(self) -> None:
        config = Config()
        _, headers = config["bounce_classification"]
        assert headers.get("Content-Type") == "application/json"

    @pytest.mark.parametrize(
        ("attr", "expected_url"),
        [
            ("address_bulk", "https://api.mailgun.net/v4/address/validate/bulk/my_list"),
            ("address_preview", "https://api.mailgun.net/v4/address/validate/preview/my_list"),
            ("addressvalidate", "https://api.mailgun.net/v4/address/validate/my_list"),
            ("address_validate_bulk", "https://api.mailgun.net/v4/address/validate/bulk/my_list"),
        ],
    )
    def test_address_routes_use_handle_address_validate(
        self,
        attr: str,
        expected_url: str,
    ) -> None:
        with mailgun.client.Client(auth=("api", "key-test")) as client:
            ep = getattr(client, attr)
            assert (
                mailgun.endpoints.BaseEndpoint.build_url(ep._url, list_name="my_list")
                == expected_url
            )

    @patch("requests.Session.request")
    def test_addressparse_emits_deprecation_warning(self, mock_request: MagicMock) -> None:
        mock_request.return_value = MagicMock(status_code=200)
        with (
            mailgun.client.Client(auth=("api", "key-test")) as client,
            warnings.catch_warnings(record=True) as w,
        ):
            warnings.simplefilter("always")
            client.addressparse.get()
        assert any(
            issubclass(item.category, DeprecationWarning)
            and "/v4/address/parse" in str(item.message)
            for item in w
        )

    def test_domains_x509_resolves_to_v2(self) -> None:
        res: dict[str, Any] = Config()._resolve_domains_route(["domains", "x509"])
        assert "v2/domains/" in res["base"]

    def test_handle_ippools_segment_order(self) -> None:
        url = {"base": "https://api.mailgun.net/v3/", "keys": ["ip_pools", "ips"]}
        assert (
            handle_ippools(url, None, None, pool_id="pool1")
            == "https://api.mailgun.net/v3/ip_pools/pool1/ips"
        )
        assert (
            handle_ippools(url, None, None, pool_id="pool1", ip="1.1.1.1")
            == "https://api.mailgun.net/v3/ip_pools/pool1/ips/1.1.1.1"
        )

    def test_handle_ips_segment_order(self) -> None:
        url = {"base": "https://api.mailgun.net/v3/", "keys": ["ips", "domains"]}
        assert (
            handle_ips(url, None, None, ip="1.2.3.4")
            == "https://api.mailgun.net/v3/ips/1.2.3.4/domains"
        )

    def test_sync_client_close_and_reenter_restores_auth_for_endpoint(self) -> None:
        client = mailgun.client.Client(auth=("api", "key-secret"))
        client.close()
        assert client.auth is None
        ep = client.domains
        assert ep._auth == ("api", "key-secret")
        client.close()

    @pytest.mark.asyncio
    async def test_async_client_aclose_and_reuse_restores_auth_for_endpoint(self) -> None:
        pytest.importorskip("httpx2")
        async_client = mailgun.client.AsyncClient(auth=("api", "key-secret"), dry_run=True)
        await async_client.aclose()
        assert async_client.auth is None
        ep = async_client.domains
        assert ep._auth == ("api", "key-secret")
        await async_client.aclose()

    def test_merge_headers_accepts_mapping_and_overrides_case_insensitively(self) -> None:
        ep = mailgun.endpoints.BaseEndpoint(
            url={"base": "https://api.mailgun.net/v3/", "keys": ["domains"]},
            headers={"Content-Type": "application/json", "User-Agent": "mailgun-python"},
            auth=("api", "key-secret"),
        )
        merged = ep._merge_headers({"headers": MappingProxyType({"content-type": "text/plain"})})
        assert merged == {"content-type": "text/plain", "User-Agent": "mailgun-python"}
        assert "Content-Type" not in merged

    def test_standalone_endpoint_enforces_trust_env_false(self) -> None:
        ep = mailgun.endpoints.Endpoint(
            url={"base": "https://api.mailgun.net/v3/", "keys": ["domains"]},
            headers={},
            auth=("api", "key-secret"),
        )
        try:
            assert ep._session.trust_env is False
        finally:
            ep._session.close()

    def test_chunked_streamer_retries_from_offset_zero_without_empty_body(
        self, tmp_path: Path
    ) -> None:
        from mailgun.builders import ChunkedStreamer
        from mailgun.config import RetryPolicy

        attach = tmp_path / "payload.txt"
        attach.write_bytes(b"hello-retry-world")
        streamer = ChunkedStreamer(attach, safe_base_dir=tmp_path, chunk_size=5)

        observed_bodies: list[bytes] = []

        class _FakeResp:
            def __init__(self, status_code: int) -> None:
                self.status_code = status_code
                self.headers: dict[str, str] = {}

            def close(self) -> None:
                pass

        def _fake_request(*_args: Any, **kwargs: Any) -> _FakeResp:
            files_arg = kwargs["files"]
            stream = files_arg[0][1][1]
            chunks = list(stream)
            observed_bodies.append(b"".join(chunks))
            return _FakeResp(503 if len(observed_bodies) == 1 else 200)

        ep = mailgun.endpoints.Endpoint(
            url={"base": "https://api.mailgun.net/v3/", "keys": ["messages"]},
            headers={},
            auth=("api", "key-secret"),
        )
        ep.retry_policy = RetryPolicy(max_retries=1, base_delay=0.0)
        try:
            with (
                patch.object(ep._session, "post", side_effect=_fake_request),
                patch("mailgun.endpoints.time.sleep"),
            ):
                resp = ep.create(
                    domain="example.com",
                    data={"to": "a@b.com"},
                    files=[("attachment", ("payload.txt", streamer))],
                )
            assert resp.status_code == 200
            assert observed_bodies == [b"hello-retry-world", b"hello-retry-world"]
        finally:
            streamer.close()
            ep._session.close()

    def test_v4_multi_event_webhook_upgrade_via_client_and_idempotency_lazy_seek(
        self, tmp_path: Any
    ) -> None:
        from mailgun.builders import ChunkedStreamer
        from mailgun.security import IdempotencyGuard

        client = mailgun.client.Client(auth=("api", "key-secret"))
        try:
            with patch.object(client._session, "post") as mock_post:
                mock_post.return_value = MagicMock(status_code=200)
                client.domains_webhooks.create(
                    domain="example.com",
                    data={"url": "https://example.com/hook", "event_types": ["delivered"]},
                )
                assert mock_post.call_args.args[0].endswith("/v4/domains/example.com/webhooks")

                client.domains_webhooks.create(
                    domain="example.com",
                    data={"id": "delivered", "url": ["https://example.com/hook"]},
                )
                assert mock_post.call_args.args[0].endswith("/v3/domains/example.com/webhooks")
        finally:
            client.close()

        attach = tmp_path / "idemp.bin"
        attach.write_bytes(b"idempotent-payload")
        streamer = ChunkedStreamer(attach, safe_base_dir=tmp_path, chunk_size=8)
        key = IdempotencyGuard.generate_key(
            "POST",
            {"base": "https://api.mailgun.net/v3/", "keys": ["example.com", "messages"]},
            files=[("attachment", ("idemp.bin", streamer))],
        )
        assert key
        assert streamer._file is None


class TestRound5CoreRegressions:
    def test_unknown_route_attribute_error_includes_close_match_hint(self) -> None:
        with (
            mailgun.client.Client(auth=("api", "key-test")) as client,
            pytest.raises(
                AttributeError,
                match=r"'Client' object has no attribute 'domainz'.*Did you mean:.*domains",
            ),
        ):
            _ = client.domainz

    def test_client_ping_accepts_optional_timeout(self) -> None:
        with mailgun.client.Client(auth=("api", "key-test")) as client:
            mock_resp = MagicMock(status_code=200)
            with patch.object(client._session, "get", return_value=mock_resp) as mock_get:
                assert client.ping(timeout=2.5) is True
                assert mock_get.call_args.kwargs["timeout"] == 2.5

    @pytest.mark.asyncio
    async def test_async_client_ping_accepts_optional_timeout(self) -> None:
        if not HAS_HTTPX2:
            pytest.skip("requires mailgun[async] (httpx2)")
        async with mailgun.client.AsyncClient(auth=("api", "key-test")) as client:
            recorded: dict[str, Any] = {}

            async def _fake_get(
                _self: Any,
                *,
                filters: Any = None,
                domain: Any = None,
                **kwargs: Any,
            ) -> MagicMock:
                recorded["filters"] = filters
                recorded["domain"] = domain
                recorded.update(kwargs)
                return MagicMock(status_code=200)

            with patch.object(mailgun.endpoints.AsyncEndpoint, "get", _fake_get):
                assert await client.ping(timeout=1.5) is True
                assert recorded["timeout"] == 1.5

    def test_domains_handler_v4_webhook_omits_webhook_name_suffix(self) -> None:
        url = {"base": "https://api.mailgun.net/v3/", "keys": ["domains", "webhooks"]}
        result = domains_handler.handle_domains(
            url,
            domain="example.com",
            _method="post",
            data={"event_types": ["clicked"], "url": "https://a.example/hook"},
            webhook_name="clicked",
        )
        assert result == "https://api.mailgun.net/v4/example.com/webhooks"

    def test_handle_webhooks_v10_proxy_does_not_false_match_v1(self) -> None:
        url = {"base": "https://proxy.example/v10", "keys": ["webhooks"]}
        result = domains_handler.handle_webhooks(
            url,
            domain="example.com",
            method="get",
            webhook_name="delivered",
        )
        assert result == "https://proxy.example/v10/example.com/webhooks/delivered"

    def test_handle_dkimkeys_uses_static_url(self) -> None:
        url = {"base": "https://api.mailgun.net/v1/", "keys": ["dkim", "keys"]}
        assert (
            domains_handler.handle_dkimkeys(url, None, None)
            == "https://api.mailgun.net/v1/dkim/keys"
        )

    def test_builder_add_recipient_rejects_control_characters(self) -> None:
        builder = MailgunMessageBuilder("sender@example.com")
        with pytest.raises(ValueError, match="Security Alert"):
            builder.add_recipient("victim@example.com\r\nBcc: evil@example.com")

    def test_endpoint_stream_formats_api_error_with_status_and_url(self) -> None:
        ep = mailgun.endpoints.Endpoint(
            url={"base": "https://api.mailgun.net/v3/", "keys": ["events"]},
            headers={},
            auth=("api", "key-test"),
        )
        resp = requests.Response()
        resp.status_code = 404
        resp.url = "https://api.mailgun.net/v3/example.com/events?api_key=secret"
        try:
            with (
                patch.object(mailgun.endpoints.Endpoint, "get", return_value=resp),
                pytest.raises(
                    error_handler.ApiError,
                    match=r"HTTP 404 on GET https://api\.mailgun\.net/v3/example\.com/events",
                ),
            ):
                list(ep.stream(domain="example.com"))
        finally:
            ep._session.close()

    @pytest.mark.asyncio
    async def test_async_endpoint_stream_handles_httpx2_none(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        if not HAS_HTTPX2:
            pytest.skip("requires mailgun[async] (httpx2)")
        ep = mailgun.endpoints.AsyncEndpoint(
            url={"base": "https://api.mailgun.net/v3/", "keys": ["events"]},
            headers={},
            auth=("api", "key-test"),
        )
        monkeypatch.setattr(mailgun.endpoints, "httpx2", None)
        resp = requests.Response()
        resp.status_code = 500
        resp.url = "https://api.mailgun.net/v3/example.com/events"

        async def _fake_get(*_args: Any, **_kwargs: Any) -> requests.Response:
            return resp

        with (
            patch.object(mailgun.endpoints.AsyncEndpoint, "get", side_effect=_fake_get),
            pytest.raises(
                error_handler.ApiError,
                match=r"HTTP 500 on GET https://api\.mailgun\.net/v3/example\.com/events",
            ),
        ):
            _ = [item async for item in ep.stream(domain="example.com")]
