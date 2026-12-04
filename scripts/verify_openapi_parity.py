#!/usr/bin/env python3
# ruff: file-ignore[module-import-not-at-top-of-file]
"""Verify Mailgun SDK OpenAPI route parity, dry-run Client resolution, and SemVer invariants.

Supports both full local OpenAPI verification (265 unique paths / 411 operations across
``mailgun.json``, ``inboxready.json``, ``openapi-final.json``, and
``openapi-validate-final.json``) and ``--allow-missing-specs`` mode for remote CI
using the built-in representative v1-v5 manifest and SemVer contract checks.
"""

from __future__ import annotations

import argparse
import importlib
import json
import os
import sys
import warnings
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any, Final, cast


REPO_ROOT: Final[Path] = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from mailgun import routes
from mailgun.client import AsyncClient, BaseClient, Client
from mailgun.config import Config
from mailgun.testing import MockEndpoint, MockMailgunClient, MockResponse


def _default_specs_dir() -> Path:
    env_dir = os.environ.get("MAILGUN_OPENAPI_SPECS_DIR")
    if env_dir:
        return Path(env_dir)
    release_docs = REPO_ROOT.parent / "release-docs-mailgun-python"
    if release_docs.is_dir():
        return release_docs
    return REPO_ROOT.parent / "target-mailgun-python-folder"


DEFAULT_SPECS_DIR: Final[Path] = _default_specs_dir()
SPEC_CANDIDATE_GROUPS: Final[tuple[tuple[str, ...], ...]] = (
    ("mailgun.json",),
    ("inboxready.json",),
    ("openapi-final (2).json", "openapi-final-2.json", "openapi-final.json"),
    ("openapi-validate-final (1).json", "openapi-validate-final.json"),
)
SPEC_FILENAMES: Final[tuple[str, ...]] = (
    "mailgun.json",
    "inboxready.json",
    "openapi-final (2).json",
    "openapi-validate-final (1).json",
)
HTTP_METHODS: Final[frozenset[str]] = frozenset(
    {"get", "post", "put", "patch", "delete", "head", "options"},
)
EXPECTED_UNIQUE_PATHS: Final[int] = 265
EXPECTED_UNIQUE_OPS: Final[int] = 411
HTTP_OK: Final[int] = 200
BASE_URL: Final[str] = "https://api.mailgun.net"
_SEG_MIN_DOMAIN_SCOPED: Final[int] = 3


@dataclass(frozen=True, slots=True)
class ManifestProbe:
    """Representative OpenAPI endpoint probe verified via ``Client(..., dry_run=True)``."""

    version: str
    route_key: str
    method: str
    domain: str | None
    kwargs: dict[str, Any]
    expected_url: str


