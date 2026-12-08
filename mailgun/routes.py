"""Mailgun API Routes Configuration.

This module defines the map of routes, prefixes, and deprecated API paths.
All public dictionaries are immutable (read-only) to prevent accidental
configuration changes during SDK runtime.
"""

from __future__ import annotations

import functools
import re
from types import MappingProxyType
from typing import TYPE_CHECKING, Final


if TYPE_CHECKING:
    from mailgun.types import (
        DomainsAliasType,
        DomainsEndpointsType,
        ExactRouteType,
        PrefixRoutesType,
    )


# --- EXACT_ROUTES ---
# Mapping of attributes to an exact API version and path array.
_EXACT_ROUTES: ExactRouteType = {
    "messages": ("v3", ("messages",)),
    "mimemessage": ("v3", ("messages.mime",)),
    "resend_message": ("v3", ("resendmessage",)),
    "ippools": ("v3", ("ip_pools",)),
    "dkim_keys": ("v1", ("dkim", "keys")),
    "dkim": ("v1", ("dkim", "keys")),
    "domainlist": ("v4", ("domainlist",)),
    "bounce_classification": ("v2", ("bounce-classification", "metrics")),
    "users": ("v5", ("users",)),
    "users_me": ("v5", ("users", "me")),
    # Account level definitions
    "account_templates": ("v4", ("templates",)),
    "account_webhooks": ("v1", ("webhooks",)),
    "routes_match": ("v3", ("routes", "match")),
    # Validation Service (v4 Validate API)
    "addressvalidate": ("v4", ("address", "validate")),
    "addressparse": ("v4", ("address", "parse")),
    "address_bulk": ("v4", ("address", "validate", "bulk")),
    # List Health Preview
    "address_preview": ("v4", ("address", "validate", "preview")),
    # Standard Domain Endpoints (Merged paths to avoid handle_domains intercept)
    "spamtraps": ("v2", ("spamtraps",)),
    # MTLS and DKIM Management
    "x509": ("v2", ("x509", "{domain}")),
    "x509_status": ("v2", ("x509", "{domain}", "status")),
    "dkim_management_rotation": ("v1", ("dkim_management", "domains", "{domain}", "rotation")),
    "dkim_management_rotate": ("v1", ("dkim_management", "domains", "{domain}", "rotate")),
    "domains_dkim_management_rotation": (
        "v1",
        ("dkim_management", "domains", "{domain}", "rotation"),
    ),
    "domains_dkim_management_rotate": ("v1", ("dkim_management", "domains", "{domain}", "rotate")),
    # Subaccounts
    "subaccount_ip_pools": ("v5", ("accounts", "subaccounts", "{subaccountId}", "ip_pools")),
    "subaccount_ip_pool": ("v5", ("accounts", "subaccounts", "{subaccountId}", "ip_pool")),
    "subaccount_ip_pools_all": ("v5", ("accounts", "subaccounts", "ip_pools", "all")),
    "accounts_subaccounts_ip_pools_all": ("v5", ("accounts", "subaccounts", "ip_pools", "all")),
    "accounts_http_signing_key": ("v5", ("accounts", "http_signing_key")),
    "accounts_resend_activation_email": ("v5", ("accounts", "resend_activation_email")),
    "sandbox_auth_recipients": ("v5", ("sandbox", "auth_recipients")),
    # V4 Domains & Authority Keys
    "domains_v4": ("v4", ("domains",)),
    "domains_v4_verify": ("v4", ("domains", "{domain}", "verify")),
    "domains_authority_keys": ("v4", ("domains", "{authority_name}", "keys")),
    # V1 & V3 Dynamic Pools
    "dynamic_pools_v1_domains": ("v1", ("dynamic_pools", "domains")),
    "dynamic_pools_domains_preview": ("v1", ("dynamic_pools", "domains", "{domain}", "preview")),
    "dynamic_pools_domains_history": ("v1", ("dynamic_pools", "domains", "{domain}", "history")),
    "dynamic_pools_domains_override": ("v1", ("dynamic_pools", "domains", "{domain}", "override")),
    "dynamic_pools_history": ("v1", ("dynamic_pools", "history")),
    "domains_dynamic_pools_assignable": ("v3", ("domains", "dynamic_pools", "assignable")),
    "domains_all_dynamic_pools_enroll": ("v3", ("domains", "all", "dynamic_pools", "enroll")),
    # V1 & V2 Thresholds & Alerts
    "thresholds_v2_limits": ("v2", ("thresholds", "limits")),
    "thresholds_v2_limits_primary": ("v2", ("thresholds", "limits-primary")),
    "alerts_settings_webhooks_signing_key": (
        "v1",
        ("alerts", "settings", "webhooks", "signing_key"),
    ),
    # V3 IPs
    "ips_ip_band": ("v3", ("ips", "{addr}", "ip_band")),
    "ips_domain": ("v3", ("ips", "domain", "{domain}")),
    # V1 InboxReady, Monitoring (HBLs), ReputationAnalytics, Inspect
    "inboxready_ip_addresses": ("v1", ("inboxready", "ip_addresses")),
    "monitoring_hbls": ("v1", ("monitoring", "hbls")),
    "monitoring_hbls_events": ("v1", ("monitoring", "hbls", "events")),
    "reputationanalytics_gpt_domains_list": ("v1", ("reputationanalytics", "gpt", "domains_list")),
    "inspect_links_html_validate": ("v1", ("inspect", "links", "html-validate")),
    "inspect_images_html_validate": ("v1", ("inspect", "images", "html-validate")),
    # V4 Inbox Placement Filters
    "inbox_seedlists_filters": ("v4", ("inbox", "seedlists", "_filters")),
    "inbox_results_filters": ("v4", ("inbox", "results", "_filters")),
    # V3 Address Validation
    "address_v3_validate": ("v3", ("address", "validate")),
    "address_v3_private_validate": ("v3", ("address", "private", "validate")),
    "address_v3_parse": ("v3", ("address", "parse")),
    "address_v3_private_parse": ("v3", ("address", "private", "parse")),
    "address_v3_public_threshold": ("v3", ("address", "public", "threshold")),
    "address_v3_platform_threshold": ("v3", ("address", "platform", "threshold")),
}

