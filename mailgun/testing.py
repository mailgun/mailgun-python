"""In-memory test doubles for Mailgun SDK downstream unit testing."""

from __future__ import annotations

import copy
import threading
from collections.abc import Generator, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Final, Self, cast

from mailgun._json import dumps as json_dumps
from mailgun.config import Config
from mailgun.handlers.error_handler import ApiError


if TYPE_CHECKING:
    from types import TracebackType

    from mailgun.types import TimeoutType


__all__ = ["MockEndpoint", "MockMailgunClient", "MockResponse"]

_HTTP_ERROR_THRESHOLD: Final[int] = 400
_HTTP_SUCCESS_MIN: Final[int] = 200
_HTTP_SUCCESS_MAX: Final[int] = 300


def _default_mock_payload(message: str = "Queued. Thank you.") -> dict[str, Any]:
    return {
        "id": "<mock-mailgun-id>",
        "message": message,
        "items": [],
    }


def _safe_copy(value: Any) -> Any:
    try:
        return copy.deepcopy(value)
    except (TypeError, copy.Error):
        if isinstance(value, Mapping):
            return {k: _safe_copy(v) for k, v in value.items()}
        if isinstance(value, list):
            return [_safe_copy(item) for item in value]
        if isinstance(value, tuple):
            return tuple(_safe_copy(item) for item in value)
        return value


def _build_mock_response(
    response: MockResponse | None = None,
    *,
    status_code: int = 200,
    payload: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    url: str = "https://api.mailgun.net/v3/mock",
    text: str = "",
) -> MockResponse:
    if response is not None:
        return response
    return MockResponse(
        status_code=status_code,
        _payload=dict(payload) if payload is not None else _default_mock_payload(),
        headers=dict(headers) if headers is not None else {"Content-Type": "application/json"},
        url=url,
        text=text,
    )


class _ResolvedAwaitable:
    """Zero-overhead iterator completing ``await`` immediately with a precomputed value."""

    __slots__ = ("_value",)

    def __init__(self, value: Any) -> None:
        self._value = value

    def __iter__(self) -> Self:
        return self

    def __next__(self) -> Any:
        raise StopIteration(self._value)


@dataclass(slots=True)
class MockResponse:
    """In-memory response object mimicking ``requests.Response`` and ``httpx2.Response``."""

    status_code: int = 200
    _payload: dict[str, Any] = field(default_factory=_default_mock_payload)
    headers: dict[str, str] = field(
        default_factory=lambda: {"Content-Type": "application/json"},
    )
    url: str = "https://api.mailgun.net/v3/mock"
    text: str = ""

    def json(self) -> dict[str, Any]:
        """Return a shallow copy of the synthetic JSON payload.

        Returns:
            dict[str, Any]: Synthetic Mailgun API response body.
        """
        return dict(self._payload)

    def raise_for_status(self) -> None:
        """Raise :class:`ApiError` when ``status_code >= 400``.

        Raises:
            ApiError: If the mock response represents an HTTP error status.
        """
        if self.status_code >= _HTTP_ERROR_THRESHOLD:
            msg = f"Mock HTTP {self.status_code} error for {self.url}"
            raise ApiError(msg)

    @property
    def ok(self) -> bool:
        """Whether ``status_code < 400`` (``requests.Response.ok`` parity)."""
        return self.status_code < _HTTP_ERROR_THRESHOLD

    @property
    def is_success(self) -> bool:
        """Whether ``200 <= status_code < 300`` (``httpx2.Response.is_success`` parity)."""
        return _HTTP_SUCCESS_MIN <= self.status_code < _HTTP_SUCCESS_MAX

    @property
    def content(self) -> bytes:
        """Raw UTF-8 response bytes mimicking ``Response.content``."""
        if self.text:
            return self.text.encode("utf-8")
        return json_dumps(self._payload).encode("utf-8")

    def __await__(self) -> Generator[Any, None, Self]:
        """Allow ``MockResponse`` instances to be ``await``ed transparently in async tests.

        Returns:
            Generator[Any, None, Self]: Awaitable iterator resolving to ``self``.
        """
        return cast("Generator[Any, None, Self]", _ResolvedAwaitable(self))


