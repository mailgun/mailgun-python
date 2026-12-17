from __future__ import annotations

import contextlib
import itertools
import sys
import time
import warnings
from collections.abc import Mapping
from functools import lru_cache
from http import HTTPStatus
from typing import TYPE_CHECKING, Any, Final
from urllib.parse import parse_qs, urlparse

import requests  # pyright: ignore[reportMissingModuleSource]

from mailgun import routes
from mailgun._httpx_compat import httpx as httpx2
from mailgun._json import dumps as json_dumps
from mailgun.config import RetryPolicy
from mailgun.handlers.error_handler import ApiError, MailgunTimeoutError
from mailgun.logger import get_logger
from mailgun.security import SecureHTTPAdapter, SecurityGuard


if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Callable, Generator, Iterable

    import httpx2 as _httpx2_mod

    from mailgun.types import APIResponseType, AsyncAPIResponseType, TimeoutType


logger = get_logger(__name__)

_HTTP_ERROR_THRESHOLD: Final[int] = 400


def build_path_from_keys(keys: Iterable[str]) -> str:
    """Convert a sequence of endpoint keys into a URL path string.

    Args:
        keys: An iterable of string components for the URL path.

    Returns:
        A formatted path string starting with a slash, or an empty string if the iterable is empty.
    """
    if keys is None:
        return ""
    keys_seq = keys if isinstance(keys, (list, tuple)) else list(keys)
    if not keys_seq:
        return ""
    return "".join(
        f"/{SecurityGuard.sanitize_path_segment(str(k))}"
        for k in keys_seq
        if k is not None and str(k).strip()
    )


def _lazy_domains() -> Callable[..., str]:
    from mailgun.handlers.domains_handler import handle_domains

    return handle_domains


def _lazy_domainlist() -> Callable[..., str]:
    from mailgun.handlers.domains_handler import handle_domainlist

    return handle_domainlist


def _lazy_dkimkeys() -> Callable[..., str]:
    from mailgun.handlers.domains_handler import handle_dkimkeys

    return handle_dkimkeys


def _lazy_sending_queues() -> Callable[..., str]:
    from mailgun.handlers.domains_handler import handle_sending_queues

    return handle_sending_queues


def _lazy_mailboxes_credentials() -> Callable[..., str]:
    from mailgun.handlers.domains_handler import handle_mailboxes_credentials

    return handle_mailboxes_credentials


def _lazy_webhooks() -> Callable[..., str]:
    from mailgun.handlers.domains_handler import handle_webhooks

    return handle_webhooks


def _lazy_bounces() -> Callable[..., str]:
    from mailgun.handlers.suppressions_handler import handle_bounces

    return handle_bounces


def _lazy_unsubscribes() -> Callable[..., str]:
    from mailgun.handlers.suppressions_handler import handle_unsubscribes

    return handle_unsubscribes


def _lazy_whitelists() -> Callable[..., str]:
    from mailgun.handlers.suppressions_handler import handle_whitelists

    return handle_whitelists


def _lazy_complaints() -> Callable[..., str]:
    from mailgun.handlers.suppressions_handler import handle_complaints

    return handle_complaints


def _lazy_resend_message() -> Callable[..., str]:
    from mailgun.handlers.messages_handler import handle_resend_message

    return handle_resend_message


def _lazy_ips() -> Callable[..., str]:
    from mailgun.handlers.ips_handler import handle_ips

    return handle_ips


def _lazy_ippools() -> Callable[..., str]:
    from mailgun.handlers.ip_pools_handler import handle_ippools

    return handle_ippools


def _lazy_tags() -> Callable[..., str]:
    from mailgun.handlers.tags_handler import handle_tags

    return handle_tags


def _lazy_routes() -> Callable[..., str]:
    from mailgun.handlers.routes_handler import handle_routes

    return handle_routes


def _lazy_lists() -> Callable[..., str]:
    from mailgun.handlers.mailinglists_handler import handle_lists

    return handle_lists


def _lazy_templates() -> Callable[..., str]:
    from mailgun.handlers.templates_handler import handle_templates

    return handle_templates


def _lazy_address_validate() -> Callable[..., str]:
    from mailgun.handlers.email_validation_handler import handle_address_validate

    return handle_address_validate


def _lazy_inbox() -> Callable[..., str]:
    from mailgun.handlers.inbox_placement_handler import handle_inbox

    return handle_inbox


def _lazy_metrics() -> Callable[..., str]:
    from mailgun.handlers.metrics_handler import handle_metrics

    return handle_metrics


def _lazy_bounce_classification() -> Callable[..., str]:
    from mailgun.handlers.bounce_classification_handler import handle_bounce_classification

    return handle_bounce_classification


def _lazy_users() -> Callable[..., str]:
    from mailgun.handlers.users_handler import handle_users

    return handle_users


def _lazy_keys() -> Callable[..., str]:
    from mailgun.handlers.keys_handler import handle_keys

    return handle_keys


def _lazy_default() -> Callable[..., str]:
    from mailgun.handlers.default_handler import handle_default

    return handle_default


_HANDLER_LOADERS: Final[dict[str, Callable[[], Callable[..., str]]]] = {
    "domains": _lazy_domains,
    "dkim_authority": _lazy_domains,
    "dkim_selector": _lazy_domains,
    "web_prefix": _lazy_domains,
    "domainlist": _lazy_domainlist,
    "dkim": _lazy_dkimkeys,
    "sending_queues": _lazy_sending_queues,
    "mailboxes": _lazy_mailboxes_credentials,
    "webhooks": _lazy_webhooks,
    "bounces": _lazy_bounces,
    "unsubscribes": _lazy_unsubscribes,
    "whitelists": _lazy_whitelists,
    "complaints": _lazy_complaints,
    "resendmessage": _lazy_resend_message,
    "ips": _lazy_ips,
    "ip_pools": _lazy_ippools,
    "tags": _lazy_tags,
    "routes": _lazy_routes,
    "lists": _lazy_lists,
    "templates": _lazy_templates,
    "address": _lazy_address_validate,
    "addressvalidate": _lazy_address_validate,
    "address_bulk": _lazy_address_validate,
    "address_preview": _lazy_address_validate,
    "address_validate": _lazy_address_validate,
    "inbox": _lazy_inbox,
    "analytics": _lazy_metrics,
    "bounce-classification": _lazy_bounce_classification,
    "users": _lazy_users,
    "keys": _lazy_keys,
}