BUILTIN_OPENAPI_MANIFEST: Final[tuple[ManifestProbe, ...]] = (
    # --- v1 ---
    ManifestProbe("v1", "alerts_email_test", "POST", None, {}, f"{BASE_URL}/v1/alerts/email/test"),
    ManifestProbe(
        "v1",
        "alerts_settings_webhooks_signing_key",
        "PUT",
        None,
        {},
        f"{BASE_URL}/v1/alerts/settings/webhooks/signing_key",
    ),
    ManifestProbe("v1", "analytics_metrics", "POST", None, {}, f"{BASE_URL}/v1/analytics/metrics"),
    ManifestProbe("v1", "dkim", "GET", None, {}, f"{BASE_URL}/v1/dkim/keys"),
    ManifestProbe(
        "v1",
        "dkim_management_rotation",
        "PUT",
        "example.com",
        {},
        f"{BASE_URL}/v1/dkim_management/domains/example.com/rotation",
    ),
    ManifestProbe(
        "v1",
        "dmarc_domains",
        "GET",
        "example.com",
        {"source": "google"},
        f"{BASE_URL}/v1/dmarc/domains/example.com/s/google",
    ),
    ManifestProbe(
        "v1",
        "dynamic_pools_v1_domains",
        "GET",
        None,
        {},
        f"{BASE_URL}/v1/dynamic_pools/domains",
    ),
    ManifestProbe(
        "v1",
        "inboxready_ip_addresses",
        "GET",
        None,
        {"ip": "1.2.3.4"},
        f"{BASE_URL}/v1/inboxready/ip_addresses/1.2.3.4",
    ),
    ManifestProbe(
        "v1",
        "inspect_links_html_validate",
        "POST",
        None,
        {},
        f"{BASE_URL}/v1/inspect/links/html-validate",
    ),
    ManifestProbe("v1", "keys", "GET", None, {}, f"{BASE_URL}/v1/keys"),
    ManifestProbe(
        "v1", "maverick_score_total", "GET", None, {}, f"{BASE_URL}/v1/maverick-score/total"
    ),
    ManifestProbe("v1", "monitoring_hbls", "GET", None, {}, f"{BASE_URL}/v1/monitoring/hbls"),
    ManifestProbe(
        "v1", "preview_tests", "GET", None, {"test_id": "t-1"}, f"{BASE_URL}/v1/preview/tests/t-1"
    ),
    ManifestProbe(
        "v1",
        "reputationanalytics_gpt_domains_list",
        "GET",
        None,
        {},
        f"{BASE_URL}/v1/reputationanalytics/gpt/domains_list",
    ),
    ManifestProbe("v1", "thresholds_limits", "GET", None, {}, f"{BASE_URL}/v1/thresholds/limits"),
    ManifestProbe("v1", "account_webhooks", "GET", None, {}, f"{BASE_URL}/v1/webhooks"),
    # --- v2 ---
    ManifestProbe(
        "v2",
        "bounce_classification",
        "POST",
        None,
        {},
        f"{BASE_URL}/v2/bounce-classification/metrics",
    ),
    ManifestProbe("v2", "ip_whitelist", "GET", None, {}, f"{BASE_URL}/v2/ip_whitelist"),
    ManifestProbe(
        "v2",
        "preview_v2_tests_exports",
        "POST",
        None,
        {"test_id": "t-2"},
        f"{BASE_URL}/v2/preview/tests/t-2/exports",
    ),
    ManifestProbe(
        "v2",
        "reputationanalytics_v2_gpt_compliances",
        "GET",
        "example.com",
        {},
        f"{BASE_URL}/v2/reputationanalytics/gpt/compliances/example.com",
    ),
    ManifestProbe("v2", "spamtraps", "GET", None, {}, f"{BASE_URL}/v2/spamtraps"),
    ManifestProbe(
        "v2", "thresholds_v2_limits", "GET", None, {}, f"{BASE_URL}/v2/thresholds/limits"
    ),
    ManifestProbe(
        "v2",
        "thresholds_v2_limits_primary",
        "GET",
        None,
        {},
        f"{BASE_URL}/v2/thresholds/limits-primary",
    ),
    ManifestProbe("v2", "x509", "GET", "example.com", {}, f"{BASE_URL}/v2/x509/example.com"),
    ManifestProbe(
        "v2", "x509_status", "GET", "example.com", {}, f"{BASE_URL}/v2/x509/example.com/status"
    ),
    # --- v3 ---
    ManifestProbe(
        "v3", "messages", "POST", "example.com", {}, f"{BASE_URL}/v3/example.com/messages"
    ),
    ManifestProbe(
        "v3", "mimemessage", "POST", "example.com", {}, f"{BASE_URL}/v3/example.com/messages.mime"
    ),
    ManifestProbe("v3", "bounces", "GET", "example.com", {}, f"{BASE_URL}/v3/example.com/bounces"),
    ManifestProbe(
        "v3", "complaints", "GET", "example.com", {}, f"{BASE_URL}/v3/example.com/complaints"
    ),
    ManifestProbe(
        "v3", "unsubscribes", "GET", "example.com", {}, f"{BASE_URL}/v3/example.com/unsubscribes"
    ),
    ManifestProbe(
        "v3", "whitelists", "GET", "example.com", {}, f"{BASE_URL}/v3/example.com/whitelists"
    ),
    ManifestProbe(
        "v3", "envelopes", "DELETE", "example.com", {}, f"{BASE_URL}/v3/example.com/envelopes"
    ),
    ManifestProbe("v3", "events", "GET", "example.com", {}, f"{BASE_URL}/v3/example.com/events"),
    ManifestProbe("v3", "domains", "GET", "example.com", {}, f"{BASE_URL}/v3/domains/example.com"),
    ManifestProbe(
        "v3",
        "domains_dynamic_pools_assignable",
        "GET",
        None,
        {},
        f"{BASE_URL}/v3/domains/dynamic_pools/assignable",
    ),
    ManifestProbe(
        "v3",
        "domains_all_dynamic_pools_enroll",
        "POST",
        None,
        {},
        f"{BASE_URL}/v3/domains/all/dynamic_pools/enroll",
    ),
    ManifestProbe(
        "v3",
        "dynamic_pools",
        "PATCH",
        None,
        {"pool_name": "pool-a"},
        f"{BASE_URL}/v3/dynamic_pools/pool-a",
    ),
    ManifestProbe("v3", "forwards", "GET", None, {"id": "fwd-1"}, f"{BASE_URL}/v3/forwards/fwd-1"),
    ManifestProbe(
        "v3", "ips_ip_band", "GET", None, {"addr": "1.2.3.4"}, f"{BASE_URL}/v3/ips/1.2.3.4/ip_band"
    ),
    ManifestProbe(
        "v3", "ips_domain", "PATCH", "example.com", {}, f"{BASE_URL}/v3/ips/domain/example.com"
    ),
    ManifestProbe(
        "v3",
        "ip_pools",
        "GET",
        None,
        {"pool_id": "pool-1", "domains": True},
        f"{BASE_URL}/v3/ip_pools/pool-1/domains",
    ),
    ManifestProbe(
        "v3", "ip_warmups", "GET", None, {"addr": "1.2.3.4"}, f"{BASE_URL}/v3/ip_warmups/1.2.3.4"
    ),
    ManifestProbe(
        "v3",
        "lists",
        "GET",
        None,
        {"list_address": "dev@example.com"},
        f"{BASE_URL}/v3/lists/dev%40example.com",
    ),
    ManifestProbe("v3", "routes", "GET", None, {}, f"{BASE_URL}/v3/routes"),
    ManifestProbe("v3", "routes_match", "GET", None, {}, f"{BASE_URL}/v3/routes/match"),
    ManifestProbe(
        "v3",
        "templates",
        "GET",
        "example.com",
        {"template_name": "welcome"},
        f"{BASE_URL}/v3/example.com/templates/welcome",
    ),
    ManifestProbe(
        "v3",
        "address_v3_public_threshold",
        "GET",
        None,
        {},
        f"{BASE_URL}/v3/address/public/threshold",
    ),
    # --- v4 ---
    ManifestProbe("v4", "addressvalidate", "GET", None, {}, f"{BASE_URL}/v4/address/validate"),
    ManifestProbe(
        "v4",
        "address_bulk",
        "GET",
        None,
        {"list_id": "list-1"},
        f"{BASE_URL}/v4/address/validate/bulk/list-1",
    ),
    ManifestProbe(
        "v4",
        "address_preview",
        "GET",
        None,
        {"list_id": "prev-1"},
        f"{BASE_URL}/v4/address/validate/preview/prev-1",
    ),
    ManifestProbe(
        "v4", "domains_v4", "GET", "example.com", {}, f"{BASE_URL}/v4/domains/example.com"
    ),
    ManifestProbe(
        "v4",
        "domains_v4_verify",
        "POST",
        "example.com",
        {},
        f"{BASE_URL}/v4/domains/example.com/verify",
    ),
    ManifestProbe(
        "v4",
        "domains_authority_keys",
        "GET",
        None,
        {"authority_name": "auth.example.com"},
        f"{BASE_URL}/v4/domains/auth.example.com/keys",
    ),
    ManifestProbe("v4", "domainlist", "GET", None, {}, f"{BASE_URL}/v4/domains"),
    ManifestProbe("v4", "inbox_providers", "GET", None, {}, f"{BASE_URL}/v4/inbox/providers"),
    ManifestProbe(
        "v4", "inbox_results_filters", "GET", None, {}, f"{BASE_URL}/v4/inbox/results/_filters"
    ),
    ManifestProbe(
        "v4", "inbox_seedlists_filters", "GET", None, {}, f"{BASE_URL}/v4/inbox/seedlists/_filters"
    ),
    ManifestProbe("v4", "account_templates", "GET", None, {}, f"{BASE_URL}/v4/templates"),
    # --- v5 ---
    ManifestProbe("v5", "accounts", "GET", None, {}, f"{BASE_URL}/v5/accounts"),
    ManifestProbe(
        "v5",
        "accounts_http_signing_key",
        "POST",
        None,
        {},
        f"{BASE_URL}/v5/accounts/http_signing_key",
    ),
    ManifestProbe(
        "v5",
        "accounts_resend_activation_email",
        "POST",
        None,
        {},
        f"{BASE_URL}/v5/accounts/resend_activation_email",
    ),
    ManifestProbe(
        "v5",
        "accounts_subaccounts",
        "GET",
        None,
        {"subaccount_id": "sub-1"},
        f"{BASE_URL}/v5/accounts/subaccounts/sub-1",
    ),
    ManifestProbe(
        "v5",
        "subaccount_ip_pools_all",
        "GET",
        None,
        {},
        f"{BASE_URL}/v5/accounts/subaccounts/ip_pools/all",
    ),
    ManifestProbe(
        "v5",
        "subaccount_ip_pool",
        "PUT",
        None,
        {"subaccount_id": "sub-1"},
        f"{BASE_URL}/v5/accounts/subaccounts/sub-1/ip_pool",
    ),
    ManifestProbe(
        "v5",
        "sandbox_auth_recipients",
        "GET",
        None,
        {},
        f"{BASE_URL}/v5/sandbox/auth_recipients",
    ),
    ManifestProbe("v5", "users", "GET", None, {"user_id": "u-1"}, f"{BASE_URL}/v5/users/u-1"),
    ManifestProbe("v5", "users", "GET", None, {"user_id": "me"}, f"{BASE_URL}/v5/users/me"),
)

