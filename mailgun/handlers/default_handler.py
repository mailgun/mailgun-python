"""DEFAULT HANDLER.

Provides a universal fallback for standard API endpoints.
"""

from __future__ import annotations

from typing import Any, Final

from mailgun.endpoints import build_path_from_keys
from mailgun.security import SecurityGuard


_DOMAIN_TOKEN: Final[str] = "{" + "domain}"
_MIN_DMARC_DOMAIN_KEYS: Final[int] = 2
_SUBACCOUNT_INSERT_INDEX: Final[int] = 2
_SUBACCOUNT_ACTION_KEY_COUNT: Final[int] = 3
_INSPECT_INSERT_INDEX: Final[int] = 2
_POST_PREFIX_ROUTES: Final[frozenset[str]] = frozenset(
    {"dmarc", "monitoring", "reputationanalytics"}
)
_POST_PREFIX_TARGET_SEGMENTS: Final[frozenset[str]] = frozenset(
    {"domains", "records", "domainsfbl", "compliances"}
)
_TOKEN_ALIASES: Final[dict[str, tuple[str, str]]] = {
    "{subaccountId}": ("subaccountId", "subaccount_id"),
    "{addr}": ("addr", "ip"),
}


def _interpolate_generic_token(
    part: str,
    kwargs: dict[str, Any],
    consumed: set[str],
) -> str:
    """Resolve aliased or single ``{param}`` route placeholders.

    Returns:
        The interpolated segment or the original placeholder if unresolved.
    """
    aliases = _TOKEN_ALIASES.get(part)
    if aliases is not None:
        primary, fallback = aliases
        val = kwargs.get(primary)
        if val is None:
            val = kwargs.get(fallback)
        if val is not None:
            consumed.update(aliases)
            return str(val)
        return part
    param = part[1:-1]
    if kwargs.get(param) is not None:
        consumed.add(param)
        return str(kwargs[param])
    return part


def _interpolate_single_token(
    part: str,
    domain: str | None,
    domain_val: Any,
    kwargs: dict[str, Any],
    consumed: set[str],
) -> tuple[str, str | None]:
    """Interpolate one route key segment.

    Returns:
        A tuple of ``(resolved_segment, remaining_domain)``.
    """
    if not part.startswith("{") or not part.endswith("}"):
        return part, domain
    if part == _DOMAIN_TOKEN and domain_val:
        consumed.update({"name", "domain_name"})
        return str(domain_val), None
    if part == "{name}":
        name_val = kwargs.get("name") or domain
        if name_val:
            if "name" in kwargs:
                consumed.add("name")
            else:
                domain = None
            return str(name_val), domain
    return _interpolate_generic_token(part, kwargs, consumed), domain


def _interpolate_key_tokens(
    keys: list[str],
    domain: str | None,
    kwargs: dict[str, Any],
    consumed: set[str],
) -> tuple[list[str], str | None]:
    """Replace `{token}` placeholders in route keys from domain and kwargs.

    Args:
        keys: Raw endpoint key segments.
        domain: Target domain name, if provided.
        kwargs: Keyword routing arguments.
        consumed: Set of kwarg names consumed during interpolation.

    Returns:
        A tuple of ``(interpolated_keys, remaining_domain)``.
    """
    domain_val = domain or kwargs.get("name") or kwargs.get("domain_name")
    result: list[str] = []
    for part in keys:
        resolved, domain = _interpolate_single_token(part, domain, domain_val, kwargs, consumed)
        result.append(resolved)
    return result, domain


def _resolve_unconsumed_domain(
    domain: str | None,
    kwargs: dict[str, Any],
    consumed: set[str],
) -> Any:
    """Return the first available unconsumed domain value from domain or kwargs."""
    if domain:
        return domain
    for key in ("name", "domain_name"):
        if key not in consumed and kwargs.get(key):
            return kwargs[key]
    return None


def _extract_unconsumed_ip(
    kwargs: dict[str, Any],
    consumed: set[str],
    *,
    prefer_addr: bool = False,
) -> str | None:
    """Return an unconsumed IP value from ``ip`` or ``addr`` kwargs, marking both consumed."""
    if "addr" in consumed or "ip" in consumed:
        return None
    order = ("addr", "ip") if prefer_addr else ("ip", "addr")
    ip_val = kwargs.get(order[0]) or kwargs.get(order[1])
    if not ip_val:
        return None
    consumed.update({"addr", "ip"})
    return str(ip_val)


