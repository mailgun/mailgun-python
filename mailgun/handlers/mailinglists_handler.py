"""MAILING LISTS HANDLER.

Doc: https://documentation.mailgun.com/en/latest/api-mailinglists.html
"""

from __future__ import annotations

from typing import Any

from mailgun.endpoints import build_path_from_keys
from mailgun.security import SecurityGuard


def _resolve_members_url(
    base: str,
    safe_addr: str,
    raw_keys: list[Any],
    kwargs: dict[str, Any],
) -> str:
    """Build URL for mailing list members endpoints.

    Returns:
        The resolved mailing list members URL.
    """
    member_subkeys = raw_keys[1:] if raw_keys and raw_keys[0] == "lists" else raw_keys
    members_keys = build_path_from_keys(member_subkeys)
    member_addr = kwargs.get("member_address")
    if member_addr is not None:
        safe_member = SecurityGuard.sanitize_path_segment(member_addr)
        return f"{base}/lists/{safe_addr}{members_keys}/{safe_member}"
    return f"{base}/lists/{safe_addr}{members_keys}"


def handle_lists(
    url: dict[str, Any],
    _domain: str | None,
    _method: str | None,
    **kwargs: Any,
) -> str:
    """Handle Mailing List URL construction.

    Args:
        url: Incoming URL configuration dictionary.
        _domain: Incoming domain (unused in this handler).
        _method: Incoming request method (unused in this handler).
        **kwargs: Additional keyword arguments (e.g., 'address', 'validate', 'multiple', 'member_address').

    Returns:
        The final URL for the mailing list endpoint.
    """
    raw_keys = url.get("keys", [])
    final_keys = build_path_from_keys(raw_keys)
    base = str(url["base"]).rstrip("/")

    addr_val = kwargs.get("address")
    if addr_val is None:
        addr_val = kwargs.get("list_address")

    if bool(kwargs.get("validate")):
        list_target = kwargs.get("list_id")
        if list_target is None:
            list_target = addr_val
        if list_target is not None:
            safe_target = SecurityGuard.sanitize_path_segment(list_target)
            return f"{base}/lists/{safe_target}/validate"

    if addr_val is None:
        return f"{base}{final_keys}"

    safe_addr = SecurityGuard.sanitize_path_segment(addr_val)

    if kwargs.get("csv"):
        return f"{base}/lists/{safe_addr}/members.csv"

    if kwargs.get("multiple"):
        return f"{base}/lists/{safe_addr}/members.json"

    if "members" in final_keys:
        return _resolve_members_url(base, safe_addr, list(raw_keys), kwargs)

    return f"{base}/lists/{safe_addr}"
