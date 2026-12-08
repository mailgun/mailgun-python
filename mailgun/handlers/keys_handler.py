"""KEYS HANDLER.

Doc: https://documentation.mailgun.com/docs/mailgun/api-reference/send/mailgun/keys
"""

from __future__ import annotations

from typing import Any

from mailgun.handlers.default_handler import resolve_optional_id_url


def handle_keys(
    url: dict[str, Any],
    _domain: str | None,
    _method: str | None,
    **kwargs: Any,
) -> str:
    """Handle Keys URL construction.

    Args:
        url: Incoming URL configuration dictionary.
        _domain: Incoming domain (unused in this handler).
        _method: Incoming request method (unused in this handler).
        **kwargs: Additional keyword arguments (e.g., 'key_id').

    Returns:
        The final URL for the Keys endpoint.
    """
    return resolve_optional_id_url(url, kwargs, "key_id")
