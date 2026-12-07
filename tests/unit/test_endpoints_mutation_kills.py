from __future__ import annotations

import inspect
import io
import logging
import re
import sys
from pathlib import PurePosixPath
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import requests

from mailgun import routes
from mailgun.config import RetryPolicy
from mailgun.endpoints import AsyncEndpoint, Endpoint, build_path_from_keys
from mailgun.handlers.error_handler import ApiError, MailgunTimeoutError
from mailgun.security import SecureHTTPAdapter, SecurityGuard
from tests.conftest import requires_httpx2


if TYPE_CHECKING:
    from pathlib import Path

    import httpx2
else:
    from mailgun._httpx_compat import httpx as httpx2


_ENDPOINTS_MOD: Any = sys.modules["mailgun.endpoints"]
BASE_EP: Any = _ENDPOINTS_MOD.BaseEndpoint

BASE_URL_DICT: dict[str, Any] = {
    "base": "https://api.mailgun.net/v3",
    "keys": ["domains"],
}
EXPECTED_URL = "https://api.mailgun.net/v3"


class _TrackingStream:
    """Seekable stream that records every seek() call to detect redundant or skipped rewinds."""

    def __init__(self, initial_offset: int = 4) -> None:
        self._buf = io.BytesIO(b"0123hello-world")
        self._buf.seek(initial_offset)
        self.seek_calls: list[int] = []

    def read(self, size: int = -1) -> bytes:
        return self._buf.read(size)

    def tell(self) -> int:
        return self._buf.tell()

    def seek(self, offset: int, whence: int = 0) -> int:
        self.seek_calls.append(offset)
        return self._buf.seek(offset, whence)

    def seekable(self) -> bool:
        return True


class _UnseekableStream:
    """Readable stream that explicitly reports seekable() == False."""

    def read(self, size: int = -1) -> bytes:
        return b"data"

    def seekable(self) -> bool:
        return False


