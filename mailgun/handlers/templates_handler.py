"""TEMPLATES HANDLER.

Doc: https://documentation.mailgun.com/en/latest/api-templates.html
"""

from __future__ import annotations

from typing import Any

from mailgun.endpoints import build_path_from_keys
from mailgun.handlers.error_handler import ApiError
from mailgun.security import SecurityGuard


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
    base_url_str = str(url["base"])

    if domain:
        # Safely downgrade version targeting ONLY the suffix
        if base_url_str.endswith("/v4/"):
            base_url_str = base_url_str[:-4] + "/v3/"
        elif base_url_str.endswith("/v4"):
            base_url_str = base_url_str[:-3] + "/v3/"

        base_url_str = base_url_str if base_url_str.endswith("/") else f"{base_url_str}/"
        safe_domain = SecurityGuard.sanitize_path_segment(domain)
        domain_url = f"{base_url_str}{safe_domain}{final_keys}"
    else:
        # Safely upgrade version targeting ONLY the suffix
        if base_url_str.endswith("/v3/"):
            base_url_str = base_url_str[:-4] + "/v4/"
        elif base_url_str.endswith("/v3"):
            base_url_str = base_url_str[:-3] + "/v4"

        base_url_str = base_url_str.rstrip("/")
        domain_url = f"{base_url_str}{final_keys}"

    if "template_name" not in kwargs:
        return domain_url

    safe_template = SecurityGuard.sanitize_path_segment(kwargs["template_name"])
    template_url = f"{domain_url}/{safe_template}"

    if "versions" not in kwargs:
        if kwargs.get("copy"):
            return f"{template_url}/copy"
        if kwargs.get("new_template_name"):
            safe_new_name = SecurityGuard.sanitize_path_segment(kwargs["new_template_name"])
            return f"{template_url}/rename/{safe_new_name}"
        return template_url

    if not kwargs["versions"]:
        raise ApiError("Versions should be True or absent")

    versions_url = f"{template_url}/versions"

    tag_val = kwargs.get("tag") or kwargs.get("version_name")
    if tag_val:
        safe_tag = SecurityGuard.sanitize_path_segment(tag_val)

        # Logic for template version copying
        new_tag_val = kwargs["new_tag"] if "new_tag" in kwargs else kwargs.get("new_version_name")
        if kwargs.get("copy") and new_tag_val is not None:
            safe_new_tag = SecurityGuard.sanitize_path_segment(new_tag_val)
            return f"{versions_url}/{safe_tag}/copy/{safe_new_tag}"

        return f"{versions_url}/{safe_tag}"

    return versions_url
