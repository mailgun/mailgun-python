"""DOMAINS HANDLER.

Doc: https://documentation.mailgun.com/en/latest/api-domains.html
"""

from __future__ import annotations

from typing import Any, Final

from mailgun.endpoints import build_path_from_keys
from mailgun.handlers.error_handler import ApiError
from mailgun.routes import DOMAIN_ALIASES
from mailgun.security import SecurityGuard


_TOKEN_DOMAIN: Final[str] = "{" + "domain}"
_TOKEN_AUTHORITY: Final[str] = "{" + "authority_name}"
_TOKEN_SELECTOR: Final[str] = "{" + "selector}"
_DKIM_SPLIT_KEY_COUNT: Final[int] = 2
_DOMAIN_TEMPLATE_TOKENS: Final[frozenset[str]] = frozenset(
    {_TOKEN_AUTHORITY, _TOKEN_SELECTOR, _TOKEN_DOMAIN}
)
_DOMAIN_UNRESOLVED_TOKENS: Final[frozenset[str]] = frozenset({_TOKEN_AUTHORITY, _TOKEN_DOMAIN})
_DOMAIN_KWARG_TOKENS: Final[dict[str, str]] = {
    _TOKEN_AUTHORITY: "authority_name",
    _TOKEN_SELECTOR: "selector",
}
_DOMAINLESS_POOL_ROUTES: Final[tuple[list[str], ...]] = (
    ["dynamic_pools", "assignable"],
    ["all", "dynamic_pools", "enroll"],
)


def _resolve_single_domain_token(
    part: str,
    raw_target_domain: Any,
    target_domain: str | None,
    kwargs: dict[str, Any],
) -> tuple[str, str | None]:
    """Resolve one domain template segment.

    Returns:
        A tuple of ``(resolved_segment, remaining_target_domain)``.
    """
    if part == _TOKEN_DOMAIN and raw_target_domain:
        return str(raw_target_domain), None
    kwarg_name = _DOMAIN_KWARG_TOKENS.get(part)
    if kwarg_name and kwargs.get(kwarg_name) is not None:
        return str(kwargs[kwarg_name]), target_domain
    return part, target_domain


def _resolve_domain_template_tokens(
    keys: list[str],
    base_url: str,
    raw_target_domain: Any,
    target_domain: str | None,
    kwargs: dict[str, Any],
) -> tuple[list[str], str | None, str | None]:
    """Interpolate domain, authority_name, and selector tokens in route keys.

    Args:
        keys: Canonicalized domain route keys.
        base_url: Normalized base URL.
        raw_target_domain: Unsanitized domain value from kwargs or parameter.
        target_domain: Sanitized target domain, if present.
        kwargs: Additional keyword routing arguments.

    Returns:
        A tuple of ``(keys, remaining_target_domain, early_url)``.
    """
    if not _DOMAIN_TEMPLATE_TOKENS.intersection(keys):
        return keys, target_domain, None

    resolved_keys: list[str] = []
    for part in keys:
        resolved_part, target_domain = _resolve_single_domain_token(
            part, raw_target_domain, target_domain, kwargs
        )
        resolved_keys.append(resolved_part)

    if not target_domain and not _DOMAIN_UNRESOLVED_TOKENS.intersection(resolved_keys):
        return resolved_keys, target_domain, f"{base_url}{build_path_from_keys(resolved_keys)}"
    return resolved_keys, target_domain, None


def _resolve_x509_route(
    keys: list[str],
    base_url: str,
    target_domain: str | None,
    kwargs: dict[str, Any],
) -> str:
    """Build URL for domain-scoped x509 routes.

    Returns:
        The resolved x509 endpoint URL.

    Raises:
        ApiError: If ``target_domain`` is missing.
    """
    if not target_domain:
        raise ApiError("Domain is missing!")
    root = base_url.removesuffix("/domains")
    sub = build_path_from_keys(keys[1:])
    if not sub and kwargs.get("status"):
        sub = "/status"
    return f"{root}/x509/{target_domain}{sub}"


def _resolve_dkim_management_route(
    keys: list[str],
    base_url: str,
    target_domain: str | None,
) -> str:
    """Build URL for domain-scoped dkim_management routes.

    Returns:
        The resolved dkim_management endpoint URL.

    Raises:
        ApiError: If ``target_domain`` is missing.
    """
    if not target_domain:
        raise ApiError("Domain is missing!")
    root = base_url.removesuffix("/domains")
    start_idx = _DKIM_SPLIT_KEY_COUNT if keys[:2] == ["dkim", "management"] else 1
    sub_keys = [k for k in keys[start_idx:] if k != "domains"]
    return f"{root}/dkim_management/domains/{target_domain}{build_path_from_keys(sub_keys)}"