class _MockStreamIterator:
    """Dual sync/async iterator yielded by :meth:`MockEndpoint.stream`."""

    __slots__ = ("_index", "_items")

    def __init__(self, items: tuple[dict[str, Any], ...] = ()) -> None:
        self._items = items
        self._index = 0

    def __iter__(self) -> Self:
        return self

    def __next__(self) -> dict[str, Any]:
        if self._index >= len(self._items):
            raise StopIteration
        item = self._items[self._index]
        self._index += 1
        return item

    def __aiter__(self) -> Self:
        return self

    async def __anext__(self) -> dict[str, Any]:
        try:
            return next(self)
        except StopIteration as exc:
            raise StopAsyncIteration from exc


class _MockPingResult:
    """Boolean-like ping probe result supporting both sync truth checks and ``await``."""

    __slots__ = ("_ok",)

    def __init__(self, *, ok: bool) -> None:
        self._ok = ok

    def __bool__(self) -> bool:
        return self._ok

    def __eq__(self, other: object) -> bool:
        if isinstance(other, (bool, _MockPingResult)):
            return self._ok is bool(other)
        return NotImplemented

    def __hash__(self) -> int:
        return hash(self._ok)

    def __repr__(self) -> str:
        return repr(self._ok)

    def __await__(self) -> Generator[Any, None, bool]:
        return cast("Generator[Any, None, bool]", _ResolvedAwaitable(self._ok))


@dataclass(slots=True)
class MockEndpoint:
    """Recorded endpoint proxy returned by dynamic attribute access on :class:`MockMailgunClient`."""

    client: MockMailgunClient
    name: str

    def _next_response(self, method: str) -> MockResponse:
        if self.client.queued_responses:
            return self.client.queued_responses.pop(0)

        route_responses = self.client.route_responses
        if (self.name, method) in route_responses:
            return route_responses[self.name, method]
        if self.name in route_responses:
            return route_responses[self.name]

        status = self.client.default_status
        return MockResponse(
            status_code=status,
            _payload=_default_mock_payload(
                "Queued. Thank you." if status < _HTTP_ERROR_THRESHOLD else "Mock error"
            ),
            url=f"https://api.mailgun.net/v3/{self.name}",
        )

    def _record(
        self,
        method: str,
        *,
        domain: str | None = None,
        data: Any | None = None,
        filters: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
        files: Any | None = None,
        **kwargs: Any,
    ) -> MockResponse:
        extra_kwargs = dict(kwargs)
        resolved_headers = headers
        if resolved_headers is None and isinstance(extra_kwargs.get("headers"), Mapping):
            resolved_headers = extra_kwargs.pop("headers")

        recorded_data = (
            _safe_copy(dict(data))
            if isinstance(data, Mapping) and type(data) is not dict
            else _safe_copy(data)
        )
        record: dict[str, Any] = {
            "endpoint": self.name,
            "method": method,
            "domain": domain,
            "data": recorded_data,
            "filters": _safe_copy(dict(filters)) if filters is not None else None,
            "headers": dict(resolved_headers) if resolved_headers is not None else None,
            "files": files,
            "kwargs": _safe_copy(extra_kwargs),
        }
        with self.client._lock:  # ruff: ignore[private-member-access]
            self.client.sent_requests.append(record)
            return self._next_response(method)

    def get(
        self,
        filters: Mapping[str, Any] | None = None,
        domain: str | None = None,
        **kwargs: Any,
    ) -> MockResponse:
        """Record a mock GET request and return a synthetic response.

        Returns:
            MockResponse: In-memory mock HTTP response.
        """
        return self._record("GET", domain=domain, filters=filters, **kwargs)

    def create(
        self,
        data: Any | None = None,
        filters: Mapping[str, Any] | None = None,
        domain: str | None = None,
        headers: Mapping[str, str] | None = None,
        files: Any | None = None,
        **kwargs: Any,
    ) -> MockResponse:
        """Record a mock POST request and return a synthetic response.

        Returns:
            MockResponse: In-memory mock HTTP response.
        """
        return self._record(
            "POST",
            domain=domain,
            data=data,
            filters=filters,
            headers=headers,
            files=files,
            **kwargs,
        )

    def put(
        self,
        data: Any | None = None,
        filters: Mapping[str, Any] | None = None,
        domain: str | None = None,
        **kwargs: Any,
    ) -> MockResponse:
        """Record a mock PUT request and return a synthetic response.

        Returns:
            MockResponse: In-memory mock HTTP response.
        """
        return self._record("PUT", domain=domain, data=data, filters=filters, **kwargs)

    def patch(
        self,
        data: Any | None = None,
        filters: Mapping[str, Any] | None = None,
        domain: str | None = None,
        **kwargs: Any,
    ) -> MockResponse:
        """Record a mock PATCH request and return a synthetic response.

        Returns:
            MockResponse: In-memory mock HTTP response.
        """
        return self._record("PATCH", domain=domain, data=data, filters=filters, **kwargs)

    def update(
        self,
        data: Any | None = None,
        filters: Mapping[str, Any] | None = None,
        domain: str | None = None,
        **kwargs: Any,
    ) -> MockResponse:
        """Record a mock PUT update request and return a synthetic response.

        Returns:
            MockResponse: In-memory mock HTTP response.
        """
        return self._record("PUT", domain=domain, data=data, filters=filters, **kwargs)

    def delete(
        self,
        domain: str | None = None,
        **kwargs: Any,
    ) -> MockResponse:
        """Record a mock DELETE request and return a synthetic response.

        Returns:
            MockResponse: In-memory mock HTTP response.
        """
        data = kwargs.pop("data", None)
        filters = kwargs.pop("filters", None)
        headers = kwargs.pop("headers", None)
        return self._record(
            "DELETE",
            domain=domain,
            data=data,
            filters=filters,
            headers=headers,
            **kwargs,
        )

    def stream(
        self,
        filters: Mapping[str, Any] | None = None,
        domain: str | None = None,
        **kwargs: Any,
    ) -> _MockStreamIterator:
        """Record a paginated stream request and return a dual sync/async iterator.

        Returns:
            _MockStreamIterator: Iterator supporting both ``for`` and ``async for``.
        """
        response = self._record("GET", domain=domain, filters=filters, **kwargs)
        response.raise_for_status()
        payload = response.json()
        raw_items = payload.get("items") or []
        items = tuple(dict(item) for item in raw_items if isinstance(item, Mapping))
        return _MockStreamIterator(items)