_REQUIRED_PUBLIC_EXPORTS: Final[tuple[str, ...]] = (
    "ApiError",
    "AsyncClient",
    "Client",
    "DeliverabilityError",
    "MailgunMessageBuilder",
    "MailgunTemplateBuilder",
    "MailgunTimeoutError",
    "MockEndpoint",
    "MockMailgunClient",
    "MockResponse",
    "RouteNotFoundError",
    "UploadError",
    "WebhookVerificationError",
    "__version__",
    "parse_webhook_event",
    "verify_webhook_payload",
    "verify_webhook_signature",
)


def _resolve_specs_dir(cli_specs_dir: Path | None) -> Path:
    if cli_specs_dir is not None:
        return cli_specs_dir
    env_dir = os.environ.get("MAILGUN_OPENAPI_SPECS_DIR") or os.environ.get("MAILGUN_OPENAPI_DIR")
    if env_dir:
        return Path(env_dir)
    return _default_specs_dir()


def _resolve_spec_files(specs_dir: Path) -> tuple[list[Path], list[str]]:
    resolved: list[Path] = []
    missing: list[str] = []
    for candidates in SPEC_CANDIDATE_GROUPS:
        match = next(
            (specs_dir / name for name in candidates if (specs_dir / name).is_file()), None
        )
        if match is not None:
            resolved.append(match)
        else:
            missing.append(candidates[-1])
    return resolved, missing