@lru_cache(maxsize=32)
def _load_handler(endpoint_key: str) -> Callable[..., str]:
    """Lazy load the API URL handler for a specific endpoint via static dispatch.

    Returns:
        Callable: The specific handler function for the requested endpoint.
    """
    loader = _HANDLER_LOADERS.get(endpoint_key, _lazy_default)
    return loader()


def __getattr__(name: str) -> Any:
    """Resolve deferred module attributes via PEP 562.

    Returns:
        The lazily imported ``asyncio`` module.

    Raises:
        AttributeError: If *name* is not a deferred module attribute.
    """
    if name == "asyncio":
        import asyncio

        globals()[name] = asyncio
        return asyncio
    msg = f"module {__name__!r} has no attribute {name!r}"
    raise AttributeError(msg)


class BaseEndpoint:
    """Base class for endpoints. Contains methods common for Endpoint and AsyncEndpoint."""

    __slots__ = ("_auth", "_timeout", "_url", "dry_run", "headers", "retry_policy")

    _TRANSIENT_STATUS_CODES: frozenset[int] = frozenset({429, 500, 502, 503, 504})
    _DRY_RUN_BODY: bytes = (
        b'{"message": "Dry run successful - request intercepted", "id": "<dry-run-mock-id>"}'
    )

    def __init__(
        self,
        url: dict[str, Any],
        headers: dict[str, str],
        auth: tuple[str, str] | None,
        timeout: TimeoutType = 60,
        *,
        dry_run: bool = False,
    ) -> None:
        """Initialize a new BaseEndpoint instance.

        Args:
            url: URL dictionary with pairs {"base": "keys"}.
            headers: Headers dictionary.
            auth: Authentication tuple or None.
            timeout: Base request timeout.
            dry_run: Execution sandbox flag to prevent I/O.
        """
        self._url = url
        self.headers = headers
        self._auth = auth
        self._timeout = timeout
        self.dry_run = dry_run
        self.retry_policy: RetryPolicy | None = None

    @staticmethod
    def _warn_if_deprecated(method: str, target_url: str) -> None:
        """Check the formulated URL against the registry of deprecated endpoints.

        Issues both a standard Python DeprecationWarning and an SDK logger warning.

        Args:
            method: Requested HTTP method.
            target_url: Formulated destination URL.
        """
        path = urlparse(target_url).path

        # Iterate over the dynamically compiled, cached regexes
        for pattern, msg in routes.get_deprecated_regexes().items():
            if pattern.search(path):
                warning_message = f"DEPRECATED API CALL ({method.upper()} {path}): {msg}"
                warnings.warn(warning_message, DeprecationWarning, stacklevel=3)
                logger.warning(warning_message)
                break

    @staticmethod
    def _iter_file_streams(files: Any) -> list[Any]:
        """Extract file-like stream objects from ``files`` list/tuple/dict payloads.

        Returns:
            list[Any]: Extracted stream objects (excluding raw bytes/str payloads).
        """
        if not files:
            return []
        entries = (
            list(files.values())
            if isinstance(files, dict)
            else (
                [
                    item[1] if isinstance(item, (tuple, list)) and len(item) >= 2 else item  # noqa: PLR2004
                    for item in files
                ]
                if isinstance(files, (list, tuple))
                else [files]
            )
        )
        streams: list[Any] = []
        for entry in entries:
            obj = (
                entry[1]
                if isinstance(entry, (tuple, list)) and len(entry) >= 2  # noqa: PLR2004
                else entry
            )
            if obj is not None and not isinstance(obj, (bytes, bytearray, str)):
                streams.append(obj)
        return streams

    @classmethod
    def _snapshot_stream_offsets(cls, files: Any) -> list[tuple[Any, int]]:
        """Record ``(stream_obj, offset)`` for seekable file-like objects in ``files``.

        Returns:
            list[tuple[Any, int]]: Snapshotted ``(stream_obj, offset)`` pairs.
        """
        snapshots: list[tuple[Any, int]] = []
        for stream_obj in cls._iter_file_streams(files):
            if hasattr(stream_obj, "close") and hasattr(stream_obj, "chunk_size"):
                offset = stream_obj.tell() if hasattr(stream_obj, "tell") else 0
                snapshots.append((stream_obj, int(offset) if offset is not None else 0))
                continue
            seekable_fn = getattr(stream_obj, "seekable", None)
            if callable(seekable_fn) and not seekable_fn():
                continue
            tell_fn: Any = getattr(stream_obj, "tell", None)
            seek_fn: Any = getattr(stream_obj, "seek", None)
            if callable(tell_fn) and callable(seek_fn):
                try:
                    pos: Any = tell_fn()
                    if pos is not None:
                        snapshots.append((stream_obj, int(pos)))
                except (OSError, ValueError):
                    continue
        return snapshots

    @classmethod
    def _has_unseekable_stream(cls, files: Any) -> bool:
        """Return True if ``files`` contains a readable stream that cannot be rewound."""
        for stream_obj in cls._iter_file_streams(files):
            if hasattr(stream_obj, "close") and hasattr(stream_obj, "chunk_size"):
                continue
            if not hasattr(stream_obj, "read"):
                continue
            seekable_fn = getattr(stream_obj, "seekable", None)
            if callable(seekable_fn) and not seekable_fn():
                return True
            if not (
                callable(getattr(stream_obj, "seek", None))
                and callable(getattr(stream_obj, "tell", None))
            ):
                return True
        return False

    @staticmethod
    def _rewind_streams(snapshots: list[tuple[Any, int]]) -> None:
        """Rewind snapshotted file streams back to their recorded offsets."""
        for stream_obj, offset in snapshots:
            if hasattr(stream_obj, "close") and hasattr(stream_obj, "chunk_size"):
                stream_obj.close()
                if offset and hasattr(stream_obj, "seek"):
                    stream_obj.seek(offset)
                elif hasattr(stream_obj, "_eof"):
                    stream_obj._eof = False  # ruff: ignore[private-member-access]
            elif hasattr(stream_obj, "seek"):
                stream_obj.seek(offset)

    @staticmethod
    def _prepare_payload(
        data: Any | None,
        files: Any | None,
        headers: dict[str, str],
    ) -> tuple[Any | None, dict[str, str]]:
        """Prepares headers and minifies JSON payloads or handles multipart files safely.

        Args:
            data: Payload data (form data or JSON).
            files: Files to upload.
            headers: Request headers.

        Returns:
            A tuple containing the prepared data and working headers.
        """
        working_headers = dict(headers)
        if bool(files) and working_headers:
            working_headers = {
                k: v for k, v in working_headers.items() if k.lower() != "content-type"
            }

        is_json_request = any(
            k.lower() == "content-type" and "application/json" in str(v).lower()
            for k, v in working_headers.items()
        )

        if is_json_request and data is not None and not isinstance(data, (str, bytes)):
            data = json_dumps(data, default=str)

        return data, working_headers

    @staticmethod
    def _handle_api_error(e: Exception, method: str, target_url: str) -> None:
        """Encapsulates low-level transport exceptions into custom SDK errors.

        Args:
            e: The caught exception.
            method: The HTTP method.
            target_url: The target URL.

        Raises:
            MailgunTimeoutError: If the request times out.
            ApiError: If network routing fails or the API request fails.
        """
        timeout_errors: tuple[type[BaseException], ...] = (
            (requests.Timeout, httpx2.TimeoutException)
            if httpx2 is not None
            else (requests.Timeout,)
        )
        network_errors: tuple[type[BaseException], ...] = (
            (requests.ConnectionError, httpx2.ConnectError, httpx2.NetworkError)
            if httpx2 is not None
            else (requests.ConnectionError,)
        )
        if isinstance(e, timeout_errors):
            msg = f"Request timed out for {method.upper()} {target_url}"
            raise MailgunTimeoutError(msg) from e
        if isinstance(e, ApiError):
            raise e
        if isinstance(e, network_errors):
            msg = f"Network routing failed for {method.upper()} {target_url}: {e}"
            raise ApiError(msg) from e
        msg = f"API request failed for {method.upper()} {target_url}: {e}"
        raise ApiError(msg) from e

    def __repr__(self) -> str:
        """DX: Show the actual resolved target route instead of memory address.

        Returns:
            A string representation of the Endpoint and its target route.
        """
        route_path = "/".join(self._url.get("keys", ["unknown"]))
        return f"<{self.__class__.__name__} target='/{route_path}'>"

    @staticmethod
    def build_url(
        url: dict[str, Any],
        domain: str | None = None,
        method: str | None = None,
        **kwargs: Any,
    ) -> str:
        """Build the final request URL using predefined handlers.

        Note: Some URLs are built in the Config class as they cannot be generated dynamically.

        Args:
            url: Incoming URL structure containing base and keys.
            domain: Target domain name.
            method: Requested HTTP method.
            **kwargs: Additional arguments required by specific handlers.

        Returns:
            The fully constructed target URL.

        Raises:
            ApiError: If the domain is required but missing.
        """
        keys = url.get("keys", [])
        endpoint_key = keys[0] if keys else ""

        if not domain and endpoint_key == "messages":
            raise ApiError("Domain is required")

        # Load the handler function dynamically via the cached lazy loader
        handler = _load_handler(endpoint_key)

        return handler(url, domain, method, **kwargs)

    def _merge_headers(self, kwargs: dict[str, Any]) -> dict[str, str]:
        """Safely extract and merge custom headers from kwargs case-insensitively.

        Returns:
            A dictionary containing the safely merged headers.
        """
        custom_headers = kwargs.pop("headers", {})
        extra = custom_headers.items() if isinstance(custom_headers, Mapping) else ()
        # CWE-400 / Crash Prevention: Enforce string keys and values to
        # prevent HTTP protocol serialization crashes in requests/httpx2.
        by_lower = {
            str(k).lower(): (str(k), str(v))
            for k, v in itertools.chain(self.headers.items(), extra)
        }
        return dict(by_lower.values())

    def _prepare_verb_headers(
        self,
        kwargs: dict[str, Any],
        headers: Any = None,
    ) -> dict[str, str]:
        """Apply optional explicit headers into kwargs and merge case-insensitively.

        Returns:
            A dictionary containing the safely merged headers.
        """
        if headers is not None:
            kwargs["headers"] = headers
        return self._merge_headers(kwargs)

    def _prepare_request(
        self,
        method: str,
        url: dict[str, Any],
        domain: str | None,
        timeout: TimeoutType,
        headers: dict[str, str],
        kwargs: dict[str, Any],
        *,
        data: Any | None = None,
        filters: Mapping[str, str | Any] | None = None,
    ) -> tuple[str, str, str, TimeoutType, dict[str, str], dict[str, Any]]:
        """Security and routing preparation logic.

        Args:
            method: The requested HTTP method.
            url: Incoming URL structure containing base and keys.
            domain: Target domain name to sanitize.
            timeout: Request timeout duration.
            headers: Headers dictionary.
            kwargs: Additional keyword arguments.

        Returns:
            A tuple containing safe_method, target_url, safe_url_for_log, safe_timeout, safe_headers, and safe_kwargs.
        """
        safe_method = SecurityGuard.sanitize_http_method(method)
        safe_kwargs = SecurityGuard.filter_safe_kwargs(kwargs)
        safe_headers = SecurityGuard.sanitize_headers(headers) or {}
        target_domain = SecurityGuard.sanitize_domain(domain)
        target_domain_normalized = SecurityGuard.normalize_domain(target_domain)

        actual_timeout = timeout if timeout is not None else self._timeout
        safe_timeout = SecurityGuard.sanitize_timeout(actual_timeout)

        url_kwargs = dict(kwargs)
        if data is not None and "data" not in url_kwargs:
            url_kwargs["data"] = data
        if filters is not None and "filters" not in url_kwargs:
            url_kwargs["filters"] = filters

        target_url = self.build_url(
            url,
            domain=target_domain_normalized,
            method=safe_method,
            **url_kwargs,
        )
        self._warn_if_deprecated(safe_method, target_url)

        # PEP 578 and protection against Log Forging (CWE-117)
        safe_url_for_log = SecurityGuard.sanitize_log_trace(target_url)

        return safe_method, target_url, safe_url_for_log, safe_timeout, safe_headers, safe_kwargs

    def _prepare_api_call(
        self,
        method: str,
        url: dict[str, Any],
        domain: str | None,
        timeout: TimeoutType,
        headers: dict[str, str],
        kwargs: dict[str, Any],
        *,
        data: Any | None = None,
        filters: Mapping[str, str | Any] | None = None,
        files: Any | None = None,
    ) -> tuple[str, str, str, TimeoutType, dict[str, str], dict[str, Any], Any]:
        """Run shared pre-flight request validation and payload preparation.

        Returns:
            Tuple of ``(safe_method, target_url, safe_url_for_log, safe_timeout, safe_headers, safe_kwargs, data)``.
        """
        safe_method, target_url, safe_url_for_log, safe_timeout, safe_headers, safe_kwargs = (
            self._prepare_request(
                method,
                url,
                domain,
                timeout,
                headers,
                kwargs,
                data=data,
                filters=filters,
            )
        )
        SecurityGuard.validate_no_control_characters(target_url, context="Endpoint URL")
        prepared_data, safe_headers = self._prepare_payload(data, files, safe_headers)
        return (
            safe_method,
            target_url,
            safe_url_for_log,
            safe_timeout,
            safe_headers,
            safe_kwargs,
            prepared_data,
        )

    @staticmethod
    def _cast_query_param(orig_ref: Any, raw_values: list[str]) -> Any:
        """Cast query string values to match the original filter parameter type.

        Args:
            orig_ref: Reference value indicating the intended target type.
            raw_values: List of string values extracted from the URL query string.

        Returns:
            The parsed value cast to bool, int, float, list, tuple, set, or str.
        """
        parsed_str = raw_values[0] if len(raw_values) == 1 else raw_values

        if isinstance(orig_ref, bool):
            return str(raw_values[0]).lower() in {"true", "1", "yes"}
        if isinstance(orig_ref, int):
            return int(raw_values[0])
        if isinstance(orig_ref, float):
            return float(raw_values[0])
        if isinstance(orig_ref, list):
            return raw_values
        if isinstance(orig_ref, tuple):
            return tuple(raw_values)
        if isinstance(orig_ref, set):
            return set(raw_values)
        return parsed_str

    @staticmethod
    def _extract_paginated_page(
        response: Any,
        prev_url: str | None,
    ) -> tuple[list[Any], str | None]:
        """Parse a paginated response page and extract items and next cursor URL.

        Returns:
            Tuple of ``(items, next_url_if_more)``.

        Raises:
            ApiError: If the response body is not valid JSON.
        """
        try:
            data = response.json()
        except ValueError as exc:
            msg = f"Invalid JSON in paginated response: {exc}"
            raise ApiError(msg) from exc
        if not isinstance(data, dict):
            return [], None

        items: list[Any] = data.get("items") or []
        paging_dict = data.get("paging") or {}
        next_url = paging_dict.get("next")
        current_url = getattr(response, "url", None)
        if (
            not next_url
            or not items
            or next_url == prev_url
            or (current_url is not None and str(next_url) == str(current_url))
        ):
            return items, None
        return items, str(next_url)

    @staticmethod
    def _compute_retry_delay(
        policy: RetryPolicy,
        status_code: int,
        response: Any,
        attempt: int,
    ) -> float:
        """Compute retry delay respecting Retry-After on HTTP 429 and 503 responses.

        Returns:
            float: Delay duration in seconds before the next retry attempt.
        """
        delay = policy.calculate_delay(attempt)
        if (
            status_code in {HTTPStatus.TOO_MANY_REQUESTS, HTTPStatus.SERVICE_UNAVAILABLE}
            and policy.respect_retry_after
        ):
            headers = getattr(response, "headers", None)
            retry_after = headers.get("Retry-After") if headers is not None else None
            parsed = policy.parse_retry_after(retry_after)
            if parsed is not None:
                return parsed
        return delay

    @staticmethod
    def _log_response_status(
        status_code: Any,
        safe_method: str,
        safe_url_for_log: str,
        *,
        is_async: bool = False,
    ) -> None:
        """Emit structured debug/error logs for completed API responses."""
        if isinstance(status_code, int) and status_code >= _HTTP_ERROR_THRESHOLD:
            msg = "API Async Error %s | %s %s" if is_async else "API Error %s | %s %s"
            logger.error(msg, status_code, safe_method.upper(), safe_url_for_log)
        else:
            msg = "API Async Success %s | %s %s" if is_async else "API Success %s | %s %s"
            logger.debug(msg, status_code, safe_method.upper(), safe_url_for_log)

    @classmethod
    def _dry_run_payload(
        cls,
        safe_method: str,
        safe_url_for_log: str,
        *,
        is_async: bool = False,
    ) -> bytes:
        """Log dry-run interception and return the deterministic mock JSON payload.

        Returns:
            Serialized dry-run mock response body bytes.
        """
        mode = "async" if is_async else "sync"
        logger.info(
            "DRY RUN: Intercepting %s %s request to %s",
            mode,
            safe_method.upper(),
            safe_url_for_log,
        )
        return cls._DRY_RUN_BODY

    @staticmethod
    def _log_retry_warning(
        reason: Any,
        delay: float,
        attempt: int,
        max_retries: int,
        safe_url_for_log: str,
        *,
        is_transient_http: bool = False,
        is_async: bool = False,
    ) -> None:
        """Emit consistent retry warning logs for transient HTTP and network failures."""
        if is_transient_http:
            template = (
                "API Async Transient Error %s | Retrying in %.2fs (Attempt %d/%d) | URL: %s"
                if is_async
                else "API Transient Error %s | Retrying in %.2fs (Attempt %d/%d) | URL: %s"
            )
            logger.warning(template, reason, delay, attempt + 1, max_retries, safe_url_for_log)
        elif is_async:
            logger.warning(
                "Async Network Error: %s | Retrying in %.2fs (Attempt %d/%d) | URL: %s",
                reason,
                delay,
                attempt + 1,
                max_retries,
                safe_url_for_log,
            )
        else:
            logger.warning(
                "Network Error: %s | Retrying in %.2fs | URL: %s",
                reason,
                delay,
                safe_url_for_log,
            )

    @staticmethod
    def _log_terminal_transport_error(
        exc: BaseException,
        safe_method: str,
        safe_url_for_log: str,
    ) -> None:
        """Log unrecoverable timeout, connection, or API transport exceptions."""
        upper = safe_method.upper()
        timeout_types: tuple[type[BaseException], ...] = (
            (requests.Timeout, httpx2.TimeoutException)
            if httpx2 is not None
            else (requests.Timeout,)
        )
        network_types: tuple[type[BaseException], ...] = (
            (requests.ConnectionError, httpx2.ConnectError, httpx2.NetworkError)
            if httpx2 is not None
            else (requests.ConnectionError,)
        )
        if isinstance(exc, timeout_types):
            logger.exception("Request timed out for %s %s", upper, safe_url_for_log)  # ruff: ignore[LOG004]
        elif isinstance(exc, network_types):
            logger.critical("Network routing failed for %s %s: %s", upper, safe_url_for_log, exc)
        else:
            logger.exception("API request failed for %s %s", upper, safe_url_for_log)  # ruff: ignore[LOG004]

    @staticmethod
    def _raise_stream_http_error(exc: BaseException, response: Any = None) -> None:
        """Convert a stream response HTTP error into a sanitized ApiError.

        Raises:
            ApiError: Always raised with sanitized status and URL metadata.
        """
        resp = getattr(exc, "response", None)
        if resp is None:
            resp = response
        status = getattr(resp, "status_code", "unknown")
        raw_url = getattr(resp, "url", None)
        safe_url = SecurityGuard.sanitize_log_trace(str(raw_url)) if raw_url else "unknown"
        msg = f"HTTP {status} on GET {safe_url}"
        raise ApiError(msg) from exc

    @classmethod
    def _advance_pagination_filters(
        cls,
        next_url: str,
        initial_filters: dict[str, Any],
        current_filters: dict[str, Any],
    ) -> None:
        """Update pagination query filters in-place from Mailgun's ``paging.next`` URL."""
        query_params = parse_qs(urlparse(next_url).query)
        for k, v in query_params.items():
            if not v:
                continue
            orig_ref = initial_filters.get(k, current_filters.get(k))
            if orig_ref is not None:
                current_filters[k] = cls._cast_query_param(orig_ref, v)
            else:
                current_filters[k] = v[0] if len(v) == 1 else v