def _resolve_special_domain_route(
    keys: list[str],
    base_url: str,
    target_domain: str | None,
    kwargs: dict[str, Any],
) -> str | None:
    """Resolve account-level domainless, x509, and dkim_management routes.

    Args:
        keys: Canonicalized domain route keys.
        base_url: Normalized base URL.
        target_domain: Sanitized target domain, if present.
        kwargs: Additional keyword routing arguments.

    Returns:
        The resolved URL if a special route matched, otherwise None.
    """
    if not target_domain and keys in _DOMAINLESS_POOL_ROUTES:
        domains_base = base_url if base_url.endswith("/domains") else f"{base_url}/domains"
        return f"{domains_base}{build_path_from_keys(keys)}"

    if keys[:1] == ["x509"]:
        return _resolve_x509_route(keys, base_url, target_domain, kwargs)

    if keys[:1] == ["dkim_management"] or keys[:2] == ["dkim", "management"]:
        return _resolve_dkim_management_route(keys, base_url, target_domain)

    return None


def _extract_webhook_name(
    keys: list[str],
    kwargs: dict[str, Any],
) -> tuple[list[str], Any]:
    """Extract fluent webhook name from route keys or ``webhook_name`` kwarg.

    Returns:
        A tuple of ``(updated_keys, webhook_name)``.
    """
    webhook_name = kwargs.get("webhook_name")
    if len(keys) > 1 and keys[0] == "webhooks":
        webhook_name = webhook_name or keys[1]
        keys = [keys[0]]
    return keys, webhook_name


def _is_v4_webhook_request(method: str | None, data: Any, filters: Any) -> bool:
    """Return True when method and payload/filters require the v4 webhooks endpoint."""
    method_lower = (method or "").lower()
    if method_lower in {"post", "put"}:
        return isinstance(data, dict) and "event_types" in data
    if method_lower == "delete":
        return isinstance(filters, dict) and "url" in filters
    return False


def _upgrade_v3_to_v4(base_url: str) -> str:
    """Upgrade a /v3 base URL to /v4 whether or not it has a trailing slash.

    Returns:
        The upgraded base URL string.
    """
    if "/v3/" in base_url:
        return base_url.replace("/v3/", "/v4/")
    if base_url.endswith("/v3"):
        return f"{base_url[:-3]}/v4"
    return base_url


def _upgrade_webhook_base_url(
    keys: list[str],
    base_url: str,
    method: str | None,
    data: dict[str, Any] | None,
    filters: dict[str, Any] | None,
    kwargs: dict[str, Any],
) -> tuple[list[str], str, Any]:
    """Extract webhook name and upgrade v3 webhook routes to v4 when required.

    Args:
        keys: Canonicalized domain route keys.
        base_url: Normalized base URL.
        method: HTTP request method.
        data: Optional request payload dictionary.
        filters: Optional query filters dictionary.
        kwargs: Additional keyword routing arguments.

    Returns:
        A tuple of ``(updated_keys, updated_base_url, webhook_name)``.
    """
    keys, webhook_name = _extract_webhook_name(keys, kwargs)
    if "webhooks" in keys and _is_v4_webhook_request(
        method,
        data or kwargs.get("data"),
        filters or kwargs.get("filters"),
    ):
        base_url = _upgrade_v3_to_v4(base_url)

    return keys, base_url, webhook_name


def _sanitize_credential_login(login_val: Any, domain: str | None) -> str:
    """Sanitize a credential login, stripping redundant ``@domain`` when matching.

    Returns:
        The sanitized credential login segment.
    """
    login_str = str(login_val)
    if "@" not in login_str:
        return SecurityGuard.sanitize_path_segment(login_str)
    local_part, domain_part = login_str.split("@", 1)
    safe_local = SecurityGuard.sanitize_path_segment(local_part)
    if domain and domain_part == domain:
        return safe_local
    return f"{safe_local}@{SecurityGuard.sanitize_path_segment(domain_part)}"


def _append_ip_or_verify_suffix(
    final_url: str,
    keys: list[str],
    kwargs: dict[str, Any],
) -> str:
    """Append IP or verify sub-resource suffixes for domain endpoints.

    Returns:
        The final domain endpoint URL.

    Raises:
        ApiError: If ``verify`` is provided with a falsy value.
    """
    ip_val = kwargs.pop("ip", None)
    if ip_val is not None:
        prefix = "" if ("ips" in keys or "pool" in keys) else "ips/"
        safe_ip = SecurityGuard.sanitize_path_segment(ip_val)
        return f"{final_url}/{prefix}{safe_ip}"

    if kwargs.get("verify") is not None:
        if not kwargs.pop("verify"):
            raise ApiError("Verify option should be True")
        return final_url if "verify" in keys else f"{final_url}/verify"

    return final_url


