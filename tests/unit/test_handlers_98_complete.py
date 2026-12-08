"""Unit tests driving all mailgun/handlers/*.py modules to >=98.5% coverage."""

from __future__ import annotations

import pytest

from mailgun.handlers.default_handler import (
    _append_subsegment_with_id,
    _apply_subaccount_trailing,
    _insert_test_id,
    _interpolate_generic_token,
    _interpolate_single_token,
    _resolve_unconsumed_domain,
    handle_default,
)
from mailgun.handlers.domains_handler import (
    _append_ip_or_verify_suffix,
    _resolve_dkim_management_route,
    _resolve_special_domain_route,
    _resolve_x509_route,
    _sanitize_credential_login,
    _upgrade_v3_to_v4,
    _upgrade_webhook_base_url,
    handle_mailboxes_credentials,
    handle_sending_queues,
)
from mailgun.handlers.error_handler import ApiError, DeliverabilityError
from mailgun.handlers.ip_pools_handler import handle_ippools
from mailgun.handlers.mailinglists_handler import handle_lists
from mailgun.handlers.templates_handler import _resolve_templates_base


class TestDefaultHandler98:
    """Tests for uncovered branches in default_handler.py."""

    def test_interpolate_generic_token_and_name_token(self) -> None:
        consumed: set[str] = set()
        assert _interpolate_generic_token("{custom_id}", {"custom_id": "abc"}, consumed) == "abc"
        assert "custom_id" in consumed
        assert _interpolate_generic_token("{missing_id}", {}, consumed) == "{missing_id}"

        consumed_name: set[str] = set()
        val_kw, rem_dom = _interpolate_single_token(
            "{name}", "example.com", "example.com", {"name": "sub"}, consumed_name
        )
        assert val_kw == "sub"
        assert rem_dom == "example.com"
        assert "name" in consumed_name

        val_dom, rem_dom2 = _interpolate_single_token(
            "{name}", "example.com", "example.com", {}, set()
        )
        assert val_dom == "example.com"
        assert rem_dom2 is None

    def test_resolve_unconsumed_domain_from_kwargs(self) -> None:
        assert (
            _resolve_unconsumed_domain(None, {"domain_name": "mg.example.com"}, set())
            == "mg.example.com"
        )
        assert (
            _resolve_unconsumed_domain(None, {"domain_name": "mg.example.com"}, {"domain_name"})
            is None
        )

    def test_monitoring_blocklists_and_subaccount_actions(self) -> None:
        url = handle_default(
            {"base": "https://api.mailgun.net/v1/", "keys": ["monitoring"]},
            "example.com",
            "GET",
            blocklists=True,
        )
        assert url.endswith("/example.com/monitoring/blocklists")

        seg_keys: list[str] = []
        _append_subsegment_with_id(
            seg_keys, {"versions": True}, set(), "version_id", "versions", "versions"
        )
        assert seg_keys == ["versions"]

        keys = ["accounts", "subaccounts"]
        consumed: set[str] = set()
        assert (
            _apply_subaccount_trailing(keys, {"subaccount_id": "sub1", "enable": True}, consumed)
            is True
        )
        assert keys == ["accounts", "subaccounts", "sub1", "enable"]

    def test_test_id_subsegments_and_insert_fallback(self) -> None:
        url = handle_default(
            {"base": "https://api.mailgun.net/v1/", "keys": ["preview", "tests"]},
            None,
            "POST",
            test_id="t123",
            content=True,
            rotate=True,
            reprocess=True,
        )
        assert "/tests/t123/" in url
        assert "/content" in url
        assert "/rotate" in url
        assert "/results/reprocess" in url

        # _insert_test_id fallback when neither preview anchor nor inspect/analyze matches
        keys_other = ["custom", "route"]
        _insert_test_id(keys_other, "t999")
        assert keys_other == ["custom", "route", "t999"]


