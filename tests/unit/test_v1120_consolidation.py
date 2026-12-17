"""Unit tests for v1.12.0 endpoint, handler, and consolidation helpers."""

from __future__ import annotations

import logging
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
import requests

from mailgun import _json as mg_json
from mailgun import endpoints as endpoints_mod
from mailgun.builders import MailgunMessageBuilder, MailgunTemplateBuilder
from mailgun.config import Config
from mailgun.handlers.domains_handler import _build_domain_webhook_url
from mailgun.handlers.error_handler import ApiError
from mailgun.security import SecurityGuard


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


def test_unified_url_guards_config_builders_pydantic_and_stubs(tmp_path: Path) -> None:
    assert SecurityGuard.sanitize_api_url("http://[::1]:8080/") == "http://[::1]:8080"
    assert SecurityGuard.validate_mailgun_url("http://[::1]:8080/v3") == "http://[::1]:8080/v3"
    assert SecurityGuard.sanitize_api_url("api.mailgun.net/v3/") == "https://api.mailgun.net/v3"
    for bad in ("https://user@api.mailgun.net/v3", "ftp://api.mailgun.net", "http://evil.com"):
        with pytest.raises(ValueError):
            SecurityGuard.sanitize_api_url(bad)
        with pytest.raises(ValueError):
            SecurityGuard.validate_mailgun_url(bad)

    cfg = Config()
    assert "domains_webhooks" in cfg.available_endpoints
    with pytest.raises(KeyError, match="domains_webhooks"):
        _ = cfg["unknown_route_v1120"]

    sample = tmp_path / "note.txt"
    sample.write_bytes(b"ok")
    msg_data, msg_files = (
        MailgunMessageBuilder("from@example.com")
        .add_custom_variable("meta", {"k": 1})
        .set_template_variables({"name": "Ada"})
        .set_recipient_variables({"a@example.com": {"id": 1}})
        .attach_file(sample, safe_base_dir=None)
        .build()
    )
    assert msg_data["v:meta"] == '{"k":1}'
    assert msg_data["t:variables"] == '{"name":"Ada"}'
    assert msg_data["recipient-variables"] == '{"a@example.com":{"id":1}}'
    assert msg_files is not None
    assert len(msg_files) == 1
    tpl = MailgunTemplateBuilder().set_headers({"Subject": "Hi"}).build()
    assert tpl["headers"] == '{"Subject":"Hi"}'

    pytest.importorskip("pydantic")
    from mailgun.ext.pydantic.models import SendMessageSchema

    schema = SendMessageSchema(
        to="u@example.com", from_="s@example.com", text="ok", custom_params={"t:tracking": "yes"}
    )
    assert schema.to_mailgun_payload()["t:tracking"] == "yes"

    pkg_dir = Path(__file__).resolve().parents[2] / "mailgun"
    for stub_name in ("client.pyi", "endpoints.pyi"):
        content = (pkg_dir / stub_name).read_text(encoding="utf-8")
        assert "_httpx2_mod" not in content
        assert "import httpx2" not in content
        assert "httpx2: Any" in content


def test_readme_badges_anchors_and_makefile() -> None:
    root = Path(__file__).resolve().parents[2]
    readme = (root / "README.md").read_text(encoding="utf-8")
    headings = {
        re.sub(r"[^a-z0-9 -]", "", m.group(1).lower()).replace(" ", "-")
        for m in re.finditer(r"^#{1,6}\s+(.+)$", readme, flags=re.MULTILINE)
    }
    badge_lines = [line for line in readme.splitlines() if line.startswith("[![")]
    assert len(badge_lines) == 17
    for line in badge_lines:
        assert "https://img.shields.io/" in line
        _, _, target = line.rpartition("](")
        target = target.removesuffix(")")
        if target.startswith("#"):
            assert target[1:] in headings
        else:
            assert target.startswith("https://")
    for banned in ("WebhookEvent", "parse_webhook_batch", "3.14t"):
        assert banned not in readme

    makefile = (root / "Makefile").read_text(encoding="utf-8")
    for required in (
        "all:",
        "clean:",
        "test:",
        "lint:",
        "typecheck:",
        "check-stubs:",
        "check-hygiene:",
    ):
        assert required in makefile
    for stale in ("twine upload", "lint-black", "docconvert", "-dev-dev", "check_openvex.py"):
        assert stale not in makefile


def test_json_dumps_falls_back_when_orjson_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    def _boom(*_args: object, **_kwargs: object) -> bytes:
        raise TypeError("overflow")

    stub_orjson = SimpleNamespace(
        OPT_NON_STR_KEYS=1,
        OPT_SORT_KEYS=2,
        dumps=_boom,
        loads=lambda raw: {"raw": raw},
    )
    monkeypatch.setattr(mg_json, "_orjson", stub_orjson)
    assert mg_json.dumps({"b": 1}, sort_keys=True) == '{"b":1}'
    assert mg_json.loads("ok") == {"raw": "ok"}
