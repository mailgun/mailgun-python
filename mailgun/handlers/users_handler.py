"""USERS HANDLER.

Doc: https://documentation.mailgun.com/docs/mailgun/api-reference/send/mailgun/users
"""

from __future__ import annotations

from typing import Any

from mailgun.endpoints import build_path_from_keys
from mailgun.security import SecurityGuard


def handle_users(
    url: dict[str, Any],
    _domain: str | None,
    _method: str | None,
    **kwargs: Any,
) -> str:
    """Handle Users URL construction.

    Args:
        url: Incoming URL configuration dictionary.
        _domain: Incoming domain (unused in this handler).
        _method: Incoming request method (unused in this handler).
        **kwargs: Additional keyword arguments (e.g., 'user_id').

    Returns:
        The final URL for the Users endpoint.
    """
    raw_keys = list(url.get("keys", []))
    final_keys = build_path_from_keys(raw_keys)
    base_url = str(url["base"]).rstrip("/")

    user_id = kwargs.get("user_id")

    if user_id and user_id != "me":
        safe_user = SecurityGuard.sanitize_path_segment(user_id)
        return f"{base_url}/users/{safe_user}"

    if user_id == "me" or raw_keys == ["users", "me"]:
        return f"{base_url}{final_keys}"

    return f"{base_url}/users"