@dataclass(slots=True)
class MockMailgunClient:
    """Drop-in in-memory Mailgun test double recording sent requests."""

    sent_requests: list[dict[str, Any]] = field(default_factory=list)
    default_status: int = 200
    queued_responses: list[MockResponse] = field(default_factory=list)
    route_responses: dict[str | tuple[str, str], MockResponse] = field(default_factory=dict)
    auth: tuple[str, str] | None = field(default=None, kw_only=True)
    api_url: str | None = field(default=None, kw_only=True)
    timeout: TimeoutType = field(default=None, kw_only=True)
    dry_run: bool = field(default=False, kw_only=True)
    retry_policy: Any | None = field(default=None, kw_only=True)
    ssl_context: Any | None = field(default=None, kw_only=True)
    client_kwargs: dict[str, Any] | None = field(default=None, kw_only=True)
    trust_env: bool = field(default=False, kw_only=True)
    user_agent: str | None = field(default=None, kw_only=True)
    warn_unclosed: bool = field(default=True, kw_only=True)
    config: Config = field(init=False, repr=False)
    _lock: threading.RLock = field(default_factory=threading.RLock, init=False, repr=False)

    def __post_init__(self) -> None:
        """Populate a real ``Config`` instance matching ``Client.config``."""
        self.config = Config(
            api_url=self.api_url,
            dry_run=self.dry_run,
            retry_policy=self.retry_policy,
            user_agent=self.user_agent,
        )

    def __deepcopy__(self, memo: dict[int, Any]) -> MockMailgunClient:
        """Return a thread-safe deep copy with a fresh re-entrant lock."""
        with self._lock:
            copied = MockMailgunClient(
                sent_requests=_safe_copy(self.sent_requests),
                default_status=self.default_status,
                queued_responses=copy.deepcopy(self.queued_responses, memo),
                route_responses=copy.deepcopy(self.route_responses, memo),
                auth=self.auth,
                api_url=self.api_url,
                timeout=copy.deepcopy(self.timeout, memo),
                dry_run=self.dry_run,
                retry_policy=copy.deepcopy(self.retry_policy, memo),
                ssl_context=_safe_copy(self.ssl_context),
                client_kwargs=_safe_copy(self.client_kwargs),
                trust_env=self.trust_env,
                user_agent=self.user_agent,
                warn_unclosed=self.warn_unclosed,
            )
            memo[id(self)] = copied
            return copied

    def enqueue_response(
        self,
        response: MockResponse | None = None,
        *,
        status_code: int = 200,
        payload: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        url: str = "https://api.mailgun.net/v3/mock",
        text: str = "",
    ) -> MockResponse:
        """Append a synthetic response to :attr:`queued_responses`.

        Returns:
            MockResponse: The queued mock response instance.
        """
        queued = _build_mock_response(
            response,
            status_code=status_code,
            payload=payload,
            headers=headers,
            url=url,
            text=text,
        )
        with self._lock:
            self.queued_responses.append(queued)
        return queued

    def set_route_response(
        self,
        endpoint: str,
        response: MockResponse | None = None,
        *,
        method: str | None = None,
        status_code: int = 200,
        payload: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        url: str = "https://api.mailgun.net/v3/mock",
        text: str = "",
    ) -> MockResponse:
        """Register a synthetic response for *endpoint* (and optional HTTP *method*).

        Returns:
            MockResponse: The registered mock response instance.
        """
        route_resp = _build_mock_response(
            response,
            status_code=status_code,
            payload=payload,
            headers=headers,
            url=url,
            text=text,
        )
        key: str | tuple[str, str] = (endpoint, method.upper()) if method is not None else endpoint
        with self._lock:
            self.route_responses[key] = route_resp
        return route_resp

    def calls_for(
        self,
        endpoint: str,
        *,
        method: str | None = None,
    ) -> list[dict[str, Any]]:
        """Return recorded requests matching *endpoint* and optional HTTP *method*."""
        target_method = method.upper() if method is not None else None
        with self._lock:
            return [
                req
                for req in self.sent_requests
                if req["endpoint"] == endpoint
                and (target_method is None or req["method"] == target_method)
            ]

    @property
    def last_request(self) -> dict[str, Any] | None:
        """Most recently recorded request, or ``None`` if empty."""
        with self._lock:
            return self.sent_requests[-1] if self.sent_requests else None

    def __getattr__(self, name: str) -> MockEndpoint:
        """Resolve an arbitrary Mailgun endpoint proxy without network I/O.

        Returns:
            MockEndpoint: Recorded endpoint test double bound to this client.

        Raises:
            AttributeError: If ``name`` is a private, dunder, or assertion typo attribute.
        """
        if name.startswith(("_", "assert_", "assret_")):
            msg = f"'{self.__class__.__name__}' object has no attribute '{name}'"
            raise AttributeError(msg)
        return MockEndpoint(client=self, name=name)

    def ping(self, timeout: TimeoutType = None) -> _MockPingResult:
        """Return synthetic reachability status usable synchronously or via ``await``.

        Returns:
            _MockPingResult: Truthy when ``default_status < 400``, awaitable to ``bool``.
        """
        _ = timeout
        return _MockPingResult(ok=self.default_status < _HTTP_ERROR_THRESHOLD)

    def __repr__(self) -> str:
        """OWASP Secrets Management: Redact credentials from mock client representation.

        Returns:
            A redacted string representation of the MockMailgunClient.
        """
        with self._lock:
            sent_count = len(self.sent_requests)
        return (
            f"<{self.__class__.__name__} api_url={self.config.api_url!r} "
            f"sent={sent_count}>"
        )

    def reset(self) -> None:
        """Clear recorded requests, queued responses, and route overrides."""
        with self._lock:
            self.sent_requests.clear()
            self.queued_responses.clear()
            self.route_responses.clear()

    def close(self) -> None:
        """Close the mock client cleanly (no-op)."""

    async def aclose(self) -> None:
        """Asynchronously close the mock client cleanly (no-op)."""

    def __enter__(self) -> Self:
        """Enter the synchronous context manager.

        Returns:
            Self: The active mock client instance.
        """
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        """Exit the synchronous context manager."""
        _ = (exc_type, exc_val, exc_tb)
        self.close()

    async def __aenter__(self) -> Self:
        """Enter the asynchronous context manager.

        Returns:
            Self: The active mock client instance.
        """
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        """Exit the asynchronous context manager."""
        _ = (exc_type, exc_val, exc_tb)
        await self.aclose()
