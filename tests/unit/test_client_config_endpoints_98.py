"""Comprehensive unit tests driving client, config, endpoints, builders, testing, webhooks, and models >=98.5%."""

from __future__ import annotations

import io
import sys
import time
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import requests

from mailgun.builders import ChunkedStreamer, MailgunMessageBuilder
from mailgun.client import AsyncClient, Client
from mailgun.config import Config, RetryPolicy
from mailgun.endpoints import AsyncEndpoint, BaseEndpoint, Endpoint
from mailgun.handlers.error_handler import ApiError
from mailgun.testing import MockEndpoint, MockMailgunClient, MockResponse, _MockPingResult
from mailgun.webhooks import WebhookVerificationError, parse_webhook_event
from tests.conftest import requires_httpx2


if TYPE_CHECKING:
    import httpx2
else:
    from mailgun._httpx_compat import httpx as httpx2


pytest.importorskip("pydantic")

from mailgun.ext.pydantic.models import SendMessageSchema


class _NoTellSeekStream:
    def read(self, size: int = -1) -> bytes:
        return b""


class _NoSeekableStream:
    def __init__(self, pos: int | None = 0, *, raise_on_tell: bool = False) -> None:
        self._pos = pos
        self._raise_on_tell = raise_on_tell

    def tell(self) -> Any:
        if self._raise_on_tell:
            raise OSError("tell failed")
        return self._pos

    def seek(self, offset: int, whence: int = 0) -> int:
        self._pos = offset
        return offset


class _ResponseNoClose:
    status_code: ClassVar[int] = 503
    headers: ClassVar[dict[str, str]] = {"Retry-After": "0"}