class TestDomainsAndOtherHandlers98:
    """Tests for uncovered branches in domains, error, ip_pools, mailinglists, templates handlers."""

    def test_domains_x509_dkim_and_v4_upgrade(self) -> None:
        with pytest.raises(ApiError, match="Domain is missing"):
            _resolve_x509_route(["x509"], "https://api.mailgun.net/v1/domains", None, {})

        x509_url = _resolve_x509_route(
            ["x509"], "https://api.mailgun.net/v1/domains", "example.com", {"status": True}
        )
        assert x509_url == "https://api.mailgun.net/v1/x509/example.com/status"

        with pytest.raises(ApiError, match="Domain is missing"):
            _resolve_dkim_management_route(
                ["dkim_management", "rotation"], "https://api.mailgun.net/v1/domains", None
            )

        dkim_url = _resolve_special_domain_route(
            ["dkim", "management", "domains", "rotation"],
            "https://api.mailgun.net/v1/domains",
            "example.com",
            {},
        )
        assert dkim_url == "https://api.mailgun.net/v1/dkim_management/domains/example.com/rotation"

        assert _upgrade_v3_to_v4("https://api.mailgun.net/v3") == "https://api.mailgun.net/v4"
        assert _upgrade_v3_to_v4("https://api.mailgun.net/v2") == "https://api.mailgun.net/v2"

        _, upgraded_base, _ = _upgrade_webhook_base_url(
            ["webhooks"],
            "https://api.mailgun.net/v3/domains",
            "POST",
            {"event_types": ["delivered"]},
            None,
            {},
        )
        assert "/v4/" in upgraded_base

        assert _sanitize_credential_login("alice@example.com", "example.com") == "alice"
        assert _sanitize_credential_login("alice@other.com", "example.com") == "alice@other.com"

        with pytest.raises(ApiError, match="Verify option should be True"):
            _append_ip_or_verify_suffix(
                "https://api.mailgun.net/v3/domains/example.com", [], {"verify": False}
            )

    def test_sending_queues_and_mailboxes_credentials(self) -> None:
        q_url = handle_sending_queues(
            {"base": "https://api.mailgun.net/v3/domains", "keys": ["sending_queues"]},
            "example.com",
            "GET",
        )
        assert q_url == "https://api.mailgun.net/v3/example.com/sending_queues"

        q_fallback = handle_sending_queues(
            {"base": "https://api.mailgun.net/v3/other", "keys": ["other"]},
            "example.com",
            "GET",
        )
        assert q_fallback == "https://api.mailgun.net/v3/other"

        with pytest.raises(ApiError, match="Domain is missing"):
            handle_mailboxes_credentials(
                {"base": "https://api.mailgun.net/v3/domains", "keys": ["credentials"]},
                None,
                "GET",
            )

        mb_no_keys = handle_mailboxes_credentials(
            {"base": "https://api.mailgun.net/v3/domains", "keys": ["domains"]},
            None,
            "GET",
        )
        assert mb_no_keys == "https://api.mailgun.net/v3/domains"

    def test_error_ip_pools_mailinglist_and_templates(self) -> None:
        # DeliverabilityError without issues list
        err = DeliverabilityError(75.0, [])
        assert "Please fix" not in str(err)

        # ip_pools_handler without pool_id (multi-segment ip_pools route)
        pool_url = handle_ippools(
            {"base": "https://api.mailgun.net/v1/", "keys": ["ip_pools", "ips"]},
            None,
            "GET",
        )
        assert pool_url == "https://api.mailgun.net/v1/ip_pools/ips"

        # mailinglists_handler validate=True with no list_id/address falls through to default
        ml_url = handle_lists(
            {"base": "https://api.mailgun.net/v3/", "keys": ["lists"]},
            None,
            "GET",
            validate=True,
        )
        assert ml_url == "https://api.mailgun.net/v3/lists"

        # templates_handler _resolve_templates_base without trailing slash
        assert (
            _resolve_templates_base("https://api.mailgun.net/v4", "/templates", "example.com")
            == "https://api.mailgun.net/v3/example.com/templates"
        )
        assert (
            _resolve_templates_base("https://api.mailgun.net/v3", "/templates", None)
            == "https://api.mailgun.net/v4/templates"
        )