def _append_dmarc_domain_params(
    keys: list[str],
    kwargs: dict[str, Any],
    consumed: set[str],
) -> None:
    """Append unconsumed ``source``, ``host``, and ``ip`` segments for dmarc/domains routes."""
    for kwarg_key, segment in (("source", "s"), ("host", "h")):
        if kwargs.get(kwarg_key) is not None and kwarg_key not in consumed:
            keys.extend([segment, str(kwargs[kwarg_key])])
            consumed.add(kwarg_key)
    ip_val = _extract_unconsumed_ip(kwargs, consumed)
    if ip_val:
        keys.extend(["ip", ip_val])


def _insert_post_prefix_domain(
    keys: list[str],
    domain: str | None,
    domain_val: Any,
    consumed: set[str],
) -> str | None:
    """Insert ``domain_val`` after the first post-prefix target segment if found.

    Returns:
        ``None`` when the domain was inserted, otherwise the original ``domain``.
    """
    for idx, seg in enumerate(keys):
        if seg in _POST_PREFIX_TARGET_SEGMENTS:
            keys.insert(idx + 1, str(domain_val))
            consumed.update({"name", "domain_name"})
            return None
    return domain


def _apply_post_prefix_domain(
    keys: list[str],
    domain: str | None,
    kwargs: dict[str, Any],
    consumed: set[str],
) -> tuple[list[str], str | None]:
    """Place domain after resource segment for dmarc, monitoring, and reputationanalytics.

    Args:
        keys: Route key segments after token interpolation.
        domain: Remaining target domain name, if not yet consumed.
        kwargs: Keyword routing arguments.
        consumed: Set of kwarg names already consumed.

    Returns:
        A tuple of ``(updated_keys, remaining_domain)``.
    """
    if not keys or keys[0] not in _POST_PREFIX_ROUTES:
        return keys, domain

    domain_val = _resolve_unconsumed_domain(domain, kwargs, consumed)
    if not domain_val:
        return keys, domain

    domain = _insert_post_prefix_domain(keys, domain, domain_val, consumed)

    if len(keys) >= _MIN_DMARC_DOMAIN_KEYS and keys[:2] == ["dmarc", "domains"]:
        _append_dmarc_domain_params(keys, kwargs, consumed)

    if keys[0] == "monitoring" and kwargs.get("blocklists"):
        _ensure_segment(keys, "blocklists")

    return keys, domain


def _ensure_segment(keys: list[str], segment: str) -> None:
    """Append a path segment if it is not already present in keys.

    Args:
        keys: Mutable list of route key segments.
        segment: Segment name to ensure.
    """
    if segment not in keys:
        keys.append(segment)


def _apply_subaccount_trailing(
    keys: list[str],
    kwargs: dict[str, Any],
    consumed: set[str],
) -> bool:
    """Append subaccount ID and optional action for accounts/subaccounts routes.

    Args:
        keys: Mutable list of route key segments.
        kwargs: Keyword routing arguments.
        consumed: Set of kwarg names already consumed.

    Returns:
        True if the accounts/subaccounts route matched, otherwise False.
    """
    if keys[:2] != ["accounts", "subaccounts"]:
        return False
    sub_id = kwargs.get("subaccount_id") or kwargs.get("subaccountId")
    if sub_id and "subaccount_id" not in consumed and "subaccountId" not in consumed:
        keys.insert(_SUBACCOUNT_INSERT_INDEX, str(sub_id))
        consumed.update({"subaccount_id", "subaccountId"})
        if len(keys) == _SUBACCOUNT_ACTION_KEY_COUNT:
            for action in ("disable", "enable", "features"):
                if kwargs.get(action):
                    keys.append(action)
                    break
    return True


def _apply_dynamic_pool_trailing(
    keys: list[str],
    kwargs: dict[str, Any],
    consumed: set[str],
) -> bool:
    """Append pool name and optional IP for dynamic_pools routes.

    Args:
        keys: Mutable list of route key segments.
        kwargs: Keyword routing arguments.
        consumed: Set of kwarg names already consumed.

    Returns:
        True if dynamic_pools consumed pool_name, otherwise False.
    """
    if not (
        keys
        and keys[0] == "dynamic_pools"
        and kwargs.get("pool_name") is not None
        and "pool_name" not in consumed
    ):
        return False
    keys.append(str(kwargs["pool_name"]))
    consumed.add("pool_name")
    ip_val = _extract_unconsumed_ip(kwargs, consumed)
    if ip_val:
        keys.append(ip_val)
    return True