def _append_domain_subresource(
    final_url: str,
    keys: list[str],
    domain: str | None,
    webhook_name: Any,
    kwargs: dict[str, Any],
) -> str:
    """Append dynamic sub-resource segments such as webhook, login, IP, or verify.

    Args:
        final_url: Base domain URL before sub-resource suffixes.
        keys: Canonicalized domain route keys.
        domain: Original domain parameter for credential deduplication.
        webhook_name: Resolved webhook name, if any.
        kwargs: Additional keyword routing arguments.

    Returns:
        The final domain endpoint URL.
    """
    if "webhooks" in keys and webhook_name:
        safe_webhook = SecurityGuard.sanitize_path_segment(webhook_name)
        return f"{final_url}/{safe_webhook}"

    login_val = kwargs.pop("login", None)
    if "credentials" in keys and login_val is not None:
        return f"{final_url}/{_sanitize_credential_login(login_val, domain)}"

    storage_key = kwargs.get("storage_key")
    if "messages" in keys and storage_key is not None:
        safe_storage_key = SecurityGuard.sanitize_path_segment(storage_key)
        return f"{final_url}/{safe_storage_key}"

    return _append_ip_or_verify_suffix(final_url, keys, kwargs)


def handle_domainlist(
    url: dict[str, Any],
    _domain: str | None,
    _method: str | None,
    **_: Any,
) -> str:
    """Handle a list of domains.

    Args:
        url: Incoming URL configuration dictionary.
        _domain: Incoming domain (unused in this handler).
        _method: Incoming request method (unused in this handler).
        **_: Additional keyword arguments (unused).

    Returns:
        The final URL for the domainlist endpoint.
    """
    # Ensure base ends with slash before appending
    return str(url.get("base", "")).rstrip("/") + "/domains"


def handle_domains(
    url: dict[str, Any],
    domain: str | None = None,
    _method: str | None = None,
    data: dict[str, Any] | None = None,
    filters: dict[str, Any] | None = None,
    **kwargs: Any,
) -> str:
    """Handle a domain endpoint URL construction.

    Dynamically maps routing for domains, credentials, tracking, and webhooks
    while preserving V4 upgrade paths and mitigating path traversal.

    Args:
        url: Incoming URL configuration dictionary.
        domain: Target domain name, if applicable.
        _method: HTTP request method.
        data: Optional request payload dictionary.
        filters: Optional query filters dictionary.
        **kwargs: Additional routing arguments (e.g., login, webhook_name, ip, verify).

    Returns:
        The constructed and sanitized target URL string.

    Raises:
        ApiError: If the domain is missing or options are invalid.
    """
    # Extract, strip "domains" prefix, and canonicalize aliases in a single pass
    keys = [DOMAIN_ALIASES.get(k, k) for k in url.get("keys", []) if k != "domains"]

    base_url = str(url.get("base", "")).rstrip("/")
    if base_url.endswith("/v4"):
        base_url = f"{base_url}/domains"

    raw_target_domain = kwargs.get("domain_name")
    if raw_target_domain is None:
        raw_target_domain = kwargs.get("name")
    if raw_target_domain is None:
        raw_target_domain = domain
    target_domain = (
        SecurityGuard.sanitize_path_segment(raw_target_domain) if raw_target_domain else None
    )

    keys, target_domain, token_url = _resolve_domain_template_tokens(
        keys, base_url, raw_target_domain, target_domain, kwargs
    )
    if token_url is not None:
        return token_url

    special_url = _resolve_special_domain_route(keys, base_url, target_domain, kwargs)
    if special_url is not None:
        return special_url

    keys, base_url, webhook_name = _upgrade_webhook_base_url(
        keys, base_url, _method, data, filters, kwargs
    )

    if not target_domain:
        if keys:
            raise ApiError("Domain is missing!")
        return base_url

    path_segments = [target_domain, *keys]
    domain_path = build_path_from_keys(path_segments).lstrip("/")
    final_url = f"{base_url}/{domain_path}"

    return _append_domain_subresource(final_url, keys, domain, webhook_name, kwargs)


def handle_sending_queues(
    url: dict[str, Any],
    domain: str | None,
    _method: str | None,
    **_kwargs: Any,
) -> str:
    """Handle sending queues URL construction.

    Args:
        url: Incoming URL configuration dictionary.
        domain: Target domain name.
        _method: Incoming request method (unused in this handler).
        **_kwargs: Additional keyword arguments (e.g., 'domain_name').

    Returns:
        The final URL for the sending queues endpoint.
    """
    keys = url.get("keys", [])
    if "sending_queues" in keys or "sendingqueues" in keys:
        # Safely strip the trailing suffix without mangling custom proxy hosts
        base_clean = str(url["base"]).rstrip("/")
        if base_clean.endswith("/domains"):
            base_clean = base_clean.removesuffix("/domains")

        safe_domain = SecurityGuard.sanitize_path_segment(domain) if domain else ""
        return f"{base_clean}/{safe_domain}/sending_queues"

    return str(url["base"])


