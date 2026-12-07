"""TEMPLATES HANDLER.

Doc: https://documentation.mailgun.com/en/latest/api-templates.html
"""

from __future__ import annotations

from typing import Any

from mailgun.endpoints import build_path_from_keys
from mailgun.handlers.error_handler import ApiError
from mailgun.security import SecurityGuard


def _resolve_templates_base(
    base_url_str: str,
    final_keys: str,
    domain: str | None,
) -> str:
    """Resolve V3 (domain) or V4 (account) base URL for templates.

    Returns:
        The resolved base URL for the templates endpoint.
    """
    trimmed = base_url_str.rstrip("/")
    if domain:
        prefix = trimmed.removesuffix("/v4")
        resolved_base = f"{prefix}/v3/" if prefix != trimmed else f"{trimmed}/"
        safe_domain = SecurityGuard.sanitize_path_segment(domain)
        return f"{resolved_base}{safe_domain}{final_keys}"

    prefix = trimmed.removesuffix("/v3")
    resolved_base = f"{prefix}/v4" if prefix != trimmed else trimmed
    return f"{resolved_base}{final_keys}"


def _resolve_template_versions_url(template_url: str, kwargs: dict[str, Any]) -> str:
    """Build URL for template versions and optional tag/copy subresources.

    Returns:
        The resolved template versions URL.
    """
    versions_url = f"{template_url}/versions"
    tag_val = kwargs.get("tag") or kwargs.get("version_name")
    if not tag_val:
        return versions_url

    safe_tag = SecurityGuard.sanitize_path_segment(tag_val)
    new_tag_val = kwargs.get("new_tag")
    if new_tag_val is None:
        new_tag_val = kwargs.get("new_version_name")
    if kwargs.get("copy") and new_tag_val is not None:
        safe_new_tag = SecurityGuard.sanitize_path_segment(new_tag_val)
        return f"{versions_url}/{safe_tag}/copy/{safe_new_tag}"
    return f"{versions_url}/{safe_tag}"


def handle_templates(
    url: dict[str, Any],
    domain: str | None,
    _method: str | None,
    **kwargs: Any,
) -> str:
    """Handle Templates dynamically resolving V3 (Domain) or V4 (Account).

    Args:
        url: Incoming URL configuration dictionary.
        domain: Target domain name.
        _method: Incoming request method (unused in this handler).
        **kwargs: Additional keyword arguments (e.g., 'template_name', 'versions', 'tag').

    Returns:
        The final URL for the Templates endpoint.

    Raises:
        ApiError: If the versions option is invalid.
    """
    final_keys = build_path_from_keys(url.get("keys", []))
    domain_url = _resolve_templates_base(str(url["base"]), final_keys, domain)

    template_name = kwargs.get("template_name")
    if template_name is None:
        return domain_url

    safe_template = SecurityGuard.sanitize_path_segment(template_name)
    template_url = f"{domain_url}/{safe_template}"

    if kwargs.get("versions") is None:
        if kwargs.get("copy"):
            return f"{template_url}/copy"
        if kwargs.get("new_template_name"):
            safe_new_name = SecurityGuard.sanitize_path_segment(kwargs["new_template_name"])
            return f"{template_url}/rename/{safe_new_name}"
        return template_url

    if not kwargs["versions"]:
        raise ApiError("Versions should be True or absent")

    return _resolve_template_versions_url(template_url, kwargs)