def _append_subsegment_with_id(
    keys: list[str],
    kwargs: dict[str, Any],
    consumed: set[str],
    id_key: str,
    segment: str,
    flag_key: str | None = None,
) -> None:
    """Ensure a sub-resource segment and append its ID when present in kwargs."""
    if kwargs.get(id_key) is not None:
        _ensure_segment(keys, segment)
        keys.append(str(kwargs[id_key]))
        consumed.add(id_key)
    elif flag_key and kwargs.get(flag_key):
        _ensure_segment(keys, segment)


def _append_test_subsegments(
    keys: list[str],
    kwargs: dict[str, Any],
    consumed: set[str],
) -> None:
    """Append optional preview/inspect sub-resource segments for test_id routes.

    Args:
        keys: Mutable list of route key segments.
        kwargs: Keyword routing arguments.
        consumed: Set of kwarg names already consumed.
    """
    _append_subsegment_with_id(keys, kwargs, consumed, "version_id", "versions", "versions")
    content_val = kwargs.get("content")
    if bool(content_val):
        _ensure_segment(keys, "content")
        if not isinstance(content_val, bool):
            keys.append(str(content_val))
        consumed.add("content")
    _append_subsegment_with_id(keys, kwargs, consumed, "client_id", "results")
    _append_subsegment_with_id(keys, kwargs, consumed, "job_id", "exports", "exports")
    if kwargs.get("rotate"):
        _ensure_segment(keys, "rotate")
    if kwargs.get("reprocess") and "reprocess" not in keys:
        _ensure_segment(keys, "results")
        keys.append("reprocess")


def _insert_test_id(keys: list[str], test_id: str) -> None:
    """Insert ``test_id`` at the route position required by preview or inspect endpoints."""
    if keys[:1] == ["preview"]:
        for anchor in ("tests", "sharing"):
            if anchor in keys:
                keys.insert(keys.index(anchor) + 1, test_id)
                return
    if keys[:2] == ["inspect", "analyze"]:
        keys.insert(_INSPECT_INSERT_INDEX, test_id)
        return
    keys.append(test_id)


def _apply_test_id_trailing(
    keys: list[str],
    kwargs: dict[str, Any],
    consumed: set[str],
) -> bool:
    """Insert test_id and related sub-segments for preview and inspect routes.

    Args:
        keys: Mutable list of route key segments.
        kwargs: Keyword routing arguments.
        consumed: Set of kwarg names already consumed.

    Returns:
        True if test_id was present and unconsumed, otherwise False.
    """
    if kwargs.get("test_id") is None or "test_id" in consumed:
        return False
    test_id = str(kwargs["test_id"])
    consumed.add("test_id")
    _insert_test_id(keys, test_id)

    if kwargs.get("id") is not None and keys[:2] == ["inspect", "analyze"]:
        keys.extend(["resolve", str(kwargs["id"])])
        consumed.add("id")
    _append_test_subsegments(keys, kwargs, consumed)
    return True


def _apply_forward_id_trailing(
    keys: list[str],
    kwargs: dict[str, Any],
    consumed: set[str],
) -> bool:
    """Append forward_id or id and any associated action segment.

    Args:
        keys: Mutable list of route key segments.
        kwargs: Keyword routing arguments.
        consumed: Set of kwarg names already consumed.

    Returns:
        True if forward_id or id was consumed, otherwise False.
    """
    fid = kwargs.get("forward_id")
    if fid is None:
        fid = kwargs.get("id")
    if fid is None or "forward_id" in consumed or "id" in consumed:
        return False
    keys.append(str(fid))
    consumed.update({"forward_id", "id"})
    if kwargs.get("image_id") is not None:
        _ensure_segment(keys, "optimize")
        keys.append(str(kwargs["image_id"]))
    else:
        for flag in ("optimize", "reprocess", "csv"):
            if kwargs.get(flag):
                _ensure_segment(keys, flag)
                break
    return True