def _invoke_dry_run_probe(client: Client, probe: ManifestProbe) -> tuple[bool, str]:
    endpoint = getattr(client, probe.route_key)
    method_map = {
        "GET": endpoint.get,
        "POST": endpoint.create,
        "PUT": endpoint.put,
        "PATCH": endpoint.patch,
        "DELETE": endpoint.delete,
    }
    caller = method_map[probe.method]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        response = caller(domain=probe.domain, **probe.kwargs)
    status = int(getattr(response, "status_code", 0))
    actual_url = str(getattr(response, "url", ""))
    if status != HTTP_OK or actual_url != probe.expected_url:
        return False, (
            f"{probe.route_key} ({probe.method}): expected status={HTTP_OK} url={probe.expected_url!r}, "
            f"got status={status} url={actual_url!r}"
        )
    return True, actual_url


def verify_builtin_manifest() -> dict[str, Any]:
    """Verify the built-in representative v1-v5 manifest using ``Client(..., dry_run=True)``.

    Returns:
        dict[str, Any]: Manifest verification summary including versions covered and errors.
    """
    errors: list[str] = []
    versions_seen: set[str] = set()
    with Client(auth=("api", "key-test"), dry_run=True) as client:
        for probe in BUILTIN_OPENAPI_MANIFEST:
            versions_seen.add(probe.version)
            ok, detail = _invoke_dry_run_probe(client, probe)
            if not ok:
                errors.append(detail)
    return {
        "total_probes": len(BUILTIN_OPENAPI_MANIFEST),
        "versions_covered": sorted(versions_seen),
        "passed": len(BUILTIN_OPENAPI_MANIFEST) - len(errors),
        "errors": errors,
    }


