"""SUPPRESSION HANDLER.

Doc: https://documentation.mailgun.com/en/latest/api-suppressions.html
"""

from __future__ import annotations

from typing import Any

from mailgun.endpoints import build_path_from_keys
from mailgun.security import SecurityGuard


def _handle_suppression(
    url: dict[str, Any],
    domain: str | None,
    address_key: str,
    kwargs: dict[str, Any],
) -> str:
    """Build URL for a domain-scoped suppression resource with optional address.

    Returns:
        The final URL for the suppression endpoint.
    """
    final_keys = build_path_from_keys(url.get("keys", []))
    base_url = str(url.get("base", "")).rstrip("/")

    # CWE-20/22: Sanitize domain boundary
    safe_domain = SecurityGuard.sanitize_path_segment(domain) if domain else ""
    base = f"{base_url}/{safe_domain}{final_keys}" if safe_domain else f"{base_url}{final_keys}"

    addr_val = kwargs.get(address_key)
    if addr_val is not None:
        safe_addr = SecurityGuard.sanitize_path_segment(addr_val)
        return f"{base}/{safe_addr}"
    return base


def handle_bounces(
    url: dict[str, Any],
    domain: str | None,
    _method: str | None,
    **kwargs: Any,
) -> str:
    """Handle Bounces URL construction.

    Args:
        url: Incoming URL configuration dictionary.
        domain: Target domain name.
        _method: Incoming request method (unused in this handler).
        **kwargs: Additional keyword arguments (e.g., 'bounce_address').

    Returns:
        The final URL for the Bounces endpoint.
    """
    return _handle_suppression(url, domain, "bounce_address", kwargs)


def handle_unsubscribes(
    url: dict[str, Any],
    domain: str | None,
    _method: str | None,
    **kwargs: Any,
) -> str:
    """Handle Unsubscribes URL construction.

    Args:
        url: Incoming URL configuration dictionary.
        domain: Target domain name.
        _method: Incoming request method (unused in this handler).
        **kwargs: Additional keyword arguments (e.g., 'unsubscribe_address').

    Returns:
        The final URL for the Unsubscribes endpoint.
    """
    return _handle_suppression(url, domain, "unsubscribe_address", kwargs)


def handle_complaints(
    url: dict[str, Any],
    domain: str | None,
    _method: str | None,
    **kwargs: Any,
) -> str:
    """Handle Complaints URL construction.

    Args:
        url: Incoming URL configuration dictionary.
        domain: Target domain name.
        _method: Incoming request method (unused in this handler).
        **kwargs: Additional keyword arguments (e.g., 'complaint_address').

    Returns:
        The final URL for the Complaints endpoint.
    """
    return _handle_suppression(url, domain, "complaint_address", kwargs)


def handle_whitelists(
    url: dict[str, Any],
    domain: str | None,
    _method: str | None,
    **kwargs: Any,
) -> str:
    """Handle Whitelists URL construction.

    Args:
        url: Incoming URL configuration dictionary.
        domain: Target domain name.
        _method: Incoming request method (unused in this handler).
        **kwargs: Additional keyword arguments (e.g., 'whitelist_address').

    Returns:
        The final URL for the Whitelists endpoint.
    """
    return _handle_suppression(url, domain, "whitelist_address", kwargs)
