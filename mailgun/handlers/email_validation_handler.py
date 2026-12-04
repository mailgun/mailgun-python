"""EMAIL VALIDATION HANDLER.

Doc: https://documentation.mailgun.com/en/latest/api-email-validation.html#email-validation
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from mailgun.endpoints import build_path_from_keys
from mailgun.security import SecurityGuard


def handle_address_validate(
    url: dict[str, Any],
    _domain: str | None,
    _method: str | None,
    **kwargs: Any,
) -> str:
    """Handle email validation URL construction.

    Args:
        url: Incoming URL configuration dictionary.
        _domain: Target domain name (unused in this handler).
        _method: Incoming request method (unused in this handler).
        **kwargs: Additional parameters, such as 'list_name'.

    Returns:
        The final URL for the email validation endpoint.
    """
    raw_keys = url.get("keys") if isinstance(url, dict) else None
    if isinstance(raw_keys, Sequence) and not isinstance(raw_keys, (str, bytes)):
        keys = list(raw_keys)
    else:
        keys = []

    if keys and keys[0] == "address":
        final_keys = build_path_from_keys(keys)
    else:
        final_keys = build_path_from_keys(keys[1:] if len(keys) > 1 else [])
    base_url = str(url.get("base", "")).rstrip("/")

    list_val = kwargs.get("list_name")
    if list_val is None:
        list_val = kwargs.get("list_id")
    if list_val is not None:
        safe_list = SecurityGuard.sanitize_path_segment(list_val)
        return f"{base_url}{final_keys}/{safe_list}"
    return f"{base_url}{final_keys}"