class TestSyncEndpointApiCallMutations:
    @requires_httpx2
    @pytest.mark.asyncio
    async def test_control_char_in_target_url_checks_exact_context(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        ep = Endpoint(url=BASE_URL_DICT, headers={}, auth=("api", "key"))
        async_ep = AsyncEndpoint(
            url=BASE_URL_DICT,
            headers={},
            auth=("api", "key"),
            client=AsyncMock(spec=httpx2.AsyncClient),
        )
        monkeypatch.setattr(
            BASE_EP,
            "build_url",
            staticmethod(lambda *a, **kw: "https://api.mailgun.net/v3/bad\x1furl"),
        )
        with pytest.raises(ValueError, match="Control characters detected in Endpoint URL:"):
            ep.api_call(("api", "key"), "get", BASE_URL_DICT, headers={})

        with pytest.raises(ValueError, match="Control characters detected in Endpoint URL:"):
            await async_ep.api_call(("api", "key"), "get", BASE_URL_DICT, headers={})

    def test_dry_run_metadata_and_exact_log(self, caplog: pytest.LogCaptureFixture) -> None:
        ep = Endpoint(url=BASE_URL_DICT, headers={}, auth=("api", "key"), dry_run=True)
        with caplog.at_level(logging.INFO, logger="mailgun.endpoints"):
            resp = ep.api_call(("api", "key"), "post", BASE_URL_DICT, headers={})

        assert resp is not None
        assert resp.status_code == 200
        assert resp.encoding == "utf-8"
        assert resp.url == EXPECTED_URL
        assert resp.json()["id"] == "<dry-run-mock-id>"
        assert f"DRY RUN: Intercepting sync POST request to {EXPECTED_URL}" in caplog.messages

    def test_forwarded_kwargs_timeout_files_audit_and_logs(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        audits: list[tuple[str, tuple[object, ...]]] = []
        monkeypatch.setattr(sys, "audit", lambda ev, *args: audits.append((ev, args)))

        captured_kwargs: dict[str, Any] = {}

        def fake_post(target_url: str, **kwargs: Any) -> Any:
            captured_kwargs["target_url"] = target_url
            captured_kwargs.update(kwargs)
            resp = requests.Response()
            resp.status_code = 200
            resp._content = b"{}"
            return resp

        session = MagicMock(spec=requests.Session)
        session.post.side_effect = fake_post

        ep = Endpoint(
            url=BASE_URL_DICT,
            headers={"Content-Type": "application/json", "X-Keep": "1"},
            auth=("api", "secret"),
            session=session,
            timeout=60,
        )
        upload = [("attachment", ("a.txt", b"hello"))]
        cert_path = str(tmp_path / "client.pem")

        with caplog.at_level(logging.DEBUG, logger="mailgun.endpoints"):
            resp = ep.api_call(
                ("api", "secret"),
                "post",
                BASE_URL_DICT,
                headers={"Content-Type": "application/json", "X-Keep": "1"},
                data={"k": "v"},
                filters={"limit": 5},
                timeout=12.5,
                files=upload,
                cert=cert_path,
            )

        assert resp is not None
        assert resp.status_code == 200
        assert ("mailgun.api.request", ("POST", EXPECTED_URL)) in audits
        assert captured_kwargs["target_url"] == EXPECTED_URL
        assert "Content-Type" not in captured_kwargs["headers"]
        assert captured_kwargs["headers"]["X-Keep"] == "1"
        assert captured_kwargs["data"] == {"k": "v"}
        assert captured_kwargs["params"] == {"limit": 5}
        assert captured_kwargs["auth"] == ("api", "secret")
        assert captured_kwargs["timeout"] == 12.5
        assert captured_kwargs["files"] == upload
        assert captured_kwargs["verify"] is True
        assert captured_kwargs["stream"] is False
        assert captured_kwargs["allow_redirects"] is False
        assert captured_kwargs["cert"] == cert_path

        assert f"Sending Request: POST {EXPECTED_URL}" in caplog.messages
        assert f"API Success 200 | POST {EXPECTED_URL}" in caplog.messages

    def test_error_status_log_thresholds_sync_and_async(
        self,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        session = MagicMock(spec=requests.Session)
        bad_resp = requests.Response()
        bad_resp.status_code = 400
        session.get.return_value = bad_resp

        ep = Endpoint(url=BASE_URL_DICT, headers={}, auth=("api", "key"), session=session)
        with caplog.at_level(logging.DEBUG, logger="mailgun.endpoints"):
            ep.api_call(("api", "key"), "get", BASE_URL_DICT, headers={})
            BASE_EP._log_response_status(399, "get", EXPECTED_URL)
            BASE_EP._log_response_status("400", "get", EXPECTED_URL)
            BASE_EP._log_response_status(399, "post", EXPECTED_URL, is_async=True)
            BASE_EP._log_response_status(400, "post", EXPECTED_URL, is_async=True)

        assert f"API Error 400 | GET {EXPECTED_URL}" in caplog.messages
        assert f"API Success 399 | GET {EXPECTED_URL}" in caplog.messages
        assert f"API Success 400 | GET {EXPECTED_URL}" in caplog.messages
        assert f"API Async Success 399 | POST {EXPECTED_URL}" in caplog.messages
        assert f"API Async Error 400 | POST {EXPECTED_URL}" in caplog.messages

    @pytest.mark.parametrize("transient_code", [429, 500, 502, 503, 504])
    def test_transient_status_codes_retry_close_rewind_and_log(
        self,
        transient_code: int,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        sleeps: list[float] = []

        def _record_sleep(delay: float) -> None:
            if not isinstance(delay, (int, float)):
                raise TypeError("sleep requires numeric delay")
            sleeps.append(float(delay))

        monkeypatch.setattr("mailgun.endpoints.time.sleep", _record_sleep)

        stream = _TrackingStream(initial_offset=4)

        def make_transient(*, fail_close: bool = False) -> MagicMock:
            r = MagicMock()
            r.status_code = transient_code
            r.headers = {}
            if fail_close:
                r.close.side_effect = RuntimeError("close boom")
            return r

        r1 = make_transient(fail_close=True)
        r2 = make_transient(fail_close=False)
        r3 = MagicMock(status_code=200, headers={})

        session = MagicMock(spec=requests.Session)
        session.post.side_effect = [r1, r2, r3]

        ep: Any = Endpoint(url=BASE_URL_DICT, headers={}, auth=("api", "key"), session=session)
        ep.retry_policy = RetryPolicy(max_retries=2, base_delay=0.25)

        with caplog.at_level(logging.WARNING, logger="mailgun.endpoints"):
            out = ep.api_call(
                ("api", "key"),
                "post",
                BASE_URL_DICT,
                headers={},
                files=[("attachment", ("f.bin", stream))],
            )

        assert out is r3
        assert session.post.call_count == 3
        r1.close.assert_called_once()
        r2.close.assert_called_once()
        assert stream.seek_calls == [4, 4]
        assert len(sleeps) == 2
        assert (
            f"API Transient Error {transient_code} | Retrying in {sleeps[0]:.2f}s (Attempt 1/2) | URL: {EXPECTED_URL}"
            in caplog.messages
        )
        assert (
            f"API Transient Error {transient_code} | Retrying in {sleeps[1]:.2f}s (Attempt 2/2) | URL: {EXPECTED_URL}"
            in caplog.messages
        )

    def test_non_transient_505_does_not_retry_and_respects_max_attempts(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr("mailgun.endpoints.time.sleep", lambda _: None)
        session = MagicMock(spec=requests.Session)
        session.get.return_value = MagicMock(status_code=505, headers={})

        ep: Any = Endpoint(url=BASE_URL_DICT, headers={}, auth=("api", "key"), session=session)
        ep.retry_policy = RetryPolicy(max_retries=2)
        resp = ep.api_call(("api", "key"), "get", BASE_URL_DICT, headers={})
        assert resp is not None
        assert resp.status_code == 505
        assert session.get.call_count == 1

        session.get.reset_mock()
        session.get.return_value = MagicMock(status_code=503, headers={})
        ep.retry_policy = RetryPolicy(max_retries=1, base_delay=0.01)
        ep.api_call(("api", "key"), "get", BASE_URL_DICT, headers={})
        assert session.get.call_count == 2

    @requires_httpx2
    @pytest.mark.asyncio
    async def test_zero_attempts_returns_none(self) -> None:
        session = MagicMock(spec=requests.Session)
        ep: Any = Endpoint(url=BASE_URL_DICT, headers={}, auth=("api", "key"), session=session)
        ep.retry_policy = MagicMock(max_retries=-1)
        assert ep.api_call(("api", "key"), "get", BASE_URL_DICT, headers={}) is None

        async_ep: Any = AsyncEndpoint(
            url=BASE_URL_DICT,
            headers={},
            auth=("api", "key"),
            client=AsyncMock(spec=httpx2.AsyncClient),
        )
        async_ep.retry_policy = MagicMock(max_retries=-1)
        assert await async_ep.api_call(("api", "key"), "get", BASE_URL_DICT, headers={}) is None

    @pytest.mark.parametrize(
        "exc_cls",
        [
            requests.exceptions.InvalidURL,
            requests.exceptions.InvalidHeader,
            requests.exceptions.InvalidSchema,
            requests.exceptions.MissingSchema,
        ],
    )
    def test_unrecoverable_request_exceptions_fail_immediately(
        self,
        exc_cls: type[requests.RequestException],
    ) -> None:
        session = MagicMock(spec=requests.Session)
        session.get.side_effect = exc_cls("bad req")

        ep: Any = Endpoint(url=BASE_URL_DICT, headers={}, auth=("api", "key"), session=session)
        ep.retry_policy = RetryPolicy(max_retries=3)

        with pytest.raises(
            ApiError,
            match=r"API request failed for GET https://api\.mailgun\.net/v3: bad req",
        ):
            ep.api_call(("api", "key"), "get", BASE_URL_DICT, headers={})
        assert session.get.call_count == 1

    def test_network_retry_and_exhaustion_logs_for_timeout_conn_and_generic(
        self,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        sleeps: list[float] = []

        def _record_sleep(delay: float) -> None:
            if not isinstance(delay, (int, float)):
                raise TypeError("sleep needs float")
            sleeps.append(float(delay))

        monkeypatch.setattr("mailgun.endpoints.time.sleep", _record_sleep)

        session = MagicMock(spec=requests.Session)
        conn_err = requests.ConnectionError("dns down")
        session.get.side_effect = [conn_err, conn_err]

        ep: Any = Endpoint(url=BASE_URL_DICT, headers={}, auth=("api", "key"), session=session)
        ep.retry_policy = RetryPolicy(max_retries=1, base_delay=0.25)

        with (
            caplog.at_level(logging.WARNING, logger="mailgun.endpoints"),
            pytest.raises(
                ApiError,
                match=r"Network routing failed for GET https://api\.mailgun\.net/v3: dns down",
            ),
        ):
            ep.api_call(("api", "key"), "get", BASE_URL_DICT, headers={})

        redacted_conn = "{'response': None, 'request': None}"
        assert session.get.call_count == 2
        assert len(sleeps) == 1
        assert (
            f"Network Error: {redacted_conn} | Retrying in {sleeps[0]:.2f}s | URL: {EXPECTED_URL}"
            in caplog.messages
        )
        assert f"Network routing failed for GET {EXPECTED_URL}: {redacted_conn}" in caplog.messages

        session.post.side_effect = requests.Timeout("read timed out")
        ep.retry_policy = RetryPolicy(max_retries=3)
        caplog.clear()
        with (
            caplog.at_level(logging.ERROR, logger="mailgun.endpoints"),
            pytest.raises(
                MailgunTimeoutError,
                match=r"Request timed out for POST https://api\.mailgun\.net/v3",
            ),
        ):
            ep.api_call(
                ("api", "key"),
                "post",
                BASE_URL_DICT,
                headers={},
                files=[("attachment", ("stream.bin", _UnseekableStream()))],
            )
        assert session.post.call_count == 1
        assert f"Request timed out for POST {EXPECTED_URL}" in caplog.messages

        session.delete.side_effect = requests.RequestException("weird transport failure")
        ep.retry_policy = RetryPolicy(max_retries=0)
        caplog.clear()
        with (
            caplog.at_level(logging.ERROR, logger="mailgun.endpoints"),
            pytest.raises(
                ApiError,
                match=r"API request failed for DELETE https://api\.mailgun\.net/v3: weird transport failure",
            ),
        ):
            ep.api_call(("api", "key"), "delete", BASE_URL_DICT, headers={})
        assert f"API request failed for DELETE {EXPECTED_URL}" in caplog.messages


class TestAsyncEndpointAndHelperMutations:
    @requires_httpx2
    @pytest.mark.asyncio
    async def test_async_dry_run_temp_client_and_retry_logs(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        sleeps: list[float] = []

        async def fake_sleep(d: float) -> None:
            if not isinstance(d, (int, float)):
                raise TypeError("sleep requires float")
            sleeps.append(float(d))

        monkeypatch.setattr("mailgun.endpoints.asyncio.sleep", fake_sleep)

        dry_ep = AsyncEndpoint(url=BASE_URL_DICT, headers={}, auth=("api", "key"), dry_run=True)
        with caplog.at_level(logging.INFO, logger="mailgun.endpoints"):
            dry_resp = await dry_ep.api_call(("api", "key"), "get", BASE_URL_DICT, headers={})
        assert dry_resp is not None
        assert dry_resp.status_code == 200
        assert dry_resp.request.method == "GET"
        assert str(dry_resp.request.url) == EXPECTED_URL
        assert f"DRY RUN: Intercepting async GET request to {EXPECTED_URL}" in caplog.messages

        stream = _TrackingStream(initial_offset=4)
        r1 = MagicMock(status_code=502, headers={})
        r1.aclose = AsyncMock(side_effect=RuntimeError("aclose boom"))
        r2 = MagicMock(status_code=200, headers={})

        client = AsyncMock(spec=httpx2.AsyncClient)
        client.request = AsyncMock(side_effect=[r1, r2])

        ep: Any = AsyncEndpoint(
            url=BASE_URL_DICT,
            headers={},
            auth=("api", "key"),
            client=client,
            timeout=(3.0, 15.0),
        )
        ep.retry_policy = RetryPolicy(max_retries=1, base_delay=0.5)

        caplog.clear()
        with caplog.at_level(logging.DEBUG, logger="mailgun.endpoints"):
            res = await ep.api_call(
                ("api", "key"),
                "post",
                BASE_URL_DICT,
                headers={"X-Test": "1"},
                data={"form": "val"},
                filters={"p": "1"},
                files=[("attachment", ("x.bin", stream))],
                proxies={"https": "http://127.0.0.1:8080"},
                cert=str(tmp_path / "client.pem"),
            )

        assert res is r2
        r1.aclose.assert_awaited_once()
        assert stream.seek_calls == [4]
        assert len(sleeps) == 1
        sent_kw = client.request.call_args.kwargs
        assert sent_kw["method"] == "POST"
        assert sent_kw["url"] == EXPECTED_URL
        assert sent_kw["auth"] == ("api", "key")
        assert sent_kw["follow_redirects"] is False
        assert sent_kw["data"] == {"form": "val"}
        assert "content" not in sent_kw
        assert "proxies" not in sent_kw
        assert "cert" not in sent_kw
        assert isinstance(sent_kw["timeout"], httpx2.Timeout)
        assert sent_kw["timeout"].connect == 3.0
        assert sent_kw["timeout"].read == 15.0
        assert f"Sending Async Request: POST {EXPECTED_URL}" in caplog.messages
        assert (
            f"API Async Transient Error 502 | Retrying in {sleeps[0]:.2f}s (Attempt 1/1) | URL: {EXPECTED_URL}"
            in caplog.messages
        )
        assert f"API Async Success 200 | POST {EXPECTED_URL}" in caplog.messages

        temp_inner = AsyncMock()
        temp_inner.request = AsyncMock(return_value=MagicMock(status_code=200, headers={}))
        temp_cm = MagicMock()
        temp_cm.__aenter__ = AsyncMock(return_value=temp_inner)
        temp_cm.__aexit__ = AsyncMock(return_value=None)
        fake_ctx = object()
        monkeypatch.setattr(SecurityGuard, "create_tls_context", lambda: fake_ctx)
        captured_verify: list[object] = []

        def _fake_async_client(*, verify: object = None, trust_env: bool = True, **_kw: Any) -> Any:
            captured_verify.append((verify, trust_env))
            return temp_cm

        monkeypatch.setattr(httpx2, "AsyncClient", _fake_async_client)
        standalone_async = AsyncEndpoint(url=BASE_URL_DICT, headers={}, auth=("api", "key"))
        await standalone_async.api_call(
            ("api", "key"), "put", BASE_URL_DICT, headers={}, data=b"raw"
        )
        assert captured_verify == [(fake_ctx, False)]
        assert temp_inner.request.call_args.kwargs["content"] == b"raw"
        assert "files" not in temp_inner.request.call_args.kwargs

    @requires_httpx2
    @pytest.mark.asyncio
    async def test_async_error_branches_and_import_guard(
        self,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        sleeps: list[float] = []

        async def fake_sleep(d: float) -> None:
            sleeps.append(float(d))

        monkeypatch.setattr("mailgun.endpoints.asyncio.sleep", fake_sleep)

        client = AsyncMock(spec=httpx2.AsyncClient)
        ep: Any = AsyncEndpoint(url=BASE_URL_DICT, headers={}, auth=("api", "key"), client=client)

        for non_retry_exc in (
            httpx2.UnsupportedProtocol("bad proto"),
            httpx2.DecodingError("bad decode"),
            httpx2.InvalidURL("bad async url"),
        ):
            client.request = AsyncMock(side_effect=non_retry_exc)
            ep.retry_policy = RetryPolicy(max_retries=2)
            with pytest.raises(
                ApiError, match=r"API request failed for GET https://api\.mailgun\.net/v3:"
            ):
                await ep.api_call(("api", "key"), "get", BASE_URL_DICT, headers={})
            assert client.request.call_count == 1

        conn_err = httpx2.ConnectError("async dns down")
        client.request = AsyncMock(side_effect=[conn_err, conn_err])
        ep.retry_policy = RetryPolicy(max_retries=1, base_delay=0.2)
        caplog.clear()
        with (
            caplog.at_level(logging.WARNING, logger="mailgun.endpoints"),
            pytest.raises(
                ApiError,
                match=r"Network routing failed for GET https://api\.mailgun\.net/v3: async dns down",
            ),
        ):
            await ep.api_call(("api", "key"), "get", BASE_URL_DICT, headers={})

        redacted_async = "{'_request': None}"
        assert (
            f"Async Network Error: {redacted_async} | Retrying in {sleeps[0]:.2f}s (Attempt 1/1) | URL: {EXPECTED_URL}"
            in caplog.messages
        )
        assert f"Network routing failed for GET {EXPECTED_URL}: {redacted_async}" in caplog.messages

        client.request = AsyncMock(side_effect=httpx2.TimeoutException("async slow"))
        ep.retry_policy = RetryPolicy(max_retries=0)
        caplog.clear()
        with (
            caplog.at_level(logging.ERROR, logger="mailgun.endpoints"),
            pytest.raises(
                MailgunTimeoutError,
                match=r"Request timed out for POST https://api\.mailgun\.net/v3",
            ),
        ):
            await ep.api_call(("api", "key"), "post", BASE_URL_DICT, headers={})
        assert f"Request timed out for POST {EXPECTED_URL}" in caplog.messages

        client.request = AsyncMock(side_effect=httpx2.RequestError("generic async err"))
        ep.retry_policy = RetryPolicy(max_retries=0)
        caplog.clear()
        with (
            caplog.at_level(logging.ERROR, logger="mailgun.endpoints"),
            pytest.raises(
                ApiError,
                match=r"API request failed for DELETE https://api\.mailgun\.net/v3: generic async err",
            ),
        ):
            await ep.api_call(("api", "key"), "delete", BASE_URL_DICT, headers={})
        assert f"API request failed for DELETE {EXPECTED_URL}" in caplog.messages

        monkeypatch.setattr("mailgun.endpoints.httpx2", None)
        with pytest.raises(ImportError, match="AsyncEndpoint requires the 'async' extra"):
            AsyncEndpoint(url=BASE_URL_DICT, headers={}, auth=None)

        with pytest.raises(MailgunTimeoutError):
            BASE_EP._handle_api_error(requests.Timeout("t"), "get", EXPECTED_URL)
        with pytest.raises(ApiError, match="Network routing failed"):
            BASE_EP._handle_api_error(requests.ConnectionError("c"), "get", EXPECTED_URL)
        pre_err = ApiError("already api error")
        with pytest.raises(ApiError) as re_exc:
            BASE_EP._handle_api_error(pre_err, "get", EXPECTED_URL)
        assert re_exc.value is pre_err

    @requires_httpx2
    @pytest.mark.asyncio
    async def test_sync_and_async_verb_methods_forward_exact_args(self) -> None:
        standalone: Any = Endpoint(url=BASE_URL_DICT, headers={"Base": "0"}, auth=("api", "key"))
        try:
            assert isinstance(standalone._session.get_adapter("https://x"), SecureHTTPAdapter)
            assert isinstance(standalone._session.get_adapter("http://x"), SecureHTTPAdapter)
            assert standalone._timeout == 60
            assert standalone.dry_run is False
            assert standalone.retry_policy is None
        finally:
            standalone._session.close()

        ep = Endpoint(
            url=BASE_URL_DICT,
            headers={"Base": "0"},
            auth=("api", "key"),
            session=MagicMock(spec=requests.Session),
        )
        with patch.object(Endpoint, "api_call", return_value=MagicMock()) as m_sync:
            ep.get(filters={"f": 1}, domain="d.com", headers={"H": "1"}, timeout=9)
            assert m_sync.call_args.args == (("api", "key"), "get", BASE_URL_DICT)
            assert m_sync.call_args.kwargs == {
                "domain": "d.com",
                "headers": {"Base": "0", "H": "1"},
                "filters": {"f": 1},
                "timeout": 9,
            }

            ep.create(
                data={"a": 1},
                filters={"f": 1},
                domain="d.com",
                headers={"H": "2"},
                files=[("x", b"1")],
                timeout=8,
            )
            assert m_sync.call_args.args == (("api", "key"), "post", BASE_URL_DICT)
            assert m_sync.call_args.kwargs == {
                "files": [("x", b"1")],
                "domain": "d.com",
                "headers": {"Base": "0", "H": "2"},
                "data": {"a": 1},
                "filters": {"f": 1},
                "timeout": 8,
            }

            ep.create(data={"a": 1}, headers={"Kw": "3"})
            assert m_sync.call_args.kwargs["headers"] == {"Base": "0", "Kw": "3"}

            ep.put(data={"a": 1}, filters={"f": 1}, domain="d.com", headers={"H": "1"})
            assert m_sync.call_args.args == (("api", "key"), "put", BASE_URL_DICT)
            assert m_sync.call_args.kwargs["data"] == {"a": 1}

            ep.patch(data={"a": 1}, filters={"f": 1}, domain="d.com", headers={"H": "1"})
            assert m_sync.call_args.args == (("api", "key"), "patch", BASE_URL_DICT)
            assert m_sync.call_args.kwargs["data"] == {"a": 1}

            ep.update(data={"a": 1}, filters={"f": 1}, domain="d.com", headers={"H": "1"})
            assert m_sync.call_args.args == (("api", "key"), "put", BASE_URL_DICT)
            assert m_sync.call_args.kwargs["headers"] == {"Base": "0", "H": "1"}

            ep.delete(domain="d.com", headers={"H": "1"}, timeout=7)
            assert m_sync.call_args.args == (("api", "key"), "delete", BASE_URL_DICT)
            assert m_sync.call_args.kwargs == {
                "headers": {"Base": "0", "H": "1"},
                "domain": "d.com",
                "timeout": 7,
            }

        aep = AsyncEndpoint(
            url=BASE_URL_DICT,
            headers={"Base": "0"},
            auth=("api", "key"),
            client=AsyncMock(spec=httpx2.AsyncClient),
        )
        with patch.object(AsyncEndpoint, "api_call", new_callable=AsyncMock) as m_async:
            await aep.get(filters={"f": 1}, domain="d.com", headers={"H": "1"}, timeout=9)
            assert m_async.call_args.args == (("api", "key"), "get", BASE_URL_DICT)
            assert m_async.call_args.kwargs["headers"] == {"Base": "0", "H": "1"}

            await aep.create(
                data={"a": 1},
                filters={"f": 1},
                domain="d.com",
                headers={"H": "2"},
                files=[("x", b"1")],
            )
            assert m_async.call_args.args == (("api", "key"), "post", BASE_URL_DICT)
            assert m_async.call_args.kwargs["files"] == [("x", b"1")]

            await aep.create(data={"a": 1}, headers={"Kw": "3"})
            assert m_async.call_args.kwargs["headers"] == {"Base": "0", "Kw": "3"}

            await aep.put(data={"a": 1}, filters={"f": 1}, domain="d.com", headers={"H": "1"})
            assert m_async.call_args.args == (("api", "key"), "put", BASE_URL_DICT)

            await aep.patch(data={"a": 1}, filters={"f": 1}, domain="d.com", headers={"H": "1"})
            assert m_async.call_args.args == (("api", "key"), "patch", BASE_URL_DICT)

            await aep.update(data={"a": 1}, filters={"f": 1}, domain="d.com", headers={"H": "1"})
            assert m_async.call_args.args == (("api", "key"), "put", BASE_URL_DICT)

            await aep.delete(domain="d.com", headers={"H": "1"}, timeout=7)
            assert m_async.call_args.args == (("api", "key"), "delete", BASE_URL_DICT)
            assert m_async.call_args.kwargs["domain"] == "d.com"

    def test_handler_registry_deprecation_and_base_helpers(
        self,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        assert build_path_from_keys([]) == ""
        assert (
            build_path_from_keys(x for x in ["domains", "0", None, "  ", "sub"]) == "/domains/0/sub"
        )
        assert build_path_from_keys([0, None, "", "   ", "a b"]) == "/0/a%20b"  # type: ignore[list-item]

        load_handler = _ENDPOINTS_MOD.__dict__["_load_handler"]
        load_handler.cache_clear()

        expected_handlers = {
            "domains": "handle_domains",
            "dkim_authority": "handle_domains",
            "dkim_selector": "handle_domains",
            "web_prefix": "handle_domains",
            "domainlist": "handle_domainlist",
            "dkim": "handle_dkimkeys",
            "sending_queues": "handle_sending_queues",
            "mailboxes": "handle_mailboxes_credentials",
            "webhooks": "handle_webhooks",
            "bounces": "handle_bounces",
            "unsubscribes": "handle_unsubscribes",
            "whitelists": "handle_whitelists",
            "complaints": "handle_complaints",
            "resendmessage": "handle_resend_message",
            "ips": "handle_ips",
            "ip_pools": "handle_ippools",
            "tags": "handle_tags",
            "routes": "handle_routes",
            "lists": "handle_lists",
            "templates": "handle_templates",
            "address": "handle_address_validate",
            "addressvalidate": "handle_address_validate",
            "address_bulk": "handle_address_validate",
            "address_preview": "handle_address_validate",
            "address_validate": "handle_address_validate",
            "inbox": "handle_inbox",
            "analytics": "handle_metrics",
            "bounce-classification": "handle_bounce_classification",
            "users": "handle_users",
            "keys": "handle_keys",
            "unknown_key": "handle_default",
        }
        for key, fn_name in expected_handlers.items():
            load_handler.cache_clear()
            assert load_handler(key).__name__ == fn_name

        monkeypatch.setattr(
            routes,
            "get_deprecated_regexes",
            lambda: {
                re.compile(r"/v3/deprecated_one"): "First msg",
                re.compile(r"/v3/deprecated"): "Second msg",
            },
        )
        # Hostname matching regex must NOT warn because only urlparse().path is checked
        BASE_EP._warn_if_deprecated("get", "https://deprecated_one.example.com/v3/ok")

        frame = inspect.currentframe()
        assert frame is not None

        caplog.clear()
        with (
            caplog.at_level(logging.WARNING, logger="mailgun.endpoints"),
            pytest.warns(
                DeprecationWarning,
                match=r"DEPRECATED API CALL \(GET /v3/deprecated_one\): First msg",
            ) as caught,
        ):
            BASE_EP._warn_if_deprecated("get", "https://api.mailgun.net/v3/deprecated_one")

        assert len(caught) == 1
        assert isinstance(caught[0].lineno, int)
        assert caught[0].lineno > 0
        assert caplog.messages == ["DEPRECATED API CALL (GET /v3/deprecated_one): First msg"]

        # Payload preparation: default=str, None, str, bytes, and multipart Content-Type removal
        d_json, h_json = BASE_EP._prepare_payload(
            {"p": PurePosixPath("relative-path-token")},
            None,
            {"ConTent-TyPe": "Application/JSON"},
        )
        assert d_json == '{"p":"relative-path-token"}'
        assert h_json == {"ConTent-TyPe": "Application/JSON"}

        d_none, _ = BASE_EP._prepare_payload(None, None, {"Content-Type": "application/json"})
        assert d_none is None
        d_str, _ = BASE_EP._prepare_payload('{"raw":1}', None, {"Content-Type": "application/json"})
        assert d_str == '{"raw":1}'
        d_bytes, _ = BASE_EP._prepare_payload(
            b'{"raw":1}', None, {"Content-Type": "application/json"}
        )
        assert d_bytes == b'{"raw":1}'

        policy = RetryPolicy(max_retries=2, base_delay=1.0, respect_retry_after=True)
        resp_429 = MagicMock(headers={"Retry-After": "37"})
        assert BASE_EP._compute_retry_delay(policy, 429, resp_429, 0) == 37.0
        assert BASE_EP._compute_retry_delay(policy, 503, resp_429, 0) == 37.0
        assert BASE_EP._compute_retry_delay(policy, 500, resp_429, 0) < 10.0
        assert BASE_EP._compute_retry_delay(policy, 429, SimpleNamespace(headers=None), 0) < 10.0
        assert (
            BASE_EP._compute_retry_delay(policy, 429, MagicMock(headers={"Retry-After": "bad"}), 0)
            < 10.0
        )

        policy_ignore = RetryPolicy(max_retries=2, base_delay=1.0, respect_retry_after=False)
        assert BASE_EP._compute_retry_delay(policy_ignore, 429, resp_429, 0) < 10.0

        with pytest.raises(ApiError, match="Domain is required"):
            BASE_EP.build_url({"base": EXPECTED_URL, "keys": ["messages"]}, domain=None)

        ep: Any = Endpoint(
            url={"base": EXPECTED_URL, "keys": ["domains", "sub"]},
            headers={"A": "1"},
            session=MagicMock(spec=requests.Session),
        )
        assert repr(ep) == "<Endpoint target='/domains/sub'>"
        assert (
            repr(
                Endpoint(
                    url={"base": EXPECTED_URL},
                    headers={},
                    session=MagicMock(spec=requests.Session),
                )
            )
            == "<Endpoint target='/unknown'>"
        )

        kw: dict[str, Any] = {"headers": {1: 2}}
        assert ep._merge_headers(kw) == {"A": "1", "1": "2"}
        assert kw == {}
        assert ep._merge_headers({"headers": "invalid"}) == {"A": "1"}

        # Stream extraction, snapshotting, unseekable detection, and rewinding
        assert BASE_EP._iter_file_streams(None) == []
        s1 = io.BytesIO(b"1")
        s2 = io.BytesIO(b"2")
        assert BASE_EP._iter_file_streams(s1) == [s1]
        extracted = BASE_EP._iter_file_streams(
            [("a", ("x.txt", s1)), (s2,), ("b", b"bytes"), ("c", "str"), ("d", None)]
        )
        assert extracted[0] is s1
        assert extracted[1] == (s2,)
        assert len(extracted) == 2

        chunk_closed: list[bool] = []
        chunk_seeks: list[int] = []
        chunk_stream = SimpleNamespace(
            close=lambda: chunk_closed.append(True),
            chunk_size=1024,
            tell=lambda: 12,
            seek=chunk_seeks.append,
        )
        chunk_zero = SimpleNamespace(
            close=lambda: chunk_closed.append(False),
            chunk_size=1024,
            tell=lambda: 0,
            seek=lambda _off: (_ for _ in ()).throw(AssertionError("must not seek when offset=0")),
        )
        broken_tell = SimpleNamespace(
            tell=lambda: (_ for _ in ()).throw(OSError("bad fd")),
            seek=lambda _off: None,
        )
        snaps = BASE_EP._snapshot_stream_offsets(
            {"c1": ("x.bin", chunk_stream), "c0": chunk_zero, "err": broken_tell, "ok": s1}
        )
        assert snaps == [(chunk_stream, 12), (chunk_zero, 0), (s1, 0)]
        assert BASE_EP._has_unseekable_stream([chunk_stream, SimpleNamespace(), s1]) is False
        assert (
            BASE_EP._has_unseekable_stream(
                [chunk_stream, SimpleNamespace(), SimpleNamespace(read=lambda: b"x")]
            )
            is True
        )
        assert (
            BASE_EP._has_unseekable_stream(SimpleNamespace(read=lambda: b"x", seek=lambda _: 0))
            is True
        )
        assert (
            BASE_EP._has_unseekable_stream(SimpleNamespace(read=lambda: b"x", tell=lambda: 0))
            is True
        )
        BASE_EP._rewind_streams(snaps)
        assert chunk_closed == [True, False]
        assert chunk_seeks == [12]

        # Query casting for all bool truthy/falsy tokens and collection types
        for truthy in ("true", "TRUE", "1", "yes"):
            val = BASE_EP._cast_query_param(False, [truthy])
            assert val is True
        assert BASE_EP._cast_query_param(True, ["no"]) is False
        assert BASE_EP._cast_query_param([], ["single"]) == ["single"]
        assert BASE_EP._cast_query_param("ref", ["v1", "v2"]) == ["v1", "v2"]

        initial = {
            "flag": False,
            "count": 1,
            "ratio": 1.5,
            "tags": ["a"],
            "tup": ("a",),
            "s": {"a"},
        }
        current = {**initial, "dyn_int": 3}
        BASE_EP._advance_pagination_filters(
            "https://api.mailgun.net/v3/events?flag=yes&count=9&ratio=2.5&tags=x&tags=y&tup=p&s=z&dyn_int=7&cursor=nxt&multi=1&multi=2",
            initial,
            current,
        )
        assert current["flag"] is True
        assert current["count"] == 9
        assert current["ratio"] == 2.5
        assert current["tags"] == ["x", "y"]
        assert current["tup"] == ("p",)
        assert current["s"] == {"z"}
        assert current["dyn_int"] == 7
        assert current["cursor"] == "nxt"
        assert current["multi"] == ["1", "2"]

    @requires_httpx2
    @pytest.mark.asyncio
    async def test_sync_and_async_stream_pagination_and_error_guards(self) -> None:
        sync_ep = Endpoint(
            url=BASE_URL_DICT,
            headers={},
            auth=("api", "key"),
            session=MagicMock(spec=requests.Session),
        )

        err_http = requests.HTTPError("404")
        err_http.response = MagicMock(status_code=404)
        http_fail_resp = MagicMock()
        http_fail_resp.raise_for_status.side_effect = err_http
        with (
            patch.object(Endpoint, "get", return_value=http_fail_resp),
            pytest.raises(ApiError),
        ):
            list(sync_ep.stream())

        bad_json_resp = MagicMock()
        bad_json_resp.raise_for_status.return_value = None
        bad_json_resp.json.side_effect = ValueError("corrupt json")
        with (
            patch.object(Endpoint, "get", return_value=bad_json_resp),
            pytest.raises(ApiError, match="Invalid JSON in paginated response: corrupt json"),
        ):
            list(sync_ep.stream())

        non_dict_resp = SimpleNamespace(json=lambda: ["not-dict"])
        with patch.object(Endpoint, "get", return_value=non_dict_resp):
            assert list(sync_ep.stream()) == []

        same_url_resp = MagicMock(url="https://api.mailgun.net/v3/events?page=1")
        same_url_resp.raise_for_status.return_value = None
        same_url_resp.json.return_value = {
            "items": [{"id": 1}],
            "paging": {"next": "https://api.mailgun.net/v3/events?page=1"},
        }
        with patch.object(Endpoint, "get", return_value=same_url_resp):
            assert list(sync_ep.stream()) == [{"id": 1}]

        p1 = SimpleNamespace(
            url="https://api.mailgun.net/v3/events?page=1",
            json=lambda: {
                "items": [{"id": 1}],
                "paging": {"next": "https://api.mailgun.net/v3/events?limit=5"},
            },
        )
        p2 = SimpleNamespace(
            url="https://api.mailgun.net/v3/events?page=1",
            json=lambda: {
                "items": [{"id": 2}],
                "paging": {"next": "https://api.mailgun.net/v3/events?limit=5"},
            },
        )
        caller_filters = {"limit": 2}
        with patch.object(Endpoint, "get", side_effect=[p1, p2]) as mock_sync_get:
            assert list(
                sync_ep.stream(filters=caller_filters, domain="mg.test.com", timeout=11)
            ) == [
                {"id": 1},
                {"id": 2},
            ]
            assert caller_filters == {"limit": 2}
            assert mock_sync_get.call_args_list[0].kwargs == {
                "filters": {"limit": 2},
                "domain": "mg.test.com",
                "timeout": 11,
            }
            assert mock_sync_get.call_args_list[1].kwargs == {
                "filters": {"limit": 5},
                "domain": "mg.test.com",
                "timeout": 11,
            }

        async_ep = AsyncEndpoint(
            url=BASE_URL_DICT,
            headers={},
            auth=("api", "key"),
            client=AsyncMock(spec=httpx2.AsyncClient),
        )
        http_err_resp = MagicMock()
        http_err_resp.raise_for_status.side_effect = httpx2.HTTPStatusError(
            "500 error",
            request=MagicMock(),
            response=MagicMock(status_code=500),
        )
        with (
            patch.object(AsyncEndpoint, "get", new=AsyncMock(return_value=http_err_resp)),
            pytest.raises(ApiError),
        ):
            _ = [item async for item in async_ep.stream()]

        async_bad_json = SimpleNamespace(
            json=lambda: (_ for _ in ()).throw(ValueError("bad async json"))
        )
        with (
            patch.object(AsyncEndpoint, "get", new=AsyncMock(return_value=async_bad_json)),
            pytest.raises(ApiError, match="Invalid JSON in paginated response: bad async json"),
        ):
            _ = [item async for item in async_ep.stream()]

        async_non_dict = SimpleNamespace(json=lambda: ["bad"])
        with patch.object(AsyncEndpoint, "get", new=AsyncMock(return_value=async_non_dict)):
            assert [item async for item in async_ep.stream()] == []

        with patch.object(AsyncEndpoint, "get", new=AsyncMock(side_effect=[p1, p2])):
            assert [item async for item in async_ep.stream(filters={"limit": 2})] == [
                {"id": 1},
                {"id": 2},
            ]

    def test_has_unseekable_stream_seekable_false_and_partial_chunked_attrs(self) -> None:
        assert BASE_EP._has_unseekable_stream(_ReadableOnlyUnseekableStream()) is True
        assert (
            BASE_EP._has_unseekable_stream([("f1", ("a.bin", _ReadableOnlyUnseekableStream()))])
            is True
        )

        close_only = _PartialChunkedReadableStream(has_close=True, has_chunk_size=False)
        chunk_size_only = _PartialChunkedReadableStream(has_close=False, has_chunk_size=True)

        assert BASE_EP._has_unseekable_stream(close_only) is True
        assert BASE_EP._has_unseekable_stream(chunk_size_only) is True


class _ReadableOnlyUnseekableStream:
    """Readable stream without seek/tell whose seekable() explicitly returns False."""

    def read(self, size: int = -1) -> bytes:
        return b"unseekable-chunk"

    def seekable(self) -> bool:
        return False


class _PartialChunkedReadableStream:
    """Readable stream with only one of (close, chunk_size) and no seek/tell."""

    def __init__(self, *, has_close: bool, has_chunk_size: bool) -> None:
        if has_close:
            self.close = lambda: None
        if has_chunk_size:
            self.chunk_size = 512

    def read(self, size: int = -1) -> bytes:
        return b"partial-chunk"