class Endpoint(BaseEndpoint):
    """Generate synchronous requests and return responses."""

    __slots__ = ("_session",)

    def __init__(
        self,
        url: dict[str, Any],
        headers: dict[str, str],
        auth: tuple[str, str] | None = None,
        session: requests.Session | None = None,
        timeout: TimeoutType = 60,
        *,
        dry_run: bool = False,
    ) -> None:
        """Initialize a new Endpoint instance for synchronous API interaction.

        Args:
            url: URL dictionary with pairs {"base": "keys"}.
            headers: Headers dictionary.
            auth: requests auth tuple or None.
            session: Optional pre-configured requests.Session instance.
            timeout: Base request timeout.
            dry_run: Execution sandbox flag.
        """
        super().__init__(url, headers, auth, timeout=timeout, dry_run=dry_run)
        if session is not None:
            self._session = session
        else:
            standalone_session = requests.Session()
            standalone_session.trust_env = False
            adapter = SecureHTTPAdapter()
            standalone_session.mount("https://", adapter)
            standalone_session.mount("http://", adapter)
            self._session = standalone_session

    def api_call(  # noqa: PLR0914, PLR0915
        self,
        auth: tuple[str, str] | None,
        method: str,
        url: dict[str, Any],
        headers: dict[str, str],
        data: Any | None = None,
        filters: Mapping[str, str | Any] | None = None,
        timeout: TimeoutType = None,
        files: Any | None = None,
        domain: str | None = None,
        **kwargs: Any,
    ) -> APIResponseType:  # noqa: PLR0914, PLR0915 - Core request loop contains complex retry/sandbox logic
        """Execute the HTTP request to the Mailgun API.

        Args:
            auth: Authentication tuple.
            method: The HTTP method to use (e.g., 'GET', 'POST', 'PUT', 'DELETE').
            url: The final formulated endpoint URL dictionary.
            headers: Request headers.
            data: Payload data (form data or JSON).
            filters: Query parameters.
            timeout: Request timeout duration in seconds.
            files: Files to upload.
            domain: Target domain name.
            **kwargs: Additional parameters to be passed to the underlying HTTP client.

        Returns:
            The HTTP response object from the server.
        """
        (
            safe_method,
            target_url,
            safe_url_for_log,
            safe_timeout,
            safe_headers,
            safe_kwargs,
            data,
        ) = self._prepare_api_call(
            method,
            url,
            domain,
            timeout,
            headers,
            kwargs,
            data=data,
            filters=filters,
            files=files,
        )

        # --- DRY RUN INTERCEPTOR (SYNC) ---
        if self.dry_run:
            mock_resp = requests.Response()
            mock_resp.status_code = HTTPStatus.OK
            mock_resp._content = self._dry_run_payload(safe_method, safe_url_for_log)  # ruff: ignore[private-member-access]
            mock_resp.encoding = "utf-8"
            mock_resp.url = target_url
            return mock_resp

        req_method = getattr(self._session, safe_method.lower())
        policy = self.retry_policy or RetryPolicy()
        max_attempts = policy.max_retries + 1

        sys.audit("mailgun.api.request", safe_method.upper(), safe_url_for_log)
        logger.debug("Sending Request: %s %s", safe_method.upper(), safe_url_for_log)

        stream_snapshots = self._snapshot_stream_offsets(files)
        has_unseekable_stream = self._has_unseekable_stream(files)
        response = None

        for attempt in range(max_attempts):
            if attempt > 0:
                self._rewind_streams(stream_snapshots)
            try:
                response = req_method(
                    target_url,
                    data=data,
                    params=filters,
                    headers=safe_headers,
                    auth=auth,
                    timeout=safe_timeout,
                    files=files,
                    verify=True,
                    stream=False,
                    allow_redirects=False,
                    **safe_kwargs,
                )

                status_code = response.status_code
                is_transient_error = status_code in self._TRANSIENT_STATUS_CODES

                if is_transient_error and attempt < max_attempts - 1 and not has_unseekable_stream:
                    delay = self._compute_retry_delay(policy, status_code, response, attempt)
                    if hasattr(response, "close"):
                        with contextlib.suppress(Exception):
                            response.close()

                    self._log_retry_warning(
                        status_code,
                        delay,
                        attempt,
                        policy.max_retries,
                        safe_url_for_log,
                        is_transient_http=True,
                    )
                    time.sleep(delay)
                    continue

                self._log_response_status(
                    status_code, safe_method, safe_url_for_log, is_async=False
                )
                break

            except requests.RequestException as e:
                # Client-side configuration and validation errors are unrecoverable; do not retry
                if isinstance(
                    e,
                    (
                        requests.exceptions.InvalidURL,
                        requests.exceptions.InvalidHeader,
                        requests.exceptions.InvalidSchema,
                        requests.exceptions.MissingSchema,
                    ),
                ):
                    self._handle_api_error(e, safe_method, target_url)

                if attempt < max_attempts - 1 and not has_unseekable_stream:
                    delay = policy.calculate_delay(attempt)
                    self._log_retry_warning(e, delay, attempt, policy.max_retries, safe_url_for_log)
                    time.sleep(delay)
                    continue

                self._log_terminal_transport_error(e, safe_method, safe_url_for_log)
                self._handle_api_error(e, safe_method, target_url)

        return response

    def get(
        self,
        filters: Mapping[str, str | Any] | None = None,
        domain: str | None = None,
        **kwargs: Any,
    ) -> APIResponseType:
        """Send a GET request to retrieve resources.

        Args:
            filters: Query parameters to include in the request.
            domain: Target domain name.
            **kwargs: Additional arguments to pass to the HTTP client.

        Returns:
            The HTTP response object.
        """
        merged_headers = self._prepare_verb_headers(kwargs)
        return self.api_call(
            self._auth,
            "get",
            self._url,
            domain=domain,
            headers=merged_headers,
            filters=filters,
            **kwargs,
        )

    def create(
        self,
        data: Any | None = None,
        filters: Mapping[str, str | Any] | None = None,
        domain: str | None = None,
        headers: Any = None,
        files: Any | None = None,
        **kwargs: Any,
    ) -> APIResponseType:
        """Send a POST request to create a new resource or execute an action.

        Args:
            data: Payload data (form data or JSON) to include in the request.
            filters: Query parameters to include in the request.
            domain: Target domain name.
            headers: Additional headers to merge with the default headers.
            files: Files to upload in the request.
            **kwargs: Additional arguments to pass to the HTTP client.

        Returns:
            The HTTP response object.
        """
        merged_headers = self._prepare_verb_headers(kwargs, headers)

        return self.api_call(
            self._auth,
            "post",
            self._url,
            files=files,
            domain=domain,
            headers=merged_headers,
            data=data,
            filters=filters,
            **kwargs,
        )

    def put(
        self,
        data: Any | None = None,
        filters: Mapping[str, str | Any] | None = None,
        domain: str | None = None,
        **kwargs: Any,
    ) -> APIResponseType:
        """Send a PUT request to update or replace a resource.

        Args:
            data: Payload data to include in the request.
            filters: Query parameters to include in the request.
            domain: Target domain name.
            **kwargs: Additional arguments to pass to the HTTP client.

        Returns:
            The HTTP response object.
        """
        merged_headers = self._prepare_verb_headers(kwargs)
        return self.api_call(
            self._auth,
            "put",
            self._url,
            domain=domain,
            headers=merged_headers,
            data=data,
            filters=filters,
            **kwargs,
        )

    def patch(
        self,
        data: Any | None = None,
        filters: Mapping[str, str | Any] | None = None,
        domain: str | None = None,
        **kwargs: Any,
    ) -> APIResponseType:
        """Send a PATCH request to partially update a resource.

        Args:
            data: Payload data to include in the request.
            filters: Query parameters to include in the request.
            **kwargs: Additional arguments to pass to the HTTP client.

        Returns:
            The HTTP response object.
        """
        merged_headers = self._prepare_verb_headers(kwargs)
        return self.api_call(
            self._auth,
            "patch",
            self._url,
            domain=domain,
            data=data,
            headers=merged_headers,
            filters=filters,
            **kwargs,
        )

    def update(
        self,
        data: Any | None = None,
        filters: Mapping[str, str | Any] | None = None,
        domain: str | None = None,
        **kwargs: Any,
    ) -> APIResponseType:
        """Send a PUT request specifically structured for updating resources with dynamic headers.

        Args:
            data: Payload data (form data or JSON).
            filters: Query parameters to include in the request.
            **kwargs: Additional arguments, including custom 'headers', to pass to the HTTP client.

        Returns:
            The HTTP response object.
        """
        return self.put(data=data, filters=filters, domain=domain, **kwargs)

    def delete(self, domain: str | None = None, **kwargs: Any) -> APIResponseType:
        """Send a DELETE request to remove a resource.

        Args:
            domain: Target domain name.
            **kwargs: Additional arguments to pass to the HTTP client.

        Returns:
            The HTTP response object.
        """
        merged_headers = self._prepare_verb_headers(kwargs)
        return self.api_call(
            self._auth,
            "delete",
            self._url,
            headers=merged_headers,
            domain=domain,
            **kwargs,
        )

    def stream(
        self,
        filters: Mapping[str, str | Any] | None = None,
        domain: str | None = None,
        **kwargs: Any,
    ) -> Generator[dict[str, Any]]:
        """Lazy pagination: yield records one by one without loading all into memory.

        Automatically traverses the 'paging' links returned by the Mailgun API.

        Yields:
            Individual records from the paginated API response.

        Raises:
            ApiError: If the server returns a 4xx or 5xx status code or a network error occurs.
        """  # ruff: ignore[DOC502]
        initial_filters = dict(filters) if filters else {}
        current_filters = initial_filters.copy()
        prev_url: str | None = None

        while True:
            # Pass a copy of the dictionary so the mock (and the underlying request layer)
            # receives a frozen snapshot of the state for this specific loop iteration.
            response = self.get(filters=current_filters.copy(), domain=domain, **kwargs)

            if hasattr(response, "raise_for_status"):
                try:
                    response.raise_for_status()
                except requests.HTTPError as exc:
                    self._raise_stream_http_error(exc, response)

            items, next_url = self._extract_paginated_page(response, prev_url)
            if not items and next_url is None:
                break

            # Yield items one by one (Lazy Evaluation)
            yield from items

            if next_url is None:
                break
            prev_url = next_url

            # Mailgun returns a full URL. Parse it to extract just the new pagination parameters
            # (like 'page' or 'url') so the next self.get() call works correctly.
            self._advance_pagination_filters(next_url, initial_filters, current_filters)


