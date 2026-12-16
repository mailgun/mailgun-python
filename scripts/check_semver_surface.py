"""Audit 1.x SemVer public API compatibility surface for mailgun-python."""

from __future__ import annotations

import argparse
import importlib
import inspect
import json
import sys
from pathlib import Path
from typing import Final


ROOT_DIR: Final[Path] = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

V1111_REQUIRED_EXPORTS: Final[frozenset[str]] = frozenset(
    {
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
    },
)

REQUIRED_INIT_PARAMS: Final[dict[str, tuple[str, ...]]] = {
    "Client": ("self", "auth", "trust_env", "user_agent", "warn_unclosed", "ssl_context"),
    "AsyncClient": ("self", "auth", "trust_env", "user_agent", "warn_unclosed", "ssl_context"),
    "Endpoint": ("self", "url", "headers", "auth", "session", "timeout", "dry_run"),
    "AsyncEndpoint": ("self", "url", "headers", "auth", "client", "timeout", "dry_run"),
    "Config": ("self", "api_url", "dry_run", "retry_policy", "user_agent"),
}


def run_semver_audit() -> list[str]:
    """Run all 1.x SemVer compatibility checks.

    Returns:
        List of compatibility error strings (empty when passing).
    """
    import mailgun  # ruff: ignore[import-outside-top-level]
    from mailgun.client import AsyncClient, BaseClient, Client  # ruff: ignore[import-outside-top-level]
    from mailgun.config import Config, RetryPolicy  # ruff: ignore[import-outside-top-level]
    from mailgun.endpoints import (  # ruff: ignore[import-outside-top-level]
        AsyncEndpoint,
        BaseEndpoint,
        Endpoint,
    )
    from mailgun.handlers.error_handler import (  # ruff: ignore[import-outside-top-level]
        ApiError,
        DeliverabilityError,
        MailgunTimeoutError,
        RouteNotFoundError,
        UploadError,
    )

    errors: list[str] = []

    missing_exports = sorted(V1111_REQUIRED_EXPORTS - set(mailgun.__all__))
    if missing_exports:
        errors.append(f"mailgun.__all__ missing v1.11.1 exports: {missing_exports}")
    errors.extend(
        f"mailgun.{sym} failed to resolve"
        for sym in V1111_REQUIRED_EXPORTS
        if not hasattr(mailgun, sym)
    )

    classes: dict[str, type[object]] = {
        "Client": Client,
        "AsyncClient": AsyncClient,
        "Endpoint": Endpoint,
        "AsyncEndpoint": AsyncEndpoint,
        "Config": Config,
    }
    for cls_name, expected_params in REQUIRED_INIT_PARAMS.items():
        sig = inspect.signature(classes[cls_name].__init__)
        missing_params = [p for p in expected_params if p not in sig.parameters]
        if missing_params:
            errors.append(f"{cls_name}.__init__ missing params: {missing_params}")

    errors.extend(
        f"{cls.__name__} must define __slots__"
        for cls in (
            BaseClient,
            Client,
            AsyncClient,
            BaseEndpoint,
            Endpoint,
            AsyncEndpoint,
            Config,
            RetryPolicy,
        )
        if "__slots__" not in cls.__dict__
    )

    if not issubclass(ApiError, Exception):
        errors.append("ApiError must subclass Exception")
    if not issubclass(MailgunTimeoutError, (ApiError, TimeoutError)):
        errors.append("MailgunTimeoutError must subclass (ApiError, TimeoutError)")
    errors.extend(
        f"{err_cls.__name__} must subclass ApiError"
        for err_cls in (DeliverabilityError, RouteNotFoundError, UploadError)
        if not issubclass(err_cls, ApiError)
    )

    errors.extend(
        f"Missing typing artifact: {rel}"
        for rel in ("mailgun/py.typed", "mailgun/client.pyi", "mailgun/endpoints.pyi")
        if not (ROOT_DIR / rel).is_file()
    )

    routes = importlib.import_module("mailgun.routes")
    errors.extend(
        f"mailgun.routes.{attr} must be non-empty"
        for attr in ("EXACT_ROUTES", "PREFIX_ROUTES", "DOMAIN_ENDPOINTS", "ROUTE_ALIASES")
        if not getattr(routes, attr, None)
    )
    if not callable(getattr(routes, "get_deprecated_regexes", None)):
        errors.append("mailgun.routes.get_deprecated_regexes must be callable")

    return errors


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for SemVer 1.x compatibility surface check.

    Returns:
        0 if compatible, 1 if breaking drift is detected.
    """
    parser = argparse.ArgumentParser(description="Check 1.x SemVer API surface compatibility.")
    parser.add_argument("--check", action="store_true", help="Exit non-zero on failure.")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output.")
    args = parser.parse_args(argv)

    errors = run_semver_audit()
    ok = not errors
    if args.as_json:
        sys.stdout.write(json.dumps({"ok": ok, "errors": errors}, indent=2) + "\n")
    elif ok:
        sys.stdout.write("SemVer 1.x surface audit passed.\n")
    else:
        for err in errors:
            sys.stderr.write(f"ERROR: {err}\n")
    if args.check or not ok:
        return 0 if ok else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
