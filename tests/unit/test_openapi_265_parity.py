"""Comprehensive OpenAPI 265-path routing and handler parity tests."""

from __future__ import annotations

from typing import Any

import pytest

from mailgun import routes
from mailgun.config import Config
from mailgun.endpoints import BaseEndpoint


BASE = "https://api.mailgun.net"


def _resolve(route_key: str, domain: str | None = None, method: str = "GET", **kwargs: Any) -> str:
    """Resolve a route key through Config and BaseEndpoint.build_url."""
    config = Config()
    url, _ = config[route_key]
    return BaseEndpoint.build_url(url, domain=domain, method=method, **kwargs)


OPENAPI_ROUTE_CASES: list[tuple[str, str | None, str, dict[str, Any], str]] = [
    # --- V1 Alerts ---
    ("alerts_email_test", None, "POST", {}, f"{BASE}/v1/alerts/email/test"),
    ("alerts_events", None, "GET", {}, f"{BASE}/v1/alerts/events"),
    ("alerts_settings", None, "GET", {}, f"{BASE}/v1/alerts/settings"),
    ("alerts_settings_events", None, "GET", {}, f"{BASE}/v1/alerts/settings/events"),
    (
        "alerts_settings_events",
        None,
        "DELETE",
        {"id": "evt-1"},
        f"{BASE}/v1/alerts/settings/events/evt-1",
    ),
    ("alerts_settings_slack", None, "GET", {}, f"{BASE}/v1/alerts/settings/slack"),
    (
        "alerts_settings_webhooks_signing_key",
        None,
        "POST",
        {},
        f"{BASE}/v1/alerts/settings/webhooks/signing_key",
    ),
    ("alerts_slack_channels", None, "GET", {}, f"{BASE}/v1/alerts/slack/channels"),
    (
        "alerts_slack_channels",
        None,
        "DELETE",
        {"id": "ch-1"},
        f"{BASE}/v1/alerts/slack/channels/ch-1",
    ),
    ("alerts_slack_oauth", None, "POST", {}, f"{BASE}/v1/alerts/slack/oauth"),
    ("alerts_slack_test", None, "POST", {}, f"{BASE}/v1/alerts/slack/test"),
    ("alerts_webhooks_test", None, "POST", {}, f"{BASE}/v1/alerts/webhooks/test"),
    # --- V1 DKIM Management ---
    (
        "dkim_management_rotate",
        "example.com",
        "POST",
        {},
        f"{BASE}/v1/dkim_management/domains/example.com/rotate",
    ),
    (
        "dkim_management_rotation",
        None,
        "PUT",
        {"name": "example.com"},
        f"{BASE}/v1/dkim_management/domains/example.com/rotation",
    ),
    (
        "domains_dkim_management_rotation",
        "example.com",
        "GET",
        {},
        f"{BASE}/v1/dkim_management/domains/example.com/rotation",
    ),
    # --- V1 DMARC ---
    ("dmarc_domains", None, "GET", {}, f"{BASE}/v1/dmarc/domains"),
    ("dmarc_domains", "example.com", "GET", {}, f"{BASE}/v1/dmarc/domains/example.com"),
    (
        "dmarc_domains",
        "example.com",
        "GET",
        {"source": "google"},
        f"{BASE}/v1/dmarc/domains/example.com/s/google",
    ),
    (
        "dmarc_domains",
        "example.com",
        "GET",
        {"source": "google", "host": "mail.google.com"},
        f"{BASE}/v1/dmarc/domains/example.com/s/google/h/mail.google.com",
    ),
    (
        "dmarc_domains",
        "example.com",
        "GET",
        {"source": "google", "host": "mail.google.com", "ip": "1.2.3.4"},
        f"{BASE}/v1/dmarc/domains/example.com/s/google/h/mail.google.com/ip/1.2.3.4",
    ),
    ("dmarc_records", "example.com", "GET", {}, f"{BASE}/v1/dmarc/records/example.com"),
    ("dmarc_referral", None, "POST", {}, f"{BASE}/v1/dmarc/referral"),
    ("dmarc_setup", None, "POST", {}, f"{BASE}/v1/dmarc/setup"),
    # --- V1 & V3 Dynamic Pools ---
    ("dynamic_pools_v1_domains", None, "GET", {}, f"{BASE}/v1/dynamic_pools/domains"),
    (
        "dynamic_pools_domains_preview",
        "example.com",
        "GET",
        {},
        f"{BASE}/v1/dynamic_pools/domains/example.com/preview",
    ),
    (
        "dynamic_pools_domains_history",
        None,
        "GET",
        {"name": "example.com"},
        f"{BASE}/v1/dynamic_pools/domains/example.com/history",
    ),
    (
        "dynamic_pools_domains_override",
        "example.com",
        "POST",
        {},
        f"{BASE}/v1/dynamic_pools/domains/example.com/override",
    ),
    ("dynamic_pools_history", None, "GET", {}, f"{BASE}/v1/dynamic_pools/history"),
    ("dynamic_pools", None, "GET", {}, f"{BASE}/v3/dynamic_pools"),
    ("dynamic_pools_all", None, "GET", {}, f"{BASE}/v3/dynamic_pools/all"),
    ("dynamic_pools", None, "GET", {"pool_name": "pool-a"}, f"{BASE}/v3/dynamic_pools/pool-a"),
    (
        "dynamic_pools",
        None,
        "DELETE",
        {"pool_name": "pool-a", "ip": "1.2.3.4"},
        f"{BASE}/v3/dynamic_pools/pool-a/1.2.3.4",
    ),
    (
        "domains_dynamic_pools_assignable",
        None,
        "GET",
        {},
        f"{BASE}/v3/domains/dynamic_pools/assignable",
    ),
    (
        "domains_all_dynamic_pools_enroll",
        None,
        "POST",
        {},
        f"{BASE}/v3/domains/all/dynamic_pools/enroll",
    ),
    (
        "domains_pool",
        "example.com",
        "POST",
        {"ip": "1.2.3.4"},
        f"{BASE}/v3/domains/example.com/pool/1.2.3.4",
    ),
    # --- V1 InboxReady & Monitoring (+4 HBLs) ---
    ("inboxready_domains", None, "GET", {}, f"{BASE}/v1/inboxready/domains"),
    ("inboxready_domains_verify", None, "POST", {}, f"{BASE}/v1/inboxready/domains/verify"),
    ("inboxready_ip_addresses", None, "GET", {}, f"{BASE}/v1/inboxready/ip_addresses"),
    (
        "inboxready_ip_addresses",
        None,
        "GET",
        {"ip": "1.2.3.4"},
        f"{BASE}/v1/inboxready/ip_addresses/1.2.3.4",
    ),
    ("monitoring_domains", None, "GET", {}, f"{BASE}/v1/monitoring/domains"),
    ("monitoring_domains_events", None, "GET", {}, f"{BASE}/v1/monitoring/domains/events"),
    (
        "monitoring_domains_blocklists",
        "example.com",
        "GET",
        {},
        f"{BASE}/v1/monitoring/domains/example.com/blocklists",
    ),
    (
        "monitoring_domains_events",
        "example.com",
        "GET",
        {},
        f"{BASE}/v1/monitoring/domains/example.com/events",
    ),
    ("monitoring_hbls", None, "GET", {}, f"{BASE}/v1/monitoring/hbls"),
    ("monitoring_hbls_events", None, "GET", {}, f"{BASE}/v1/monitoring/hbls/events"),
    # --- V1 Inspect ---
    ("inspect_accessibility", None, "POST", {}, f"{BASE}/v1/inspect/accessibility"),
    (
        "inspect_accessibility",
        None,
        "GET",
        {"id": "acc-1"},
        f"{BASE}/v1/inspect/accessibility/acc-1",
    ),
    ("inspect_analyze", None, "POST", {}, f"{BASE}/v1/inspect/analyze"),
    ("inspect_analyze_dictionary", None, "GET", {}, f"{BASE}/v1/inspect/analyze/dictionary"),
    ("inspect_analyze", None, "GET", {"test_id": "t-1"}, f"{BASE}/v1/inspect/analyze/t-1"),
    (
        "inspect_analyze",
        None,
        "POST",
        {"test_id": "t-1", "id": "res-1"},
        f"{BASE}/v1/inspect/analyze/t-1/resolve/res-1",
    ),
    (
        "inspect_analyze_versions",
        None,
        "GET",
        {"test_id": "t-1"},
        f"{BASE}/v1/inspect/analyze/t-1/versions",
    ),
    (
        "inspect_analyze_versions",
        None,
        "GET",
        {"test_id": "t-1", "version_id": "v-2"},
        f"{BASE}/v1/inspect/analyze/t-1/versions/v-2",
    ),
    ("inspect_images", None, "GET", {}, f"{BASE}/v1/inspect/images"),
    ("inspect_images_html_validate", None, "POST", {}, f"{BASE}/v1/inspect/images/html-validate"),
    ("inspect_images_upload", None, "POST", {}, f"{BASE}/v1/inspect/images/upload"),
    ("inspect_images", None, "GET", {"id": "img-1"}, f"{BASE}/v1/inspect/images/img-1"),
    (
        "inspect_images",
        None,
        "POST",
        {"id": "img-1", "optimize": True},
        f"{BASE}/v1/inspect/images/img-1/optimize",
    ),
    (
        "inspect_images",
        None,
        "GET",
        {"id": "img-1", "image_id": "opt-9"},
        f"{BASE}/v1/inspect/images/img-1/optimize/opt-9",
    ),
    (
        "inspect_images",
        None,
        "POST",
        {"id": "img-1", "reprocess": True},
        f"{BASE}/v1/inspect/images/img-1/reprocess",
    ),
    ("inspect_links", None, "GET", {}, f"{BASE}/v1/inspect/links"),
    ("inspect_links_html_validate", None, "POST", {}, f"{BASE}/v1/inspect/links/html-validate"),
    ("inspect_links", None, "GET", {"id": "lnk-1"}, f"{BASE}/v1/inspect/links/lnk-1"),
    (
        "inspect_links",
        None,
        "GET",
        {"id": "lnk-1", "csv": True},
        f"{BASE}/v1/inspect/links/lnk-1/csv",
    ),
    ("inspect_spam", None, "POST", {}, f"{BASE}/v1/inspect/spam"),
    ("inspect_spam_providers", None, "GET", {}, f"{BASE}/v1/inspect/spam/providers"),
    ("inspect_spam", None, "GET", {"spam_test_id": "sp-1"}, f"{BASE}/v1/inspect/spam/sp-1"),
    # --- V1 & V2 Preview ---
    ("preview_address", None, "GET", {}, f"{BASE}/v1/preview/address"),
    ("preview_sharing", None, "GET", {}, f"{BASE}/v1/preview/sharing"),
    (
        "preview_sharing_public",
        None,
        "GET",
        {"id": "pub-1"},
        f"{BASE}/v1/preview/sharing/public/pub-1",
    ),
    ("preview_sharing", None, "GET", {"test_id": "pt-1"}, f"{BASE}/v1/preview/sharing/pt-1"),
    (
        "preview_sharing_rotate",
        None,
        "POST",
        {"test_id": "pt-1"},
        f"{BASE}/v1/preview/sharing/pt-1/rotate",
    ),
    ("preview_tests", None, "GET", {}, f"{BASE}/v1/preview/tests"),
    ("preview_tests_clients", None, "GET", {}, f"{BASE}/v1/preview/tests/clients"),
    ("preview_tests", None, "GET", {"test_id": "pt-1"}, f"{BASE}/v1/preview/tests/pt-1"),
    (
        "preview_tests_content",
        None,
        "GET",
        {"test_id": "pt-1"},
        f"{BASE}/v1/preview/tests/pt-1/content",
    ),
    (
        "preview_tests_content",
        None,
        "GET",
        {"test_id": "pt-1", "content": "html"},
        f"{BASE}/v1/preview/tests/pt-1/content/html",
    ),
    (
        "preview_tests_results",
        None,
        "GET",
        {"test_id": "pt-1"},
        f"{BASE}/v1/preview/tests/pt-1/results",
    ),
    (
        "preview_tests_results_reprocess",
        None,
        "POST",
        {"test_id": "pt-1"},
        f"{BASE}/v1/preview/tests/pt-1/results/reprocess",
    ),
    ("preview_v2_address", None, "GET", {}, f"{BASE}/v2/preview/address"),
    ("preview_v2_tests", None, "GET", {}, f"{BASE}/v2/preview/tests"),
    ("preview_v2_tests", None, "GET", {"test_id": "pt-2"}, f"{BASE}/v2/preview/tests/pt-2"),
    (
        "preview_v2_tests_exports",
        None,
        "POST",
        {"test_id": "pt-2"},
        f"{BASE}/v2/preview/tests/pt-2/exports",
    ),
    (
        "preview_v2_tests_exports",
        None,
        "GET",
        {"test_id": "pt-2", "job_id": "job-9"},
        f"{BASE}/v2/preview/tests/pt-2/exports/job-9",
    ),
    (
        "preview_v2_tests_results",
        None,
        "GET",
        {"test_id": "pt-2", "client_id": "cli-3"},
        f"{BASE}/v2/preview/tests/pt-2/results/cli-3",
    ),
    # --- V1 & V2 ReputationAnalytics ---
    (
        "reputationanalytics_gpt_domains",
        None,
        "GET",
        {},
        f"{BASE}/v1/reputationanalytics/gpt/domains",
    ),
    (
        "reputationanalytics_gpt_domains",
        "example.com",
        "GET",
        {},
        f"{BASE}/v1/reputationanalytics/gpt/domains/example.com",
    ),
    (
        "reputationanalytics_gpt_domains_list",
        None,
        "GET",
        {},
        f"{BASE}/v1/reputationanalytics/gpt/domains_list",
    ),
    (
        "reputationanalytics_gpt_domainsfbl",
        None,
        "GET",
        {},
        f"{BASE}/v1/reputationanalytics/gpt/domainsfbl",
    ),
    (
        "reputationanalytics_gpt_domainsfbl",
        "example.com",
        "GET",
        {},
        f"{BASE}/v1/reputationanalytics/gpt/domainsfbl/example.com",
    ),
    ("reputationanalytics_snds", None, "GET", {}, f"{BASE}/v1/reputationanalytics/snds"),
    (
        "reputationanalytics_snds",
        None,
        "GET",
        {"ip": "1.2.3.4"},
        f"{BASE}/v1/reputationanalytics/snds/1.2.3.4",
    ),
    (
        "reputationanalytics_v2_gpt_compliances",
        None,
        "GET",
        {},
        f"{BASE}/v2/reputationanalytics/gpt/compliances",
    ),
    (
        "reputationanalytics_v2_gpt_compliances",
        "example.com",
        "GET",
        {},
        f"{BASE}/v2/reputationanalytics/gpt/compliances/example.com",
    ),
    # --- V1 & V2 Thresholds ---
    ("thresholds_alerts_send", None, "POST", {}, f"{BASE}/v1/thresholds/alerts/send"),
    (
        "thresholds_alerts_send",
        None,
        "GET",
        {"name": "bounce_rate"},
        f"{BASE}/v1/thresholds/alerts/send/bounce_rate",
    ),
    ("thresholds_hits", None, "GET", {}, f"{BASE}/v1/thresholds/hits"),
    ("thresholds_limits", None, "GET", {}, f"{BASE}/v1/thresholds/limits"),
    (
        "thresholds_limits",
        None,
        "GET",
        {"name": "bounce_rate"},
        f"{BASE}/v1/thresholds/limits/bounce_rate",
    ),
    ("thresholds_v2_limits", None, "GET", {}, f"{BASE}/v2/thresholds/limits"),
    (
        "thresholds_v2_limits",
        None,
        "GET",
        {"metric": "delivered"},
        f"{BASE}/v2/thresholds/limits/delivered",
    ),
    ("thresholds_v2_limits_primary", None, "GET", {}, f"{BASE}/v2/thresholds/limits-primary"),
    # --- V2 X509 ---
    ("x509", "example.com", "GET", {}, f"{BASE}/v2/x509/example.com"),
    ("x509_status", "example.com", "GET", {}, f"{BASE}/v2/x509/example.com/status"),
    ("domains_x509", "example.com", "GET", {}, f"{BASE}/v2/x509/example.com"),
    # --- V3 Address ---
    ("address_v3_validate", None, "GET", {}, f"{BASE}/v3/address/validate"),
    ("address_v3_private_validate", None, "GET", {}, f"{BASE}/v3/address/private/validate"),
    ("address_v3_parse", None, "GET", {}, f"{BASE}/v3/address/parse"),
    ("address_v3_private_parse", None, "GET", {}, f"{BASE}/v3/address/private/parse"),
    ("address_v3_public_threshold", None, "GET", {}, f"{BASE}/v3/address/public/threshold"),
    ("address_v3_platform_threshold", None, "GET", {}, f"{BASE}/v3/address/platform/threshold"),
    # --- V4 Address ---
    ("address_bulk", None, "GET", {"list_id": "list-1"}, f"{BASE}/v4/address/validate/bulk/list-1"),
    (
        "address_preview",
        None,
        "GET",
        {"list_id": "prev-1"},
        f"{BASE}/v4/address/validate/preview/prev-1",
    ),
    ("address_validate_jobs", None, "GET", {}, f"{BASE}/v4/address/validate/jobs"),
    # --- V3 Forwards, IP Warmups, IPs, IP Pools, Lists ---
    ("forwards", None, "GET", {}, f"{BASE}/v3/forwards"),
    ("forwards", None, "GET", {"id": "fwd-1"}, f"{BASE}/v3/forwards/fwd-1"),
    ("forwards", None, "DELETE", {"forward_id": "fwd-2"}, f"{BASE}/v3/forwards/fwd-2"),
    ("ip_warmups", None, "GET", {}, f"{BASE}/v3/ip_warmups"),
    ("ip_warmups", None, "GET", {"addr": "1.2.3.4"}, f"{BASE}/v3/ip_warmups/1.2.3.4"),
    ("ips_ip_band", None, "GET", {"addr": "1.2.3.4"}, f"{BASE}/v3/ips/1.2.3.4/ip_band"),
    ("ips_domain", "example.com", "GET", {}, f"{BASE}/v3/ips/domain/example.com"),
    ("ips", None, "GET", {"addr": "1.2.3.4"}, f"{BASE}/v3/ips/1.2.3.4"),
    (
        "ip_pools_delegate",
        None,
        "PUT",
        {"pool_id": "pool-1"},
        f"{BASE}/v3/ip_pools/pool-1/delegate",
    ),
    ("ip_pools_domains", None, "GET", {"pool_id": "pool-1"}, f"{BASE}/v3/ip_pools/pool-1/domains"),
    (
        "ip_pools",
        None,
        "DELETE",
        {"pool_id": "pool-1", "delegate": True},
        f"{BASE}/v3/ip_pools/pool-1/delegate",
    ),
    (
        "ip_pools",
        None,
        "GET",
        {"pool_id": "pool-1", "domains": True},
        f"{BASE}/v3/ip_pools/pool-1/domains",
    ),
    (
        "lists",
        None,
        "GET",
        {"list_address": "dev@example.com"},
        f"{BASE}/v3/lists/dev%40example.com",
    ),
    (
        "lists",
        None,
        "GET",
        {"list_address": "dev@example.com", "csv": True},
        f"{BASE}/v3/lists/dev%40example.com/members.csv",
    ),
    (
        "lists",
        None,
        "POST",
        {"list_id": "lst-1", "validate": True},
        f"{BASE}/v3/lists/lst-1/validate",
    ),
    # --- V3 & V4 Domains ---
    (
        "domains_messages",
        "example.com",
        "GET",
        {"storage_key": "key-123"},
        f"{BASE}/v3/domains/example.com/messages/key-123",
    ),
    ("domains_v4", None, "GET", {}, f"{BASE}/v4/domains"),
    ("domains_v4", "example.com", "GET", {}, f"{BASE}/v4/domains/example.com"),
    ("domains_v4", None, "GET", {"name": "example.com"}, f"{BASE}/v4/domains/example.com"),
    ("domains_v4_verify", "example.com", "POST", {}, f"{BASE}/v4/domains/example.com/verify"),
    (
        "domains_v4",
        "example.com",
        "POST",
        {"verify": True},
        f"{BASE}/v4/domains/example.com/verify",
    ),
    (
        "domains_authority_keys",
        None,
        "GET",
        {"authority_name": "auth.example.com"},
        f"{BASE}/v4/domains/auth.example.com/keys",
    ),
    (
        "domains_activate",
        None,
        "PUT",
        {"authority_name": "auth.example.com", "selector": "s1"},
        f"{BASE}/v4/domains/auth.example.com/keys/s1/activate",
    ),
    (
        "domains_deactivate",
        None,
        "PUT",
        {"authority_name": "auth.example.com", "selector": "s1"},
        f"{BASE}/v4/domains/auth.example.com/keys/s1/deactivate",
    ),
    # --- V3 & V4 Templates ---
    (
        "templates",
        "example.com",
        "POST",
        {"template_name": "welcome", "copy": True},
        f"{BASE}/v3/example.com/templates/welcome/copy",
    ),
    (
        "templates",
        "example.com",
        "PUT",
        {"template_name": "welcome", "new_template_name": "welcome2"},
        f"{BASE}/v3/example.com/templates/welcome/rename/welcome2",
    ),
    (
        "templates",
        "example.com",
        "GET",
        {"template_name": "welcome", "versions": True, "version_name": "v1"},
        f"{BASE}/v3/example.com/templates/welcome/versions/v1",
    ),
    (
        "templates",
        "example.com",
        "POST",
        {
            "template_name": "welcome",
            "versions": True,
            "version_name": "v1",
            "copy": True,
            "new_version_name": "v2",
        },
        f"{BASE}/v3/example.com/templates/welcome/versions/v1/copy/v2",
    ),
    (
        "templates",
        None,
        "POST",
        {"template_name": "welcome", "copy": True},
        f"{BASE}/v4/templates/welcome/copy",
    ),
    (
        "templates",
        None,
        "PUT",
        {"template_name": "welcome", "new_template_name": "welcome2"},
        f"{BASE}/v4/templates/welcome/rename/welcome2",
    ),
    # --- V4 Inbox Placement ---
    ("inbox_providers", None, "GET", {}, f"{BASE}/v4/inbox/providers"),
    ("inbox_results", None, "GET", {}, f"{BASE}/v4/inbox/results"),
    ("inbox_results_filters", None, "GET", {}, f"{BASE}/v4/inbox/results/_filters"),
    ("inbox_results_a", None, "GET", {}, f"{BASE}/v4/inbox/results/a"),
    ("inbox_results_a", None, "GET", {"attribute": "region"}, f"{BASE}/v4/inbox/results/a/region"),
    ("inbox_results", None, "GET", {"result_id": "res-1"}, f"{BASE}/v4/inbox/results/res-1"),
    ("inbox_seedlists", None, "GET", {}, f"{BASE}/v4/inbox/seedlists"),
    ("inbox_seedlists_filters", None, "GET", {}, f"{BASE}/v4/inbox/seedlists/_filters"),
    ("inbox_seedlists_a", None, "GET", {}, f"{BASE}/v4/inbox/seedlists/a"),
    ("inbox_seedlists_a", None, "GET", {"attribute": "isp"}, f"{BASE}/v4/inbox/seedlists/a/isp"),
    (
        "inbox_seedlists",
        None,
        "GET",
        {"address": "seed@example.com"},
        f"{BASE}/v4/inbox/seedlists/seed%40example.com",
    ),
    (
        "inbox_sharing_public",
        None,
        "GET",
        {"shareid": "sh-1"},
        f"{BASE}/v4/inbox/sharing/public/sh-1",
    ),
    ("inbox_sharing", None, "GET", {"result_id": "res-1"}, f"{BASE}/v4/inbox/sharing/res-1"),
    ("inbox_tests", None, "GET", {}, f"{BASE}/v4/inbox/tests"),
    (
        "inbox_tests",
        None,
        "GET",
        {"test_id": "t-1", "counters": True},
        f"{BASE}/v4/inbox/tests/t-1/counters",
    ),
    (
        "inbox_tests",
        None,
        "GET",
        {"test_id": "t-1", "checks": True, "address": "a@b.com"},
        f"{BASE}/v4/inbox/tests/t-1/checks/a%40b.com",
    ),
    # --- V5 Accounts, Subaccounts & Sandbox ---
    ("accounts", None, "GET", {}, f"{BASE}/v5/accounts"),
    ("accounts_features", None, "GET", {}, f"{BASE}/v5/accounts/features"),
    ("accounts_http_signing_key", None, "POST", {}, f"{BASE}/v5/accounts/http_signing_key"),
    ("accounts_limit_custom_enable", None, "PUT", {}, f"{BASE}/v5/accounts/limit/custom/enable"),
    ("accounts_limit_custom_monthly", None, "PUT", {}, f"{BASE}/v5/accounts/limit/custom/monthly"),
    (
        "accounts_resend_activation_email",
        None,
        "POST",
        {},
        f"{BASE}/v5/accounts/resend_activation_email",
    ),
    ("accounts_subaccounts", None, "GET", {}, f"{BASE}/v5/accounts/subaccounts"),
    (
        "accounts_subaccounts",
        None,
        "GET",
        {"subaccount_id": "sub-1"},
        f"{BASE}/v5/accounts/subaccounts/sub-1",
    ),
    (
        "accounts_subaccounts_disable",
        None,
        "POST",
        {"subaccount_id": "sub-1"},
        f"{BASE}/v5/accounts/subaccounts/sub-1/disable",
    ),
    (
        "accounts_subaccounts_enable",
        None,
        "POST",
        {"subaccount_id": "sub-1"},
        f"{BASE}/v5/accounts/subaccounts/sub-1/enable",
    ),
    (
        "accounts_subaccounts_features",
        None,
        "PUT",
        {"subaccount_id": "sub-1"},
        f"{BASE}/v5/accounts/subaccounts/sub-1/features",
    ),
    (
        "accounts_subaccounts_limit_custom_monthly",
        None,
        "PUT",
        {"subaccount_id": "sub-1"},
        f"{BASE}/v5/accounts/subaccounts/sub-1/limit/custom/monthly",
    ),
    ("subaccount_ip_pools_all", None, "GET", {}, f"{BASE}/v5/accounts/subaccounts/ip_pools/all"),
    (
        "accounts_subaccounts_ip_pools_all",
        None,
        "GET",
        {},
        f"{BASE}/v5/accounts/subaccounts/ip_pools/all",
    ),
    (
        "subaccount_ip_pool",
        None,
        "PUT",
        {"subaccount_id": "sub-1"},
        f"{BASE}/v5/accounts/subaccounts/sub-1/ip_pool",
    ),
    ("sandbox_auth_recipients", None, "GET", {}, f"{BASE}/v5/sandbox/auth_recipients"),
    (
        "sandbox_auth_recipients",
        None,
        "POST",
        {"email": "user@example.com"},
        f"{BASE}/v5/sandbox/auth_recipients/user%40example.com",
    ),
]


