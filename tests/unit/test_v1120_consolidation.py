"""Unit tests for v1.12.0 endpoint, handler, and consolidation helpers."""

from __future__ import annotations

import logging
import re
from types import SimpleNamespace

import pytest
import requests

from mailgun import endpoints as endpoints_mod
from mailgun.handlers.domains_handler import _build_domain_webhook_url
from mailgun.handlers.error_handler import ApiError


def test_lazy_handler_specs_and_module_getattr() -> None:
    expected = {
        "_lazy_domains": "handle_domains",
        "_lazy_domainlist": "handle_domainlist",
        "_lazy_dkimkeys": "handle_dkimkeys",
        "_lazy_sending_queues": "handle_sending_queues",
        "_lazy_mailboxes_credentials": "handle_mailboxes_credentials",
        "_lazy_webhooks": "handle_webhooks",
        "_lazy_bounces": "handle_bounces",
        "_lazy_unsubscribes": "handle_unsubscribes",
        "_lazy_whitelists": "handle_whitelists",
        "_lazy_complaints": "handle_complaints",
        "_lazy_resend_message": "handle_resend_message",
        "_lazy_ips": "handle_ips",
        "_lazy_ippools": "handle_ippools",
        "_lazy_tags": "handle_tags",
        "_lazy_routes": "handle_routes",
        "_lazy_lists": "handle_lists",
        "_lazy_templates": "handle_templates",
        "_lazy_address_validate": "handle_address_validate",
        "_lazy_inbox": "handle_inbox",
        "_lazy_metrics": "handle_metrics",
        "_lazy_bounce_classification": "handle_bounce_classification",
        "_lazy_users": "handle_users",
        "_lazy_keys": "handle_keys",
        "_lazy_default": "handle_default",
    }
    for attr_name, fn_name in expected.items():
        loader = getattr(endpoints_mod, attr_name)
        assert callable(loader)
        assert loader().__name__ == fn_name
    assert endpoints_mod.asyncio.sleep is not None
    with pytest.raises(AttributeError, match="no attribute 'missing_v1120_attr'"):
        _ = endpoints_mod.missing_v1120_attr


def test_base_endpoint_shared_helpers(caplog: pytest.LogCaptureFixture) -> None:
    base_cls = endpoints_mod.BaseEndpoint
    assert frozenset({429, 500, 502, 503, 504}) == base_cls._TRANSIENT_STATUS_CODES
    ep = base_cls({"base": "https://api.mailgun.net/v3", "keys": []}, {"X-Base": "1"}, None)
    assert ep._prepare_verb_headers({"headers": {"X-Custom": "2"}}, {"X-Override": "3"}) == {
        "X-Base": "1",
        "X-Override": "3",
    }
    with caplog.at_level(logging.INFO, logger="mailgun.endpoints"):
        body_sync = base_cls._dry_run_payload("post", "https://api.mailgun.net/v3/test")
        body_async = base_cls._dry_run_payload(
            "get", "https://api.mailgun.net/v3/test", is_async=True
        )
        assert body_sync == body_async == base_cls._DRY_RUN_BODY
        base_cls._log_retry_warning(
            503, 0.5, 0, 2, "https://api.mailgun.net/v3", is_transient_http=True
        )
        base_cls._log_retry_warning("err", 0.5, 0, 2, "https://api.mailgun.net/v3")
        base_cls._log_retry_warning("err", 0.5, 0, 2, "https://api.mailgun.net/v3", is_async=True)
        base_cls._log_terminal_transport_error(
            requests.Timeout("t"), "get", "https://api.mailgun.net/v3"
        )
        base_cls._log_terminal_transport_error(
            requests.ConnectionError("c"), "get", "https://api.mailgun.net/v3"
        )
        base_cls._log_terminal_transport_error(
            RuntimeError("x"), "get", "https://api.mailgun.net/v3"
        )
    with pytest.raises(ApiError, match=re.escape("HTTP 502 on GET https://api.mailgun.net/v3")):
        base_cls._raise_stream_http_error(
            RuntimeError("boom"),
            SimpleNamespace(status_code=502, url="https://api.mailgun.net/v3"),
        )


def test_build_domain_webhook_url_helper() -> None:
    with pytest.raises(ApiError, match="Domain is missing"):
        _build_domain_webhook_url(
            "https://api.mailgun.net/v3/domains", ["webhooks"], None, "get", None, None, {}
        )
    v3_url = _build_domain_webhook_url(
        "https://api.mailgun.net/v3/domains",
        ["webhooks", "clicked"],
        "example.com",
        "get",
        None,
        None,
        {},
        sanitized_domain=True,
    )
    assert v3_url == "https://api.mailgun.net/v3/domains/example.com/webhooks/clicked"
    v4_url = _build_domain_webhook_url(
        "https://api.mailgun.net/v3/domains",
        ["webhooks", "clicked"],
        "example.com",
        "post",
        {"event_types": ["clicked"]},
        None,
        {},
    )
    assert v4_url == "https://api.mailgun.net/v4/domains/example.com/webhooks"