def _append_unconsumed_kwarg(
    keys: list[str],
    kwargs: dict[str, Any],
    consumed: set[str],
    key: str,
) -> bool:
    """Append ``kwargs[key]`` when present and not yet consumed.

    Returns:
        True if the kwarg was present and unconsumed, otherwise False.
    """
    if kwargs.get(key) is not None and key not in consumed:
        keys.append(str(kwargs[key]))
        consumed.add(key)
        return True
    return False


def _apply_fallback_trailing(
    keys: list[str],
    kwargs: dict[str, Any],
    consumed: set[str],
) -> None:
    """Append metric, threshold name, email, or IP trailing segments.

    Args:
        keys: Mutable list of route key segments.
        kwargs: Keyword routing arguments.
        consumed: Set of kwarg names already consumed.
    """
    if _append_unconsumed_kwarg(keys, kwargs, consumed, "metric"):
        return
    if keys[:1] == ["thresholds"] and _append_unconsumed_kwarg(keys, kwargs, consumed, "name"):
        return
    if _append_unconsumed_kwarg(keys, kwargs, consumed, "email"):
        return
    ip_val = _extract_unconsumed_ip(kwargs, consumed, prefer_addr=True)
    if ip_val:
        keys.append(ip_val)


def _apply_trailing_ids(
    keys: list[str],
    kwargs: dict[str, Any],
    consumed: set[str],
) -> list[str]:
    """Append optional resource IDs and sub-actions for default-routed endpoints.

    Args:
        keys: Mutable list of route key segments.
        kwargs: Keyword routing arguments.
        consumed: Set of kwarg names already consumed.

    Returns:
        The updated list of route key segments.
    """
    if _apply_subaccount_trailing(keys, kwargs, consumed):
        return keys
    if _apply_dynamic_pool_trailing(keys, kwargs, consumed):
        return keys
    if _apply_test_id_trailing(keys, kwargs, consumed):
        return keys
    if kwargs.get("spam_test_id") is not None and "spam_test_id" not in consumed:
        keys.append(str(kwargs["spam_test_id"]))
        consumed.add("spam_test_id")
        return keys
    if _apply_forward_id_trailing(keys, kwargs, consumed):
        return keys
    _apply_fallback_trailing(keys, kwargs, consumed)
    return keys


def build_static_url(url: dict[str, Any]) -> str:
    """Build a static URL from ``url['base']`` and ``url['keys']`` without path params.

    Returns:
        The joined base and key segments URL string.
    """
    final_keys = build_path_from_keys(url.get("keys", []))
    return f"{str(url['base']).rstrip('/')}{final_keys}"


def resolve_optional_id_url(
    url: dict[str, Any],
    kwargs: dict[str, Any] | None,
    id_key: str,
) -> str:
    """Build a static URL with an optional sanitized trailing ID from ``kwargs``.

    Returns:
        The resolved URL string with optional trailing path segment.
    """
    base_url = build_static_url(url)
    if kwargs and kwargs.get(id_key) is not None:
        safe_id = SecurityGuard.sanitize_path_segment(kwargs[id_key])
        return f"{base_url}/{safe_id}"
    return base_url


def handle_default(
    url: dict[str, Any],
    domain: str | None,
    _method: str | None,
    **kwargs: Any,
) -> str:
    """Provide a universal fallback handler for endpoint URL construction.

    Args:
        url: Incoming URL configuration dictionary.
        domain: Target domain name (optional).
        _method: Incoming request method (unused).
        **kwargs: Additional keyword arguments for template injection.

    Returns:
        The final resolved URL for the endpoint.
    """
    raw_keys = [str(k) for k in url.get("keys", []) if k is not None and str(k).strip()]
    base_url = str(url["base"]).rstrip("/")
    consumed: set[str] = set()

    keys, domain = _interpolate_key_tokens(raw_keys, domain, kwargs, consumed)
    keys, domain = _apply_post_prefix_domain(keys, domain, kwargs, consumed)
    keys = _apply_trailing_ids(keys, kwargs, consumed)

    final_keys = build_path_from_keys(keys)

    # Traditional prepending for standard endpoints (e.g., /v3/domain.com/blocklists)
    if domain:
        safe_domain = SecurityGuard.sanitize_path_segment(domain)
        return f"{base_url}/{safe_domain}{final_keys}"

    return f"{base_url}{final_keys}"