class TestOpenAPI265Parity:
    @pytest.mark.parametrize(
        ("route_key", "domain", "method", "kwargs", "expected_url"),
        OPENAPI_ROUTE_CASES,
    )
    def test_openapi_route_resolution(
        self,
        route_key: str,
        domain: str | None,
        method: str,
        kwargs: dict[str, Any],
        expected_url: str,
    ) -> None:
        assert _resolve(route_key, domain=domain, method=method, **kwargs) == expected_url

    def test_backward_compatible_existing_routes(self) -> None:
        assert (
            _resolve("messages", domain="example.com", method="POST")
            == f"{BASE}/v3/example.com/messages"
        )
        assert (
            _resolve("bounces", domain="example.com", method="GET")
            == f"{BASE}/v3/example.com/bounces"
        )
        assert (
            _resolve("domains", domain="example.com", method="GET")
            == f"{BASE}/v3/domains/example.com"
        )
        assert _resolve("addressvalidate", method="GET") == f"{BASE}/v4/address/validate"
        assert (
            _resolve("address_bulk", method="GET", list_name="l1")
            == f"{BASE}/v4/address/validate/bulk/l1"
        )
        assert _resolve("ips", method="GET", ip="1.2.3.4") == f"{BASE}/v3/ips/1.2.3.4"
        assert _resolve("ip_pools", method="GET", pool_id="p1") == f"{BASE}/v3/ip_pools/p1"

    def test_no_unexpected_exact_prefix_overlaps(self) -> None:
        overlap = set(routes.EXACT_ROUTES.keys()) & set(routes.PREFIX_ROUTES.keys())
        assert overlap == {"users"}

    def test_path_traversal_sanitized(self) -> None:
        with pytest.raises(ValueError):
            _resolve("dmarc_domains", domain="../etc", method="GET")
        with pytest.raises(ValueError):
            _resolve("domains_v4", domain="../etc", method="GET")