class TestClientAndConfig98:
    """Tests covering remaining branches in client.py and config.py."""

    def test_emit_unclosed_warning_inactive_noop(self) -> None:
        emit_unclosed_warning = sys.modules["mailgun.client"].__dict__["_emit_unclosed_warning"]
        emit_unclosed_warning([False], "should not warn")

    def test_client_self_heal_restores_auth_and_rearms_finalizer(self) -> None:
        client = Client(auth=("api", "key"), warn_unclosed=True)
        client.close()
        client.auth = None
        setattr(client, "_finalizer", None)
        session = client._ensure_session()
        assert session is not None
        assert client.auth == ("api", "key")
        finalizer: Any = getattr(client, "_finalizer", None)
        assert finalizer is not None
        assert finalizer.alive
        client.close()

    def test_client_unknown_attr_raises_attribute_error(self) -> None:
        client = Client(auth=("api", "key"), warn_unclosed=False)
        with pytest.raises(AttributeError, match="no attribute"):
            _ = client.nonexistent_route_xyz
        client.close()

    @requires_httpx2
    def test_async_client_verify_ca_bundle_and_true_and_missing_httpx2(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import certifi

        ca_file = certifi.where()

        ac_ca = AsyncClient(
            auth=("api", "key"),
            warn_unclosed=False,
            client_kwargs={"verify": ca_file},
        )
        with (
            patch("mailgun.client.httpx2.AsyncHTTPTransport") as mock_tr,
            patch("mailgun.client.httpx2.AsyncClient"),
        ):
            _ = ac_ca._client
            assert mock_tr.call_args.kwargs["verify"] is not None

        ac_true = AsyncClient(
            auth=("api", "key"),
            warn_unclosed=False,
            client_kwargs={"verify": True},
        )
        with (
            patch("mailgun.client.httpx2.AsyncHTTPTransport"),
            patch("mailgun.client.httpx2.AsyncClient"),
        ):
            _ = ac_true._client

        ac_no_httpx = AsyncClient(auth=("api", "key"), warn_unclosed=False)
        monkeypatch.setattr("mailgun.client.httpx2", None)
        with pytest.raises(ImportError, match="requires the 'async' extra"):
            _ = ac_no_httpx._client

    def test_retry_policy_validation_and_naive_http_date(self) -> None:
        with pytest.raises(ValueError, match="base_delay"):
            RetryPolicy(base_delay=-1.0)
        with pytest.raises(ValueError, match="max_delay"):
            RetryPolicy(max_delay=float("inf"))

        policy = RetryPolicy(max_retry_after=60.0)
        future_naive = format_datetime(datetime.now(UTC) + timedelta(seconds=10), usegmt=False)
        # Strip timezone offset to exercise naive parsedate_to_datetime branch
        naive_str = future_naive.rsplit(" ", 1)[0]
        with patch(
            "mailgun.config.parsedate_to_datetime",
            return_value=datetime(2099, 1, 1),  # ruff: ignore[call-datetime-without-tzinfo]
        ):
            assert policy.parse_retry_after(naive_str) == 60.0
        with patch("mailgun.config.parsedate_to_datetime", return_value=None):
            assert policy.parse_retry_after("invalid-date") is None

    def test_config_user_agent_blank_query_fragment_and_domains_prefix(self) -> None:
        cfg_blank_ua = Config(user_agent="   ")
        assert cfg_blank_ua.user_agent is None

        with pytest.raises(ValueError, match="Query strings"):
            Config(api_url="https://api.mailgun.net?foo=bar")
        with pytest.raises(ValueError, match="URL fragments"):
            Config(api_url="https://api.mailgun.net#frag")

        # Embedded version in middle of custom path raises ValueError
        with pytest.raises(ValueError, match="Ambiguous API URL"):
            Config(api_url="https://api.mailgun.net/v3/custom")

        cfg = Config()
        # Route parts not starting with 'domains' -> inserts 'domains'
        res_no_prefix = cfg._resolve_domains_route(["ips"])
        assert res_no_prefix["keys"][0] == "domains"
        # V1 security endpoint (e.g. dkim_management / security)
        res_v1 = cfg._resolve_domains_route(["domains", "dkim_management"])
        assert "/v1/" in res_v1["base"]

        # enable_security_audit idempotent second call
        Config._audit_hook_enabled = False
        with patch("sys.addaudithook") as mock_add:
            Config.enable_security_audit()
            Config.enable_security_audit()
            assert mock_add.call_count == 1
        Config._audit_hook_enabled = False


class TestBuildersEndpointsWebhooksTestingModels98:
    """Tests covering remaining branches in builders, endpoints, webhooks, testing, models."""

    @pytest.mark.asyncio
    async def test_chunked_streamer_seek_and_builder_options(self, tmp_path: Path) -> None:
        sample = tmp_path / "payload.bin"
        sample.write_bytes(b"abcdefghij")

        streamer = ChunkedStreamer(sample, safe_base_dir=tmp_path, chunk_size=4)
        # Seek to 0 is lazy and leaves _file closed; seeking >0 opens _file
        assert streamer.seek(2) == 2
        assert getattr(streamer, "_file", None) is not None
        assert streamer.seek(0) == 0
        assert getattr(streamer, "_file", None) is None
        # Iterating when _file starts closed
        assert b"".join(list(streamer)) == b"abcdefghij"

        # Async iteration when _file is already open
        assert streamer.seek(2) == 2
        assert getattr(streamer, "_file", None) is not None
        async_chunks = [c async for c in streamer]
        assert b"".join(async_chunks) == b"cdefghij"

        # MailgunMessageBuilder add_option with bool and string, attach_file/attach_stream
        mb = (
            MailgunMessageBuilder("a@example.com")
            .add_recipient("b@example.com")
            .set_subject("hi")
            .set_text("hello")
            .add_option("tracking", value=True)
            .add_option("tag", value="newsletter")
            .attach_file(sample, safe_base_dir=tmp_path)
            .attach_stream(sample, safe_base_dir=tmp_path, chunk_size=4)
        )
        data, files = mb.build()
        assert data["o:tracking"] == "yes"
        assert data["o:tag"] == "newsletter"
        assert files is not None
        assert len(files) == 2
        # Close ChunkedStreamer created by attach_stream
        stream_obj = files[1][1][1]
        assert isinstance(stream_obj, ChunkedStreamer)
        stream_obj.close()

    def test_base_endpoint_stream_helpers_and_cast(self, tmp_path: Path) -> None:
        sample = tmp_path / "chunk.bin"
        sample.write_bytes(b"123456")
        cs = ChunkedStreamer(sample, safe_base_dir=tmp_path, chunk_size=2)
        cs.seek(2)

        files = [
            ("a", ("f1", cs)),
            ("b", ("f2", _NoSeekableStream(pos=None))),
            ("c", ("f3", _NoSeekableStream(raise_on_tell=True))),
            ("d", ("f4", _NoTellSeekStream())),
            ("e", ("f5", b"bytes")),
            ("f", None),
        ]
        snaps = BaseEndpoint._snapshot_stream_offsets(files)
        assert (cs, 2) in snaps
        BaseEndpoint._rewind_streams(snaps)
        assert cs.tell() == 2
        cs.close()

        assert BaseEndpoint._has_unseekable_stream([("a", ("f1", cs))]) is False
        assert BaseEndpoint._has_unseekable_stream([("d", ("f4", _NoTellSeekStream()))]) is True

        # _snapshot_stream_offsets and _rewind_streams with non-list, non-tuple entries, and seekable BytesIO
        assert BaseEndpoint._snapshot_stream_offsets("not-a-list") == []
        bio = io.BytesIO(b"abc")
        bio.seek(2)
        snaps_bio = BaseEndpoint._snapshot_stream_offsets(
            [("k", "not-a-tuple"), ("k2", ("f", bio))]
        )
        assert snaps_bio == [(bio, 2)]
        bio.read()
        BaseEndpoint._rewind_streams(snaps_bio)
        assert bio.tell() == 2

        # _handle_api_error re-raises ApiError directly
        err = ApiError("already wrapped")
        with pytest.raises(ApiError, match="already wrapped"):
            BaseEndpoint._handle_api_error(err, "GET", "https://api.mailgun.net/v3/test")

        # _cast_query_param set branch & _advance_pagination_filters empty value branch
        assert BaseEndpoint._cast_query_param({"a"}, ["x", "y"]) == {"x", "y"}
        cur: dict[str, Any] = {}
        BaseEndpoint._advance_pagination_filters(
            "https://api.mailgun.net/v3/events?empty=&page=next", {}, cur
        )
        assert cur == {"page": "next"}

    def test_sync_endpoint_lazy_handlers_and_pagination_errors(self) -> None:
        endpoints_mod = sys.modules["mailgun.endpoints"]
        for attr_name in (
            "_lazy_sending_queues",
            "_lazy_mailboxes_credentials",
            "_lazy_whitelists",
            "_lazy_complaints",
            "_lazy_resend_message",
        ):
            lazy_loader = getattr(endpoints_mod, attr_name)
            assert callable(lazy_loader())

        # Transient error where response has no .close()
        mock_session = MagicMock(spec=requests.Session)
        mock_session.get.side_effect = [_ResponseNoClose(), MagicMock(status_code=200)]
        ep = Endpoint(
            url={"base": "https://api.mailgun.net/v3/", "keys": ["domains"]},
            headers={"User-agent": "test"},
            auth=("api", "key"),
            session=mock_session,
        )
        ep.retry_policy = RetryPolicy(max_retries=1, base_delay=0.0, max_delay=0.0)
        res = ep.get()
        assert res.status_code == 200

        # InvalidURL raises ApiError without retrying
        mock_session.get.side_effect = requests.exceptions.InvalidURL("bad url")
        with pytest.raises(ApiError):
            ep.get()

        # stream() HTTPError -> ApiError, invalid JSON -> ApiError, non-dict JSON -> stop
        http_err_resp = MagicMock()
        http_err_resp.raise_for_status.side_effect = requests.HTTPError(response=MagicMock())
        mock_session.get.side_effect = [http_err_resp]
        with pytest.raises(ApiError):
            list(ep.stream())

        bad_json_resp = MagicMock()
        bad_json_resp.raise_for_status.return_value = None
        bad_json_resp.json.side_effect = ValueError("bad json")
        mock_session.get.side_effect = [bad_json_resp]
        with pytest.raises(ApiError, match="Invalid JSON"):
            list(ep.stream())

        list_json_resp = MagicMock()
        list_json_resp.raise_for_status.return_value = None
        list_json_resp.json.return_value = ["not-a-dict"]
        mock_session.get.side_effect = [list_json_resp]
        assert list(ep.stream()) == []

    @requires_httpx2
    @pytest.mark.asyncio
    async def test_async_endpoint_branches(self) -> None:
        # _client is None fallback uses temp_client, tuple timeout, UnsupportedProtocol, iter_pages errors
        ep = AsyncEndpoint(
            url={"base": "https://api.mailgun.net/v3/", "keys": ["domains"]},
            headers={"User-agent": "test"},
            auth=("api", "key"),
            client=None,  # type: ignore[arg-type]
            timeout=(2.0, 5.0),
        )
        ep.retry_policy = RetryPolicy(max_retries=1, base_delay=0.0, max_delay=0.0)

        ok_resp = httpx2.Response(
            200,
            json={"items": []},
            request=httpx2.Request("GET", "https://api.mailgun.net/v3/domains"),
        )
        mock_temp = AsyncMock()
        mock_temp.__aenter__.return_value = mock_temp
        mock_temp.request.return_value = ok_resp
        with patch("mailgun.endpoints.httpx2.AsyncClient", return_value=mock_temp):
            res = await ep.get()
            assert res.status_code == 200

        # Transient error where response has no aclose
        mock_client = MagicMock(spec=httpx2.AsyncClient)
        mock_client.request = AsyncMock(side_effect=[_ResponseNoClose(), ok_resp])
        ep_with_client = AsyncEndpoint(
            url={"base": "https://api.mailgun.net/v3/", "keys": ["domains"]},
            headers={"User-agent": "test"},
            auth=("api", "key"),
            client=mock_client,
        )
        ep_with_client.retry_policy = RetryPolicy(max_retries=1, base_delay=0.0, max_delay=0.0)
        res2 = await ep_with_client.get()
        assert res2.status_code == 200

        # Non-transient UnsupportedProtocol raises ApiError immediately
        mock_client.request = AsyncMock(side_effect=httpx2.UnsupportedProtocol("bad proto"))
        with pytest.raises(ApiError):
            await ep_with_client.get()

        # stream() invalid JSON & non-dict JSON
        bad_json_resp = MagicMock()
        bad_json_resp.raise_for_status.return_value = None
        bad_json_resp.json.side_effect = ValueError("bad json")
        mock_client.request = AsyncMock(return_value=bad_json_resp)
        with pytest.raises(ApiError, match="Invalid JSON"):
            async for _ in ep_with_client.stream():
                pass

        list_json_resp = MagicMock()
        list_json_resp.raise_for_status.return_value = None
        list_json_resp.json.return_value = ["not-a-dict"]
        mock_client.request = AsyncMock(return_value=list_json_resp)
        items = [item async for item in ep_with_client.stream()]
        assert items == []

    def test_pydantic_models_amp_html_redos_and_prefix_validation(self) -> None:
        # amp-html alias
        schema = SendMessageSchema.model_validate(
            {
                "to": "user@example.com",
                "from": "sender@example.com",
                "amp-html": "<!doctype html><html amp4email></html>",
            }
        )
        assert schema.amp_html is not None

        # Empty email / invalid email / control char branches
        with pytest.raises(ValueError, match="cannot be empty"):
            SendMessageSchema(to="", from_="sender@example.com", text="hi")
        with pytest.raises(ValueError, match="Invalid email format"):
            SendMessageSchema(to="bad email@example.com", from_="sender@example.com", text="hi")

        # custom_params empty key after prefix & control char
        with pytest.raises(ValueError, match="non-empty key name"):
            SendMessageSchema(
                to="user@example.com",
                from_="sender@example.com",
                text="hi",
                custom_params={"v:": "val"},
            )
        with pytest.raises(ValueError, match="Control characters"):
            SendMessageSchema(
                to="user@example.com",
                from_="sender@example.com",
                text="hi",
                custom_params={"v:key": "val\x00"},
            )

        # ReDoS O(n) 50k-char benchmark (< 0.2s)
        adversarial_email = ("a" * 50_000) + "@example"
        t0 = time.perf_counter()
        with pytest.raises(ValueError, match="Invalid email format"):
            SendMessageSchema(to=adversarial_email, from_="sender@example.com", text="hi")
        elapsed = time.perf_counter() - t0
        assert elapsed < 0.2

    @pytest.mark.asyncio
    async def test_webhooks_and_testing_doubles_branches(self) -> None:
        # Empty signing_key triggers ValueError inside verify_webhook_signature -> WebhookVerificationError
        with pytest.raises(WebhookVerificationError, match="Invalid webhook signature parameters"):
            parse_webhook_event(
                {"token": "tok", "timestamp": "123", "signature": "sig"},
                "   ",
            )

        # MockMailgunClient & MockEndpoint delete / stream / ping equality / await MockResponse
        mock_client = MockMailgunClient()
        ep: MockEndpoint = mock_client.domains
        del_resp = ep.delete(domain="example.com", headers={"X-Test": "1"})
        assert isinstance(del_resp, MockResponse)
        awaited = await del_resp
        assert awaited is del_resp
        stream_items = list(ep.stream(domain="example.com"))
        assert stream_items == []

        ping_res = _MockPingResult(ok=True)
        assert (ping_res == "not-bool") is False
        assert hash(ping_res) == hash(True)
