"""Unit tests for v1.12.0 endpoint, handler, and consolidation helpers."""

from __future__ import annotations

import asyncio
import logging
import re
import tomllib
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import urlparse

import pytest
import requests

from mailgun import _json as mg_json
from mailgun import endpoints as endpoints_mod
from mailgun.builders import MailgunMessageBuilder, MailgunTemplateBuilder
from mailgun.config import Config
from mailgun.handlers.domains_handler import _build_domain_webhook_url
from mailgun.handlers.error_handler import ApiError
from mailgun.security import SecurityGuard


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
    if not pkg_dir.is_dir():
        assert endpoints_mod.__file__ is not None
        pkg_dir = Path(endpoints_mod.__file__).resolve().parent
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

    allowed_link_hosts = {"pypi.org", "github.com"}
    for line in badge_lines:
        label_and_img, sep_outer, target_part = line.rpartition(")](")
        assert sep_outer, f"Invalid badge syntax: {line}"
        assert label_and_img.startswith("[![")
        assert target_part.endswith(")"), f"Invalid badge syntax: {line}"
        _, sep_inner, img_url = label_and_img.partition("](")
        assert sep_inner, f"Invalid badge syntax: {line}"
        target = target_part.removesuffix(")")

        parsed_img = urlparse(img_url)
        assert parsed_img.scheme == "https"
        assert parsed_img.netloc == "img.shields.io"

        if target.startswith("#"):
            assert target[1:] in headings
        else:
            parsed_target = urlparse(target)
            assert parsed_target.scheme == "https"
            assert parsed_target.netloc in allowed_link_hosts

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


def test_endpoints_lazy_asyncio_and_unknown_attr(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delitem(endpoints_mod.__dict__, "asyncio", raising=False)
    resolved = endpoints_mod.asyncio
    assert resolved is asyncio
    assert endpoints_mod.__dict__["asyncio"] is asyncio
    assert callable(resolved.sleep)
    with pytest.raises(AttributeError, match="has no attribute 'missing_v1120_attr'"):
        _ = endpoints_mod.missing_v1120_attr


def test_build_path_from_keys_edge_cases() -> None:
    build_path: Any = endpoints_mod.build_path_from_keys
    empty_tuple: tuple[str, ...] = ()
    assert build_path(None) == ""
    assert build_path([]) == ""
    assert build_path(empty_tuple) == ""
    assert build_path(k for k in empty_tuple) == ""
    assert build_path(k for k in ("domains", "example.com")) == "/domains/example.com"
    assert build_path([0]) == "/0"
    assert build_path(["domains", None, "  ", "webhooks"]) == "/domains/webhooks"


def test_packaging_and_security_docs_v1120() -> None:
    root = Path(__file__).resolve().parents[2]
    pyproject = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    requires = pyproject["build-system"]["requires"]
    assert any(req.replace(" ", "") == "setuptools-scm>=8.0" for req in requires)

    meta_path = root / "conda.recipe" / "meta.yaml"
    security_path = root / "SECURITY.md"
    if not (root / ".git").exists() and (not meta_path.is_file() or not security_path.is_file()):
        pytest.skip("Repository root metadata files are absent in isolated package test dir")

    meta_text = meta_path.read_text(encoding="utf-8")
    assert "{% if pretend_ver or git_tag %}" in meta_text
    assert "from_recipe_dir=True" in meta_text
    assert "permit_undefined_jinja=True" in meta_text
    assert "'0.0.0.dev0'" in meta_text
    assert r"__version__(?:\s*:\s*str)?\s*=\s*['\"]([^'\"]+)['\"]" in meta_text

    source_section = meta_text.partition("source_files:")[2].partition("requires:")[0]
    source_items = [
        line.strip().removeprefix("- ").strip()
        for line in source_section.splitlines()
        if line.strip().startswith("- ")
    ]
    assert "Makefile" in source_items
    assert "README.md" in source_items

    security_text = security_path.read_text(encoding="utf-8")
    table_rows = {
        tuple(cell.strip() for cell in line.strip().strip("|").split("|"))
        for line in security_text.splitlines()
        if line.lstrip().startswith("|")
    }
    assert ("1.12.x", ":white_check_mark:") in table_rows
    assert ("1.11.x", ":white_check_mark:") in table_rows
    assert ("< 1.11.0", ":x:") in table_rows


def test_empty_and_hostless_urls_fail_closed_and_parity() -> None:
    for empty_or_hostless in ("", "   ", "https:///path"):
        with pytest.raises(ValueError, match=r"Security Alert: Missing hostname in URL\."):
            SecurityGuard.sanitize_api_url(empty_or_hostless)
        with pytest.raises(ValueError, match=r"Security Alert: Missing hostname in URL\."):
            SecurityGuard.validate_mailgun_url(empty_or_hostless)

    with pytest.raises(ValueError, match=r"Security Alert: Missing hostname in URL\."):
        Config(api_url="   ")

    default_cfg = Config(api_url="")
    assert default_cfg.api_url == Config.DEFAULT_API_URL

    assert SecurityGuard.sanitize_api_url("http://[::1]:8080/") == "http://[::1]:8080"
    assert SecurityGuard.validate_mailgun_url("http://[::1]:8080/v3") == "http://[::1]:8080/v3"
    assert Config(api_url="http://[::1]:8080").api_url == "http://[::1]:8080"

    assert (
        SecurityGuard.sanitize_api_url("HTTPS://API.MAILGUN.NET/v3/")
        == "HTTPS://API.MAILGUN.NET/v3"
    )
    assert (
        SecurityGuard.validate_mailgun_url("HTTPS://API.MAILGUN.NET/v3")
        == "HTTPS://API.MAILGUN.NET/v3"
    )
    assert Config(api_url="HTTPS://API.MAILGUN.NET").api_url == "HTTPS://API.MAILGUN.NET"


def test_publish_workflow_stages_only_on_push_and_paginates_releases() -> None:
    root = Path(__file__).resolve().parents[2]
    publish_path = root / ".github" / "workflows" / "publish.yml"
    if not publish_path.is_file():
        pytest.skip("GitHub workflow file absent in isolated package test dir")

    publish_text = publish_path.read_text(encoding="utf-8")
    _, sep, stage_and_rest = publish_text.partition("  stage-github-release:")
    assert sep, "stage-github-release job missing from publish.yml"
    stage_block = stage_and_rest.partition("\n  publish:")[0]

    if_match = re.search(r"^\s+if:\s*(.+)$", stage_block, flags=re.MULTILINE)
    assert if_match is not None
    if_expr = if_match.group(1)
    assert "github.event_name == 'push' &&" in if_expr
    assert "startsWith(github.ref, 'refs/tags/v')" in if_expr

    assert "gh api --paginate" in stage_block
    assert "releases?per_page=100" in stage_block
    assert "per_page=30" not in stage_block
    assert "jq -sc 'first // empty'" in stage_block