EXACT_ROUTES: Final = MappingProxyType(_EXACT_ROUTES)


# --- PREFIX_ROUTES ---
# Defines the base version, path suffix, and an optional key override for handlers.
# Corrected to eliminate suffix duplication and allow clean string joining.
_PREFIX_ROUTES: PrefixRoutesType = {
    # Send & Core Services
    "bounces": ("v3", "", None),
    "complaints": ("v3", "", None),
    "credentials": ("v3", "domains", None),
    "domains": ("v3", "domains", None),
    "dynamic_pools": ("v3", "", None),
    "dynamic_pools_v1": ("v1", "", "dynamic_pools"),
    "envelopes": ("v3", "", None),
    "events": ("v3", "", None),
    "forwards": ("v3", "", None),
    "ip_pools": ("v3", "", None),
    "ip_warmups": ("v3", "", None),
    "ip_whitelist": ("v2", "", "ip_whitelist"),
    "ips": ("v3", "", None),
    "lists": ("v3", "", None),
    "mailboxes": ("v3", "", None),
    "routes": ("v3", "", None),
    "stats": ("v3", "", None),
    "tags": ("v3", "", None),
    "templates": ("v3", "", None),
    "unsubscribes": ("v3", "", None),
    "webhooks": ("v3", "domains", None),
    "whitelists": ("v3", "", None),
    # Subaccounts & Limits
    "accounts": ("v5", "", None),
    "sandbox": ("v5", "", None),
    "users": ("v5", "", None),
    # Analytics, Metrics, & Logs
    "analytics": ("v1", "", None),
    "bounceclassification": ("v2", "", "bounce-classification"),
    "reputation": ("v3", "", None),
    # Alerts & Thresholds
    "alerts": ("v1", "", None),
    "thresholds": ("v1", "", None),
    "thresholds_v2": ("v2", "", "thresholds"),
    # Keys & Security
    "keys": ("v1", "", None),
    # Validation Service
    "address": ("v4", "", None),
    # InboxReady & Optimize
    "dmarc": ("v1", "", None),
    "inbox": ("v4", "", None),
    "inboxready": ("v1", "", None),
    "inspect": ("v1", "", None),
    "maverick_score": ("v1", "", "maverick-score"),
    "monitoring": ("v1", "", None),
    "preview": ("v1", "", None),
    "preview_v2": ("v2", "", "preview"),
    "reputationanalytics": ("v1", "", None),
    "reputationanalytics_v2": ("v2", "", "reputationanalytics"),
}