def verify_semver_invariants() -> dict[str, Any]:
    """Verify SemVer public API contract and regression invariants.

    Returns:
        dict[str, Any]: SemVer check summary with invariant list and any errors.
    """
    errors: list[str] = []
    checks_run: list[str] = []

    # 1. Public exports in mailgun.__all__
    checks_run.append("mailgun_public_exports")
    mailgun_pkg = importlib.import_module("mailgun")
    missing_exports = [name for name in _REQUIRED_PUBLIC_EXPORTS if name not in mailgun_pkg.__all__]
    if missing_exports:
        errors.append(f"Missing required exports in mailgun.__all__: {missing_exports}")
    errors.extend(
        f"Symbol {name!r} listed in mailgun.__all__ is not importable"
        for name in mailgun_pkg.__all__
        if not hasattr(mailgun_pkg, name)
    )

    # 2. Client/AsyncClient & MockMailgunClient signature/lifecycle parity
    checks_run.append("client_mock_parity")
    if not issubclass(Client, BaseClient) or not issubclass(AsyncClient, BaseClient):
        errors.append("Client and AsyncClient must inherit from BaseClient")

    mock = MockMailgunClient(
        auth=("api", "key-test"),
        trust_env=False,
        user_agent="mailgun-parity/1.0",
        warn_unclosed=False,
    )
    patch_resp = mock.routes.patch(data={"priority": 1})
    if patch_resp.status_code != HTTP_OK or mock.sent_requests[-1]["method"] != "PATCH":
        errors.append("MockMailgunClient.routes.patch parity check failed")
    if (
        mock.trust_env is not False
        or mock.user_agent != "mailgun-parity/1.0"
        or mock.warn_unclosed is not False
    ):
        errors.append("MockMailgunClient constructor parity fields mismatch")

    with Client(
        auth=("api", "key-test"),
        trust_env=False,
        user_agent="mailgun-parity/1.0",
        warn_unclosed=False,
        dry_run=True,
    ) as dry_client:
        if dry_client.config.user_agent != "mailgun-parity/1.0":
            errors.append("Client did not propagate user_agent to Config")

    # 3. Immutable route registries and expected overlap
    checks_run.append("immutable_route_registries")
    registries: tuple[tuple[str, object], ...] = (
        ("EXACT_ROUTES", routes.EXACT_ROUTES),
        ("PREFIX_ROUTES", routes.PREFIX_ROUTES),
        ("DOMAIN_ALIASES", routes.DOMAIN_ALIASES),
        ("DOMAIN_ENDPOINTS", routes.DOMAIN_ENDPOINTS),
        ("ROUTE_ALIASES", routes.ROUTE_ALIASES),
    )
    for name, registry in registries:
        if not isinstance(registry, MappingProxyType):
            errors.append(f"routes.{name} must be an immutable MappingProxyType")

    overlap = set(routes.EXACT_ROUTES.keys()) & set(routes.PREFIX_ROUTES.keys())
    if overlap != {"users"}:
        errors.append(f"Unexpected EXACT_ROUTES/PREFIX_ROUTES overlap: {sorted(overlap)}")

    # 4. Bug #40 (/v3/v3 duplication) & v1.11.0 routing invariants
    checks_run.append("url_normalization_and_routing_invariants")
    cfg_v3 = Config(api_url="https://api.mailgun.net/v3")
    msg_url, _ = cfg_v3["messages"]
    if msg_url["base"] != "https://api.mailgun.net/v3/":
        errors.append(
            f"Expected normalized base https://api.mailgun.net/v3/, got {msg_url['base']!r}"
        )

    cfg = Config()
    _, bc_headers = cfg["bounce_classification"]
    if bc_headers.get("Content-Type") != "application/json":
        errors.append("bounce_classification missing Content-Type: application/json header")

    pv2_url, _ = cfg["preview_v2_tests"]
    if "/v2/" not in pv2_url["base"]:
        errors.append(f"preview_v2_tests shadowed away from v2: {pv2_url['base']!r}")

    rep2_url, _ = cfg["reputationanalytics_v2_gpt_compliances"]
    if "/v2/" not in rep2_url["base"]:
        errors.append(f"reputationanalytics_v2 shadowed away from v2: {rep2_url['base']!r}")

    errors.extend(
        f"{mock_cls!r} must be a valid type"
        for mock_cls in cast("tuple[object, ...]", (MockEndpoint, MockResponse))
        if not isinstance(mock_cls, type)
    )

    return {
        "checks_run": checks_run,
        "passed": not errors,
        "errors": errors,
    }