# ==============================================================================
# 6. ASYNCHRONOUS IMPLEMENTATION
# ==============================================================================


class AsyncEndpoint(BaseEndpoint):
    """Generate async requests and return responses using httpx2."""

    __slots__ = ("_client",)

    def __init__(
        self,
        url: dict[str, Any],
        headers: dict[str, str],
        auth: tuple[str, str] | None,
        client: _httpx2_mod.AsyncClient | None = None,
        timeout: TimeoutType = 60,
        *,
        dry_run: bool = False,
    ) -> None:
        """Initialize a new AsyncEndpoint instance for asynchronous API interaction.

        Args:
            url: URL dictionary with pairs {"base": "keys"}.
            headers: Headers dictionary.
            auth: httpx auth tuple or None.
            client: Optional httpx2.AsyncClient instance to reuse.
            timeout: Base request timeout.
            dry_run: Execution sandbox flag.

        Raises:
            ImportError: If the optional ``httpx2`` dependency is not installed.
        """
        if httpx2 is None:
            msg = "AsyncEndpoint requires the 'async' extra. Install it with: pip install 'mailgun[async]'"
            raise ImportError(msg)
        super().__init__(url, headers, auth, timeout=timeout, dry_run=dry_run)
        self._client = client

    async def api_call(  # noqa: PLR0912, PLR0914, PLR0915
        self,
        auth: tuple[str, str] | None,
        method: str,
        url: dict[str, Any],
        headers: dict[str, str],
        data: Any | None = None,
        filters: Mapping[str, str | Any] | None = None,
        timeout: TimeoutType = None,  # ruff: ignore[async-function-with-timeout]
        files: Any | None = None,
        domain: str | None = None,
        **kwargs: Any,
    ) -> AsyncAPIResponseType:  # noqa: PLR0912, PLR0914, PLR0915
        """Execute the asynchronous HTTP request to the Mailgun API.

        Args:
            auth: Authentication tuple.
            method: The HTTP method to use (e.g., 'GET', 'POST', 'PUT', 'DELETE').
            url: The final formulated endpoint URL dictionary.
            headers: Request headers.
            data: Payload data (form data or JSON).
            filters: Query parameters.
            timeout: Request timeout duration in seconds.
            files: Files to upload.
            domain: Target domain name.
            **kwargs: Additional parameters to be passed to the underlying HTTP client.

        Returns:
            The HTTP response object from the server.
        """
        (
            safe_method,
            target_url,
            safe_url_for_log,
            safe_timeout,
            safe_headers,
            safe_kwargs,
            data,
        ) = self._prepare_api_call(
            method,
            url,
            domain,
            timeout,
            headers,
            kwargs,
            data=data,
            filters=filters,
            files=files,
        )

        # --- DRY RUN INTERCEPTOR (ASYNC) ---
        if self.dry_run:
            mock_request = httpx2.Request(safe_method.upper(), target_url)
            return httpx2.Response(
                HTTPStatus.OK,
                request=mock_request,
                content=self._dry_run_payload(safe_method, safe_url_for_log, is_async=True),
            )

        if isinstance(safe_timeout, tuple) and len(safe_timeout) == 2:  # ruff: ignore[magic-value-comparison]
            safe_timeout = httpx2.Timeout(safe_timeout[1], connect=safe_timeout[0])

        safe_kwargs.pop("proxies", None)
        safe_kwargs.pop("cert", None)

        request_kwargs: dict[str, Any] = {
            "method": safe_method.upper(),
            "url": target_url,
            "params": filters,
            "headers": safe_headers,
            "auth": auth,
            "timeout": safe_timeout,
            "follow_redirects": False,
        }

        # Safe kwargs passthrough (e.g., allow_redirects)
        request_kwargs.update(safe_kwargs)

        if data is not None:
            if isinstance(data, (str, bytes)):
                request_kwargs["content"] = data
            else:
                request_kwargs["data"] = data

        if files is not None:
            request_kwargs["files"] = files

        policy = self.retry_policy or RetryPolicy()
        max_attempts = policy.max_retries + 1

        sys.audit("mailgun.api.request", safe_method.upper(), safe_url_for_log)
        logger.debug("Sending Async Request: %s %s", safe_method.upper(), safe_url_for_log)

        stream_snapshots = self._snapshot_stream_offsets(files)
        has_unseekable_stream = self._has_unseekable_stream(files)
        response = None

        import asyncio

        for attempt in range(max_attempts):
            if attempt > 0:
                self._rewind_streams(stream_snapshots)
            try:
                if self._client is not None:
                    response = await self._client.request(**request_kwargs)
                else:
                    tls_ctx = SecurityGuard.create_tls_context()
                    async with httpx2.AsyncClient(verify=tls_ctx, trust_env=False) as temp_client:
                        response = await temp_client.request(**request_kwargs)

                status_code = response.status_code
                is_transient_error = status_code in self._TRANSIENT_STATUS_CODES

                if is_transient_error and attempt < max_attempts - 1 and not has_unseekable_stream:
                    delay = self._compute_retry_delay(policy, status_code, response, attempt)
                    if hasattr(response, "aclose"):
                        with contextlib.suppress(Exception):
                            await response.aclose()

                    self._log_retry_warning(
                        status_code,
                        delay,
                        attempt,
                        policy.max_retries,
                        safe_url_for_log,
                        is_transient_http=True,
                        is_async=True,
                    )
                    await asyncio.sleep(delay)
                    continue

                self._log_response_status(status_code, safe_method, safe_url_for_log, is_async=True)

                break

            except (httpx2.RequestError, httpx2.InvalidURL) as e:
                # Protocol, URL, and decoding violations are non-transient; do not retry
                if isinstance(
                    e,
                    (httpx2.UnsupportedProtocol, httpx2.DecodingError, httpx2.InvalidURL),
                ):
                    self._handle_api_error(e, safe_method, target_url)

                if attempt < max_attempts - 1 and not has_unseekable_stream:
                    delay = policy.calculate_delay(attempt)
                    self._log_retry_warning(
                        e,
                        delay,
                        attempt,
                        policy.max_retries,
                        safe_url_for_log,
                        is_async=True,
                    )
                    await asyncio.sleep(delay)
                    continue

                self._log_terminal_transport_error(e, safe_method, safe_url_for_log)
                self._handle_api_error(e, safe_method, target_url)

        return response

    async def get(
        self,
        filters: Mapping[str, str | Any] | None = None,
        domain: str | None = None,
        **kwargs: Any,
    ) -> AsyncAPIResponseType:
        """Send an asynchronous GET request to retrieve resources.

        Args:
            filters: Query parameters to include in the request.
            domain: Target domain name.
            **kwargs: Additional arguments to pass to the HTTP client.

        Returns:
            The HTTP response object.
        """
        merged_headers = self._prepare_verb_headers(kwargs)
        return await self.api_call(
            self._auth,
            "get",
            self._url,
            domain=domain,
            headers=merged_headers,
            filters=filters,
            **kwargs,
        )

    async def create(
        self,
        data: Any | None = None,
        filters: Mapping[str, str | Any] | None = None,
        domain: str | None = None,
        headers: Any = None,
        files: Any | None = None,
        **kwargs: Any,
    ) -> AsyncAPIResponseType:
        """Send an asynchronous POST request to create a new resource or execute an action.

        Args:
            data: Payload data (form data or JSON) to include in the request.
            filters: Query parameters to include in the request.
            domain: Target domain name.
            headers: Additional headers to merge with the default headers.
            files: Files to upload in the request.
            **kwargs: Additional arguments to pass to the HTTP client.

        Returns:
            The HTTP response object.
        """
        merged_headers = self._prepare_verb_headers(kwargs, headers)

        return await self.api_call(
            self._auth,
            "post",
            self._url,
            files=files,
            domain=domain,
            headers=merged_headers,
            data=data,
            filters=filters,
            **kwargs,
        )

    async def put(
        self,
        data: Any | None = None,
        filters: Mapping[str, str | Any] | None = None,
        domain: str | None = None,
        **kwargs: Any,
    ) -> AsyncAPIResponseType:
        """Send an asynchronous PUT request to update or replace a resource.

        Args:
            data: Payload data to include in the request.
            filters: Query parameters to include in the request.
            **kwargs: Additional arguments to pass to the HTTP client.

        Returns:
            The HTTP response object.
        """
        merged_headers = self._prepare_verb_headers(kwargs)
        return await self.api_call(
            self._auth,
            "put",
            self._url,
            domain=domain,
            headers=merged_headers,
            data=data,
            filters=filters,
            **kwargs,
        )

    async def patch(
        self,
        data: Any | None = None,
        filters: Mapping[str, str | Any] | None = None,
        domain: str | None = None,
        **kwargs: Any,
    ) -> AsyncAPIResponseType:
        """Send an asynchronous PATCH request to partially update a resource.

        Args:
            data: Payload data to include in the request.
            filters: Query parameters to include in the request.
            **kwargs: Additional arguments to pass to the HTTP client.

        Returns:
            The HTTP response object.
        """
        merged_headers = self._prepare_verb_headers(kwargs)
        return await self.api_call(
            self._auth,
            "patch",
            self._url,
            domain=domain,
            headers=merged_headers,
            data=data,
            filters=filters,
            **kwargs,
        )

    async def update(
        self,
        data: Any | None = None,
        filters: Mapping[str, str | Any] | None = None,
        domain: str | None = None,
        **kwargs: Any,
    ) -> AsyncAPIResponseType:
        """Send an asynchronous PUT request specifically structured for updating resources with dynamic headers.

        Args:
            data: Payload data (form data or JSON).
            filters: Query parameters to include in the request.
            **kwargs: Additional arguments, including custom 'headers', to pass to the HTTP client.

        Returns:
            The HTTP response object.
        """
        return await self.put(data=data, filters=filters, domain=domain, **kwargs)

    async def delete(self, domain: str | None = None, **kwargs: Any) -> AsyncAPIResponseType:
        """Send an asynchronous DELETE request to remove a resource.

        Args:
            domain: Target domain name.
            **kwargs: Additional arguments to pass to the HTTP client.

        Returns:
            The HTTP response object.
        """
        merged_headers = self._prepare_verb_headers(kwargs)
        return await self.api_call(
            self._auth,
            "delete",
            self._url,
            headers=merged_headers,
            domain=domain,
            **kwargs,
        )

    async def stream(
        self,
        filters: Mapping[str, str | Any] | None = None,
        domain: str | None = None,
        **kwargs: Any,
    ) -> AsyncGenerator[dict[str, Any]]:
        """Lazy pagination: yield records asynchronously one by one without loading all into memory.

        Automatically traverses the 'paging' links returned by the Mailgun API.

        Yields:
            Individual records from the paginated API response.

        Raises:
            ApiError: If the server returns a 4xx or 5xx status code or a network error occurs.
        """  # ruff: ignore[DOC502]
        initial_filters = dict(filters) if filters else {}
        current_filters = initial_filters.copy()
        prev_url: str | None = None

        while True:
            response = await self.get(filters=current_filters.copy(), domain=domain, **kwargs)

            # Defensive status check: Convert raw HTTPStatusError into SDK's standard ApiError
            if hasattr(response, "raise_for_status"):
                http_errors: tuple[type[BaseException], ...] = (
                    (httpx2.HTTPStatusError, requests.HTTPError)
                    if httpx2 is not None
                    else (requests.HTTPError,)
                )
                try:
                    response.raise_for_status()
                except http_errors as exc:
                    self._raise_stream_http_error(exc, response)

            items, next_url = self._extract_paginated_page(response, prev_url)
            if not items and next_url is None:
                break

            for item in items:
                yield item

            if next_url is None:
                break
            prev_url = next_url

            # Mailgun returns a full URL. Parse it to extract just the new pagination parameters
            # (like 'page' or 'url') so the next self.get() call works correctly.
            self._advance_pagination_filters(next_url, initial_filters, current_filters)
