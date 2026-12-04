"""INBOX PLACEMENT HANDLER.

Doc: https://documentation.mailgun.com/en/latest/api-inbox-placement.html
"""

from __future__ import annotations

from typing import Any, Final

from mailgun.endpoints import build_path_from_keys
from mailgun.handlers.error_handler import ApiError
from mailgun.security import SecurityGuard


_INBOX_SUBRESOURCE_RULES: Final[dict[str, tuple[str, str, str]]] = {
    "seedlists": ("attribute", "a", "address"),
    "results": ("attribute", "a", "result_id"),
    "sharing": ("shareid", "public", "result_id"),
}


def _resolve_inbox_subresource(
    keys: list[str],
    endpoint_url: str,
    kwargs: dict[str, Any],
) -> str | None:
    """Resolve inbox placement URLs for seedlists, results, or sharing keys.

    Args:
        keys: Endpoint route key segments.
        endpoint_url: Base endpoint URL with static keys applied.
        kwargs: Additional routing keyword arguments.

    Returns:
        The resolved URL if a subresource key matched, otherwise None.
    """
    for resource_key, (prefixed_arg, prefix_seg, direct_arg) in _INBOX_SUBRESOURCE_RULES.items():
        if resource_key not in keys:
            continue
        if kwargs.get(prefixed_arg) is not None:
            safe_val = SecurityGuard.sanitize_path_segment(kwargs[prefixed_arg])
            prefix = "" if keys[-1] == prefix_seg else f"/{prefix_seg}"
            return f"{endpoint_url}{prefix}/{safe_val}"
        if kwargs.get(direct_arg) is not None:
            safe_val = SecurityGuard.sanitize_path_segment(kwargs[direct_arg])
            return f"{endpoint_url}/{safe_val}"
    return None


def handle_inbox(
    url: dict[str, Any],
    _domain: str | None,
    _method: str | None,
    **kwargs: Any,
) -> str:
    """Handle inbox placement URL construction.

    Args:
        url: Incoming URL configuration dictionary.
        _domain: Target domain name (unused in this handler).
        _method: Incoming request method (unused in this handler).
        **kwargs: Additional parameters (e.g., 'test_id', 'counters', 'checks', 'address').

    Returns:
        The final URL for the inbox placement endpoint.

    Raises:
        ApiError: If 'counters' or 'checks' options are provided but evaluate to False.
    """
    keys = list(url.get("keys", []))
    final_keys = build_path_from_keys(keys)
    base_url = url["base"].rstrip("/")
    endpoint_url = f"{base_url}{final_keys}"

    subresource_url = _resolve_inbox_subresource(keys, endpoint_url, kwargs)
    if subresource_url is not None:
        return subresource_url

    if kwargs.get("test_id") is None:
        return endpoint_url

    test_id = SecurityGuard.sanitize_path_segment(kwargs["test_id"])
    endpoint_url = f"{endpoint_url}/{test_id}"

    if kwargs.get("counters") is not None:
        if kwargs["counters"]:
            return f"{endpoint_url}/counters"
        raise ApiError("Counters option should be True or absent")

    if kwargs.get("checks") is not None:
        if kwargs["checks"]:
            if kwargs.get("address") is not None:
                safe_address = SecurityGuard.sanitize_path_segment(kwargs["address"])
                return f"{endpoint_url}/checks/{safe_address}"
            return f"{endpoint_url}/checks"
        raise ApiError("Checks option should be True or absent")

    return endpoint_url