def _build_route_index() -> dict[tuple[str, str], list[str]]:
    index: dict[tuple[str, str], list[str]] = {}
    for key, (ver, keys) in routes.EXACT_ROUTES.items():
        index.setdefault((ver, keys[0]), []).append(key)
    for key, (ver, _suffix, override) in routes.PREFIX_ROUTES.items():
        seg = override or key
        index.setdefault((ver, seg), []).append(key)
    return index


def _is_domain_scoped_covered(segs: list[str], cfg: Config) -> bool:
    if len(segs) < _SEG_MIN_DOMAIN_SCOPED:
        return False
    sub = segs[2]
    norm = sub.replace(".", "_").replace("-", "_")
    if norm == "messages_mime":
        norm = "mimemessage"
    elif norm == "tag":
        norm = "tags"
    elif norm == "aggregates":
        norm = "stats"
    try:
        _ = cfg[norm]
    except KeyError:
        return False
    return True


def _load_openapi_corpus(
    specs_dir: Path,
) -> tuple[dict[str, dict[str, int]], dict[str, set[str]], dict[str, str]]:
    per_file: dict[str, dict[str, int]] = {}
    unique_paths: dict[str, set[str]] = {}
    path_specs: dict[str, str] = {}
    resolved_files, missing_files = _resolve_spec_files(specs_dir)
    if missing_files:
        msg = f"Missing OpenAPI spec files in {specs_dir}: {missing_files}"
        raise FileNotFoundError(msg)
    for spec_path in resolved_files:
        payload = json.loads(spec_path.read_text(encoding="utf-8"))
        paths_obj = payload.get("paths", {})
        file_ops = 0
        for path, item in paths_obj.items():
            if not isinstance(item, dict):
                continue
            methods = {m.upper() for m in item if m.lower() in HTTP_METHODS}
            file_ops += len(methods)
            unique_paths.setdefault(path, set()).update(methods)
            path_specs.setdefault(path, spec_path.name)
        per_file[spec_path.name] = {"paths": len(paths_obj), "ops": file_ops}
    return per_file, unique_paths, path_specs


def _classify_spec_paths(unique_paths: dict[str, set[str]]) -> tuple[int, int, list[str]]:
    cfg = Config()
    route_index = _build_route_index()
    deprecated_regexes = tuple(routes.get_deprecated_regexes().keys())

    active_covered = 0
    deprecated_covered = 0
    uncovered_paths: list[str] = []

    for path in sorted(unique_paths):
        segs = [s for s in path.split("/") if s]
        if len(segs) < 2:  # ruff: ignore[magic-value-comparison]
            uncovered_paths.append(path)
            continue
        ver, res = segs[0], segs[1]
        covered = (
            _is_domain_scoped_covered(segs, cfg)
            if res.startswith("{")
            else (ver, res) in route_index
        )
        if covered:
            active_covered += 1
        elif any(rx.search(path) for rx in deprecated_regexes):
            deprecated_covered += 1
        else:
            uncovered_paths.append(path)
    return active_covered, deprecated_covered, uncovered_paths


def _sample_param_value(param_name: str) -> str:
    if "domain" in param_name:
        return "example.com"
    if "address" in param_name or "email" in param_name:
        return "user@example.com"
    if "ip" in param_name or "addr" in param_name:
        return "1.2.3.4"
    return f"sample-{param_name}"


def _resolve_manifest_route_key(
    segs: list[str],
    cfg: Config,
    route_index: dict[tuple[str, str], list[str]],
) -> str:
    ver, res = segs[0], segs[1]
    if res.startswith("{"):
        sub = segs[2] if len(segs) >= _SEG_MIN_DOMAIN_SCOPED else res
        norm = sub.replace(".", "_").replace("-", "_")
        alias_map = {"messages_mime": "mimemessage", "tag": "tags", "aggregates": "stats"}
        return alias_map.get(norm, norm)
    if (ver, res) in route_index:
        static_segs = [
            s.replace("-", "_").replace(".", "_") for s in segs[1:] if not s.startswith("{")
        ]
        for k in range(len(static_segs), 0, -1):
            candidate = "_".join(static_segs[:k])
            try:
                _ = cfg[candidate]
            except KeyError:
                continue
            return candidate
        return route_index[ver, res][0]
    return res.replace("-", "_").replace(".", "_")