def handle_mailboxes_credentials(
    url: dict[str, Any],
    domain: str | None,
    _method: str | None,
    **kwargs: Any,
) -> str:
    """Handle Mailboxes credentials URL construction.

    Args:
        url: Incoming URL configuration dictionary.
        domain: Target domain name.
        _method: Incoming request method (unused in this handler).
        **kwargs: Additional keyword arguments (e.g., 'domain_name', 'login').

    Returns:
        The final URL for the Mailboxes credentials endpoint.

    Raises:
        ApiError: If the domain is missing.
    """
    keys = [
        SecurityGuard.sanitize_path_segment(k)
        for k in url.get("keys", [])
        if k != "domains" and k is not None
    ]

    base_url = str(url["base"]).rstrip("/")

    # Sanitize the target domain
    raw_target_domain = kwargs.get("domain_name")
    if raw_target_domain is None:
        raw_target_domain = domain
    target_domain = (
        SecurityGuard.sanitize_path_segment(raw_target_domain) if raw_target_domain else None
    )

    if not target_domain:
        if keys:
            raise ApiError("Domain is missing!")
        return base_url

    path_segments = [target_domain, *keys]
    constructed_url = f"{base_url}/{'/'.join(path_segments)}"

    if kwargs.get("login") is not None:
        safe_login = SecurityGuard.sanitize_path_segment(kwargs["login"])
        return f"{base_url}/{target_domain}/credentials/{safe_login}"
    return constructed_url


def handle_dkimkeys(
    url: dict[str, Any],
    _domain: str | None,
    _method: str | None,
    **_kwargs: Any,
) -> str:
    """Handle DKIM keys URL construction.

    Args:
        url: Incoming URL configuration dictionary.
        _domain: Incoming domain (unused in this handler).
        _method: Incoming request method (unused in this handler).
        **_kwargs: Additional keyword arguments (unused).

    Returns:
        The final URL for the DKIM keys endpoint.
    """
    final_keys = build_path_from_keys(url.get("keys", []))
    base_url = str(url["base"]).rstrip("/")
    return f"{base_url}{final_keys}"


def _resolve_account_webhook_url(
    base_url: str,
    keys: list[str],
    kwargs: dict[str, Any],
) -> str:
    """Build URL for v1/account-level webhook endpoints.

    Returns:
        The resolved account webhook endpoint URL.
    """
    final_keys = build_path_from_keys(keys)
    path = f"{base_url}{final_keys}"
    if kwargs.get("webhook_id") is not None:
        safe_id = SecurityGuard.sanitize_path_segment(kwargs["webhook_id"])
        return f"{path}/{safe_id}"
    return path


def handle_webhooks(
    url: dict[str, Any],
    domain: str | None,
    method: str | None,
    data: dict[str, Any] | None = None,
    filters: dict[str, Any] | None = None,
    **kwargs: Any,
) -> str:
    """Dynamically route webhooks to v1, v3, or v4 based on domain and payload.

    Args:
        url: The base URL and keys dictionary.
        domain: Target domain name.
        method: Requested HTTP method (e.g., 'post', 'put', 'delete', 'get').
        **kwargs: Additional parameters including 'webhook_name', 'webhook_id', 'data', and 'filters'.

    Returns:
        The formulated webhook URL string.
    """
    base_url = str(url["base"]).rstrip("/")
    keys = list(url.get("keys", []))

    # 1. Account Webhooks (v1)
    if "/v1" in base_url or not domain:
        return _resolve_account_webhook_url(base_url, keys, kwargs)

    # 2. Domain Webhooks (v3 or v4)
    keys, webhook_name = _extract_webhook_name(keys, kwargs)
    is_v4 = _is_v4_webhook_request(method, data, filters)

    if is_v4:
        # Dynamic upgrade: Replace version without hardcoding the host
        base_url = _upgrade_v3_to_v4(base_url)

    final_keys_str = build_path_from_keys(keys)

    # CWE-20/22: Sanitize domain boundary
    safe_domain = SecurityGuard.sanitize_path_segment(domain)
    domain_path = f"{base_url}/{safe_domain}{final_keys_str}"

    if not is_v4 and webhook_name:
        # v3 API requires webhook name in the URL
        safe_webhook_name = SecurityGuard.sanitize_path_segment(webhook_name)
        return f"{domain_path}/{safe_webhook_name}"

    return domain_path