PREFIX_ROUTES: Final = MappingProxyType(_PREFIX_ROUTES)


# --- DOMAIN_ALIASES ---
# Mapping of shortened or logical names to physical path segments.
_DOMAIN_ALIASES: DomainsAliasType = {
    "dkimauthority": "dkim_authority",
    "dkimselector": "dkim_selector",
    "webprefix": "web_prefix",
    "sendingqueues": "sending_queues",
    "domainlist": "domains",
}
DOMAIN_ALIASES: Final = MappingProxyType(_DOMAIN_ALIASES)

# --- DOMAIN_ENDPOINTS ---
# Grouping endpoints by versions for smart routing.
_DOMAIN_ENDPOINTS: DomainsEndpointsType = {
    "v1": ("dkim_management", "monitoring", "security"),
    "v2": ("x509",),
    "v4": ("connections", "ips", "keys"),
    "v3": (
        "bounces",
        "click",
        "complaints",
        "credentials",
        "dkim_authority",
        "dkim_selector",
        "dynamic_pools",
        "events",
        "ip_pools",
        "lists",
        "mailboxes",
        "messages",
        "open",
        "pool",
        "routes",
        "sending_queues",
        "stats",
        "tags",
        "tracking",
        "unsubscribe",
        "unsubscribes",
        "verify",
        "web_prefix",
        "webhooks",
        "whitelists",
    ),
}
DOMAIN_ENDPOINTS: Final = MappingProxyType(_DOMAIN_ENDPOINTS)

# --- ROUTE_ALIASES ---
# Maps virtual SDK properties to their actual routing resources.
# This prevents the greedy 'domains' router from swallowing specialized endpoints
# that require their own complex handlers (like webhooks).
_ROUTE_ALIASES: dict[str, str] = {
    "domains_webhooks": "webhooks",
}
ROUTE_ALIASES: Final = MappingProxyType(_ROUTE_ALIASES)


# --- DEPRECATED_ROUTES ---
# String patterns to identify deprecated paths and their corresponding messages.
# Defined as strings to prevent expensive regex compilation on cold boot.
_DEPRECATED_ROUTES_PATTERNS: Final[dict[str, str]] = {
    r"^/v1/bounce-classification/": "The v1 bounce-classification API is deprecated. Migrate to POST /v2/bounce-classification/metrics.",
    r"^/v1/spamtraps": "The v1 spamtraps APIs (/v1/spamtraps, /v1/spamtraps/totals, /v1/spamtraps/filters) are deprecated. Migrate to GET /v2/spamtraps.",
    r"^/v3/(stats|[^/]+/stats|[^/]+/aggregates)": "The v3 Stats API is deprecated. Migrate to the v1 Metrics API.",
    r"^/v3/[^/]+/tag(/|$|\?)": "The legacy Tag API is deprecated. Migrate to the new Tags API (/v3/{domain}/tags).",
    r"^/v3/domains/[^/]+/limits/tag": "The domain tag limits API is deprecated.",
    r"^/v3/lists/[^/]+/validate": "The v3 Bulk Validation API is deprecated. Migrate to the v4 Bulk Validations Service.",
    r"^/v3/address/(validate|parse|private)": "The v3 Address Validation/Parsing APIs are deprecated. Migrate to the v4 Validations Service.",
    r"^/v4/address/parse": "The v4 address parse endpoint is not part of the Mailgun v4 Validation API. Migrate to /v4/address/validate.",
}


@functools.lru_cache(maxsize=1)
def get_deprecated_regexes() -> MappingProxyType[re.Pattern[str], str]:
    """Lazy compilation to speed up SDK cold-boot initialization.

    Returns:
        A read-only mapping of compiled regular expressions to their deprecation messages.
    """
    return MappingProxyType(
        {re.compile(pattern): msg for pattern, msg in _DEPRECATED_ROUTES_PATTERNS.items()},
    )