def _build_path_operations(
    path_template: str,
    methods: set[str],
    spec_name: str,
    cfg: Config,
    route_index: dict[tuple[str, str], list[str]],
) -> list[dict[str, Any]]:
    segs = [s for s in path_template.split("/") if s]
    version = segs[0] if segs else ""
    domain: str | None = None
    call_kwargs: dict[str, str] = {}
    expected_segs: list[str] = [version] if version else []
    for seg in segs[1:]:
        if seg.startswith("{") and seg.endswith("}"):
            param_name = seg[1:-1]
            val = _sample_param_value(param_name)
            if param_name in {"domain", "domain_name"} and domain is None:
                domain = val
            else:
                call_kwargs[param_name] = val
            expected_segs.append(val)
        else:
            expected_segs.append(seg)
    expected_path = "/" + "/".join(expected_segs)
    route_key = _resolve_manifest_route_key(segs, cfg, route_index) if len(segs) >= 2 else ""  # ruff: ignore[magic-value-comparison]
    return [
        {
            "spec": spec_name,
            "path_template": path_template,
            "method": method,
            "version": version,
            "route_key": route_key,
            "domain": domain,
            "call_kwargs": call_kwargs,
            "expected_path": expected_path,
        }
        for method in sorted(methods)
    ]


def build_openapi_operations_manifest(specs_dir: Path) -> dict[str, Any]:
    """Build a concrete manifest of all OpenAPI path/method operations for contract tests.

    Args:
        specs_dir: Directory containing the 4 Mailgun OpenAPI JSON specifications.

    Returns:
        dict[str, Any]: Manifest containing counts and concrete operation entries.
    """
    _per_file, unique_paths, path_specs = _load_openapi_corpus(specs_dir)
    cfg = Config()
    route_index = _build_route_index()
    operations: list[dict[str, Any]] = []

    for path_template in sorted(unique_paths):
        operations.extend(
            _build_path_operations(
                path_template,
                unique_paths[path_template],
                path_specs[path_template],
                cfg,
                route_index,
            ),
        )

    return {
        "specs_dir": specs_dir.name,
        "unique_paths": len(unique_paths),
        "unique_operations": len(operations),
        "operations": operations,
    }


def verify_openapi_specs(specs_dir: Path) -> dict[str, Any]:
    """Parse all OpenAPI JSON specs in ``specs_dir`` and verify 100% route coverage.

    Args:
        specs_dir: Directory containing the 4 Mailgun OpenAPI JSON specifications.

    Returns:
        dict[str, Any]: Detailed spec counts, coverage totals, and any uncovered errors.
    """
    per_file, unique_paths, _path_specs = _load_openapi_corpus(specs_dir)
    active_covered, deprecated_covered, uncovered_paths = _classify_spec_paths(unique_paths)

    unique_path_count = len(unique_paths)
    unique_op_count = sum(len(methods) for methods in unique_paths.values())

    errors: list[str] = []
    if unique_path_count < EXPECTED_UNIQUE_PATHS:
        errors.append(
            f"Expected at least {EXPECTED_UNIQUE_PATHS} unique OpenAPI paths, found {unique_path_count}",
        )
    if unique_op_count < EXPECTED_UNIQUE_OPS:
        errors.append(
            f"Expected at least {EXPECTED_UNIQUE_OPS} unique OpenAPI operations, found {unique_op_count}",
        )
    if uncovered_paths:
        errors.append(f"Uncovered OpenAPI paths: {uncovered_paths}")

    return {
        "status": "verified" if not errors else "failed",
        "specs_dir": str(specs_dir),
        "files": per_file,
        "unique_paths": unique_path_count,
        "unique_operations": unique_op_count,
        "active_covered_paths": active_covered,
        "deprecated_covered_paths": deprecated_covered,
        "uncovered_paths": uncovered_paths,
        "errors": errors,
    }


def run_verification(
    *,
    specs_dir: Path | None = None,
    allow_missing_specs: bool = False,
) -> tuple[int, dict[str, Any]]:
    """Run built-in manifest, SemVer invariants, and optional full OpenAPI spec verification.

    Args:
        specs_dir: Optional directory containing OpenAPI JSON specs.
        allow_missing_specs: If True, do not fail when OpenAPI spec files are absent.

    Returns:
        tuple[int, dict[str, Any]]: Process exit code (`0` on success, `1` on failure) and report dict.
    """
    resolved_dir = _resolve_specs_dir(specs_dir)
    _resolved_files, missing_files = _resolve_spec_files(resolved_dir)

    manifest_report = verify_builtin_manifest()
    semver_report = verify_semver_invariants()

    if missing_files:
        specs_report: dict[str, Any] = {
            "status": "skipped_missing" if allow_missing_specs else "missing_error",
            "specs_dir": str(resolved_dir),
            "missing_files": missing_files,
            "errors": (
                []
                if allow_missing_specs
                else [
                    (
                        f"Missing OpenAPI spec files in {resolved_dir}: {missing_files}. "
                        "Pass --allow-missing-specs to verify built-in manifest only."
                    ),
                ]
            ),
        }
    else:
        specs_report = verify_openapi_specs(resolved_dir)

    all_errors = (
        list(manifest_report["errors"])
        + list(semver_report["errors"])
        + list(specs_report["errors"])
    )
    ok = not all_errors
    report: dict[str, Any] = {
        "ok": ok,
        "allow_missing_specs": allow_missing_specs,
        "builtin_manifest": manifest_report,
        "semver_invariants": semver_report,
        "openapi_specs": specs_report,
    }
    return (0 if ok else 1), report


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for OpenAPI parity and SemVer verification.

    Returns:
        int: Process exit code (`0` on pass, `1` on failure).
    """
    parser = argparse.ArgumentParser(
        description="Verify Mailgun SDK OpenAPI route parity and SemVer invariants.",
    )
    parser.add_argument(
        "--specs-dir",
        type=Path,
        default=None,
        help="Path to directory containing Mailgun OpenAPI JSON specifications.",
    )
    parser.add_argument(
        "--allow-missing-specs",
        action="store_true",
        help="Allow missing external OpenAPI spec files (still verifies built-in v1-v5 manifest & SemVer).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="emit_json",
        help="Emit machine-readable JSON verification report.",
    )
    parser.add_argument(
        "--export-manifest",
        type=Path,
        default=None,
        help="Optional output path to write the full OpenAPI operations manifest JSON.",
    )
    args = parser.parse_args(argv)

    if args.export_manifest is not None:
        resolved_dir = _resolve_specs_dir(args.specs_dir)
        manifest_data = build_openapi_operations_manifest(resolved_dir)
        args.export_manifest.parent.mkdir(parents=True, exist_ok=True)
        args.export_manifest.write_text(
            json.dumps(manifest_data, indent=2) + "\n",
            encoding="utf-8",
        )

    exit_code, report = run_verification(
        specs_dir=args.specs_dir,
        allow_missing_specs=bool(args.allow_missing_specs),
    )

    if args.emit_json:
        sys.stdout.write(json.dumps(report, indent=2) + "\n")
    else:
        manifest = report["builtin_manifest"]
        semver = report["semver_invariants"]
        specs = report["openapi_specs"]
        sys.stdout.write(
            f"Built-in manifest: {manifest['passed']}/{manifest['total_probes']} passed "
            f"(versions: {', '.join(manifest['versions_covered'])})\n",
        )
        sys.stdout.write(
            f"SemVer invariants: {'PASS' if semver['passed'] else 'FAIL'} "
            f"({len(semver['checks_run'])} checks)\n",
        )
        if specs["status"] == "verified":
            sys.stdout.write(
                f"OpenAPI specs: {specs['unique_paths']} unique paths / "
                f"{specs['unique_operations']} ops "
                f"(active={specs['active_covered_paths']}, "
                f"deprecated={specs['deprecated_covered_paths']}, "
                f"uncovered={len(specs['uncovered_paths'])})\n",
            )
        else:
            sys.stdout.write(f"OpenAPI specs: {specs['status']} ({specs['specs_dir']})\n")
        for err in manifest["errors"] + semver["errors"] + specs.get("errors", []):
            sys.stderr.write(f"ERROR: {err}\n")

    return exit_code


if __name__ == "__main__":
    sys.exit(main())
