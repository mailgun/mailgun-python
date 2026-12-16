from __future__ import annotations

import math
import random
import sys
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from enum import StrEnum
from functools import lru_cache
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Final, NoReturn
from urllib.parse import urlparse

from mailgun import routes
from mailgun.logger import get_logger
from mailgun.security import SecurityGuard


try:
    from mailgun._version import __version__
except ImportError:
    __version__ = "0.0.0-unknown"


if TYPE_CHECKING:
    from collections.abc import Mapping


logger = get_logger(__name__)


def _raise_invalid_endpoint(clean_key: str) -> NoReturn:
    available = sorted(
        set(routes.EXACT_ROUTES) | set(routes.PREFIX_ROUTES) | set(routes.ROUTE_ALIASES)
    )
    msg = f"Invalid API endpoint requested: {clean_key}. Available endpoints: {', '.join(available)}"
    raise KeyError(msg)


@lru_cache(maxsize=256)
def _get_cached_route_data(clean_key: str) -> dict[str, Any]:
    """Apply internal cached routing logic.

    Uses only hashable types (str) as arguments to avoid TypeError.

    Args:
        clean_key: The sanitized endpoint key.

    Returns:
        A dictionary containing versioning and path data for the route.
    """
    # Resolve virtual property aliases before processing, but keep domains_webhooks
    # on the domain-scoped router so domainless calls fail fast.
    if clean_key == "domains_webhooks":
        return {"type": "domain", "parts": ("domains", "webhooks")}
    clean_key = routes.ROUTE_ALIASES.get(clean_key, clean_key)

    if clean_key in routes.EXACT_ROUTES:
        version, route_keys = routes.EXACT_ROUTES[clean_key]
        return {"version": version, "keys": tuple(route_keys)}

    route_parts = clean_key.split("_")
    if any(not part for part in route_parts):
        _raise_invalid_endpoint(clean_key)

    # Intercept domain endpoints BEFORE the prefix router swallows them!
    # This ensures Config._resolve_domains_route is triggered to apply DOMAIN_ALIASES.
    if route_parts[0] == "domains":
        return {"type": "domain", "parts": tuple(route_parts)}

    # Longest-prefix matching across underscore-delimited route segments
    for idx in range(len(route_parts), 0, -1):
        prefix = "_".join(route_parts[:idx])
        if prefix in routes.PREFIX_ROUTES:
            version, suffix, key_override = routes.PREFIX_ROUTES[prefix]
            first_key = key_override or prefix
            return {
                "version": version,
                "suffix": suffix,
                "keys": (first_key, *route_parts[idx:]),
            }

    # Explicitly reject typo'd endpoints and provide available options for DX
    _raise_invalid_endpoint(clean_key)


class APIVersion(StrEnum):
    """Constants for Mailgun API versions."""

    V1 = "v1"
    V2 = "v2"
    V3 = "v3"
    V4 = "v4"
    V5 = "v5"


class RetryPolicy:
    """Deterministic exponential backoff engine."""

    _MAX_RETRIES_CAP: Final[int] = 20

    __slots__ = (
        "base_delay",
        "max_delay",
        "max_retries",
        "max_retry_after",
        "respect_retry_after",
    )

    def __init__(
        self,
        max_retries: int = 3,
        base_delay: float = 1.0,
        max_delay: float = 10.0,
        *,
        respect_retry_after: bool = True,
        max_retry_after: float = 60.0,
    ) -> None:
        """Initialize the RetryPolicy engine.

        Args:
            max_retries: The maximum number of retry attempts (0..20; >20 clamped to 20).
            base_delay: The base multiplier for exponential backoff in seconds.
            max_delay: The absolute maximum delay cap in seconds.
            respect_retry_after: Whether to parse and respect Retry-After headers.
            max_retry_after: Maximum delay cap in seconds when honoring Retry-After.

        Raises:
            ValueError: If ``max_retries`` or ``max_retry_after`` is negative.
        """
        if max_retries < 0:
            msg = "max_retries must be non-negative."
            raise ValueError(msg)
        if not math.isfinite(base_delay) or base_delay < 0:
            msg = "base_delay must be a finite non-negative number."
            raise ValueError(msg)
        if not math.isfinite(max_delay) or max_delay < 0:
            msg = "max_delay must be a finite non-negative number."
            raise ValueError(msg)
        if not math.isfinite(max_retry_after) or max_retry_after < 0:
            msg = "max_retry_after must be a finite non-negative number."
            raise ValueError(msg)
        max_retries = min(max_retries, self._MAX_RETRIES_CAP)

        self.max_retries: Final = max_retries
        self.base_delay: Final = float(base_delay)
        self.max_delay: Final = float(max_delay)
        self.respect_retry_after: Final = respect_retry_after
        self.max_retry_after: Final = float(max_retry_after)

    def parse_retry_after(self, header_value: str | None) -> float | None:
        """Parse a numeric or HTTP-date ``Retry-After`` header, clamped to ``[0, max_retry_after]``.

        Args:
            header_value: Raw ``Retry-After`` header string, or None.

        Returns:
            Clamped delay in seconds, or None if missing or unparsable.
        """
        if header_value is None:
            return None
        raw = str(header_value).strip()
        if not raw:
            return None

        try:
            seconds = float(raw)
        except ValueError:
            # Non-numeric Retry-After value; continue to HTTP-date parsing
            pass
        else:
            if math.isnan(seconds) or math.isinf(seconds):
                return None
            return min(max(0.0, seconds), self.max_retry_after)

        try:
            dt = parsedate_to_datetime(raw)
        except (TypeError, ValueError, OverflowError, IndexError):
            return None
        if dt is None:
            return None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        delta = (dt - datetime.now(UTC)).total_seconds()
        return min(max(0.0, delta), self.max_retry_after)

    def calculate_delay(self, attempt: int) -> float:
        """Calculates exponential backoff with random jitter to prevent collisions.

        Args:
            attempt: The current retry attempt number (0-indexed).

        Returns:
            A float representing the sleep delay in seconds before the next attempt.
        """
        backoff = min(self.max_delay, self.base_delay * (2**attempt))
        return random.uniform(0, backoff)  # ruff: ignore[suspicious-non-cryptographic-random-usage]


class Config:
    """Configuration engine for the Mailgun API client.

    Using a data-driven routing approach.
    """

    __slots__ = ("_baked_urls", "api_url", "dry_run", "ex_handler", "retry_policy", "user_agent")

    DEFAULT_API_URL: Final[str] = "https://api.mailgun.net"
    USER_AGENT: Final[str] = f"mailgun-api-python/{__version__}"

    # Use Mapping to denote read-only dictionary-like structures
    _HEADERS_BASE: Final[Mapping[str, str]] = MappingProxyType({"User-agent": USER_AGENT})
    _HEADERS_JSON: Final[Mapping[str, str]] = MappingProxyType(
        {"User-agent": USER_AGENT, "Content-Type": "application/json"},
    )

    # --- ENCAPSULATED ROUTING REGISTRIES ---
    _DOMAINS_RESOURCE: Final[str] = "domains"

    # Mapping[str, Any] is used because the values in routes vary in structure
    _EXACT_ROUTES: Final[Mapping[str, Any]] = routes.EXACT_ROUTES
    _PREFIX_ROUTES: Final[Mapping[str, Any]] = routes.PREFIX_ROUTES
    _DOMAIN_ALIASES: Final[Mapping[str, str]] = routes.DOMAIN_ALIASES

    _DOMAIN_ENDPOINTS: Final[Mapping[str, tuple[str, ...]]] = routes.DOMAIN_ENDPOINTS
    _V1_ENDPOINTS: Final[frozenset[str]] = frozenset(routes.DOMAIN_ENDPOINTS["v1"])
    _V2_ENDPOINTS: Final[frozenset[str]] = frozenset(routes.DOMAIN_ENDPOINTS.get("v2", []))
    _V3_ENDPOINTS: Final[frozenset[str]] = frozenset(routes.DOMAIN_ENDPOINTS["v3"])
    _V4_ENDPOINTS: Final[frozenset[str]] = frozenset(routes.DOMAIN_ENDPOINTS.get("v4", []))
    _DOMAIN_ENDPOINT_VERSIONS: Final[tuple[tuple[APIVersion, frozenset[str]], ...]] = (
        (APIVersion.V1, _V1_ENDPOINTS),
        (APIVersion.V2, _V2_ENDPOINTS),
        (APIVersion.V4, _V4_ENDPOINTS),
        (APIVersion.V3, _V3_ENDPOINTS),
    )

    _audit_hook_enabled: bool = False

    def __init__(
        self,
        api_url: str | None = None,
        *,
        dry_run: bool = False,
        retry_policy: RetryPolicy | None = None,
        user_agent: str | None = None,
    ) -> None:
        """Initialize the configuration engine.

        Args:
            api_url: Optional custom base URL for the Mailgun API.
            dry_run: Prevents network execution and intercepts requests locally.
            retry_policy: Optional custom RetryPolicy instance.
            user_agent: Optional custom User-Agent prefix validated against header injection.
        """
        self.ex_handler: bool = True

        self.dry_run: bool = dry_run
        self.retry_policy: RetryPolicy = retry_policy or RetryPolicy()

        clean_ua: str | None = None
        if user_agent is not None:
            stripped_ua = str(user_agent).strip()
            if stripped_ua:
                SecurityGuard.sanitize_headers({"User-Agent": stripped_ua})
                clean_ua = stripped_ua
        self.user_agent: str | None = clean_ua

        base_url_input: str = api_url or self.DEFAULT_API_URL
        self.api_url: str = self._normalize_api_url(base_url_input)

        self._baked_urls: Final[dict[str, str]] = {
            ver.value: f"{self.api_url}/{ver.value}" for ver in APIVersion
        }

    @staticmethod
    def _normalize_api_url(raw_url: str) -> str:
        """Validates and normalizes the base API URL.

        Ensures no explicit versions are embedded in the path that would break
        dynamic f-string routing.

        Args:
            raw_url: The raw base URL string provided by the user.

        Returns:
            The sanitized and normalized API URL string.

        Raises:
            ValueError: If an ambiguous API version is found embedded within the custom path.
        """
        safe_url: str = SecurityGuard.sanitize_api_url(raw_url)

        parsed = urlparse(safe_url)
        if parsed.query or parsed.fragment or "?" in raw_url or "#" in raw_url:
            msg_qf = (
                f"Invalid API URL configuration: '{raw_url}'. "
                "Query strings ('?') and URL fragments ('#') are forbidden in base 'api_url'."
            )
            raise ValueError(msg_qf)
        path_segments = [seg for seg in parsed.path.split("/") if seg]

        known_versions = {v.value for v in APIVersion}

        # Ambiguity & Backward Compatibility Check
        for i, segment in enumerate(path_segments):
            if segment in known_versions:
                is_last_segment = i == len(path_segments) - 1

                if is_last_segment:
                    safe_url = safe_url.removesuffix(f"/{segment}")
                    logger.warning(
                        "Semantic Configuration Warning: 'api_url' should be the base domain. The trailing '%s' was stripped to prevent routing duplication.",
                        segment,
                    )
                else:
                    # Fail-Fast: The version is trapped inside a complex path
                    msg = (
                        f"Ambiguous API URL configuration: '{raw_url}'.\n"
                        f"The SDK automatically handles version routing, but an explicit "
                        f"version ('{segment}') was found embedded within your custom path. "
                        f"Please provide only the base host (e.g., 'https://api.mailgun.net')."
                    )
                    # Raised ValueError instead of ApiError
                    raise ValueError(msg)

        return safe_url.rstrip("/")

    def _build_base_url(self, version: APIVersion | str, suffix: str = "") -> str:
        """Construct API URL with precise slash control to prevent 404s.

        Args:
            version: The API version to use.
            suffix: An optional suffix to append to the base URL.

        Returns:
            The fully constructed base URL string.
        """
        ver_str: str = version.value if isinstance(version, APIVersion) else version
        # O(1) access instead of dynamic concatenation, ensuring no trailing slash
        base: str = self._baked_urls.get(ver_str, f"{self.api_url}/{ver_str}").rstrip("/")

        if suffix:
            path: str = f"{suffix}/" if suffix == self._DOMAINS_RESOURCE else suffix
            return f"{base}/{path}"

        return f"{base}/"

    def _resolve_domains_route(self, route_parts: list[str]) -> dict[str, Any]:
        """Handle context-aware versioning for domain-related endpoints.

        Args:
            route_parts: The components of the route requested.

        Returns:
            A dictionary containing a string base URL and a tuple of keys.
        """
        if any(action in route_parts for action in ("activate", "deactivate")):
            return {
                "base": self._build_base_url(APIVersion.V4),
                "keys": [
                    self._DOMAINS_RESOURCE,
                    "{authority_name}",
                    "keys",
                    "{selector}",
                    route_parts[-1],
                ],
            }

        mapped_parts: list[str] = [self._DOMAIN_ALIASES.get(p, p) for p in route_parts]

        if not mapped_parts or mapped_parts[0] != self._DOMAINS_RESOURCE:
            mapped_parts.insert(0, self._DOMAINS_RESOURCE)

        version: APIVersion = APIVersion.V3

        if len(mapped_parts) > 1:
            for part in reversed(mapped_parts[1:]):
                matched_version = next(
                    (ver for ver, endpoints in self._DOMAIN_ENDPOINT_VERSIONS if part in endpoints),
                    None,
                )
                if matched_version is not None:
                    version = matched_version
                    break

        return {
            "base": self._build_base_url(version, self._DOMAINS_RESOURCE),
            "keys": mapped_parts,
        }

    def __getitem__(self, key: str) -> tuple[dict[str, Any], dict[str, str]]:
        """Retrieve the URL configuration and headers for a specific endpoint.

        Args:
            key: The name of the endpoint route (e.g., 'messages', 'bounces').

        Returns:
            A tuple containing the URL configuration dictionary and the headers dictionary.
        """
        clean_key = SecurityGuard.sanitize_key(key)

        route_data = _get_cached_route_data(clean_key)

        # HTTP header mapping based on endpoint naming conventions
        requires_json_headers = (
            "analytics" in clean_key
            or "bounceclassification" in clean_key
            or "bounce_classification" in clean_key
        )

        # Prepare headers
        headers_map = self._HEADERS_JSON if requires_json_headers else self._HEADERS_BASE
        headers = dict(headers_map)
        if self.user_agent:
            headers["User-agent"] = f"{self.user_agent} {self.USER_AGENT}"

        # Reconstruct result
        if route_data.get("type") == "domain":
            return self._resolve_domains_route(list(route_data["parts"])), headers

        safe_url = {
            "base": self._build_base_url(route_data["version"], route_data.get("suffix", "")),
            "keys": list(route_data["keys"]),
        }

        return safe_url, headers

    @property
    def available_endpoints(self) -> set[str]:
        """Provide public access to valid route keys for IDE introspection."""
        return (
            set(self._EXACT_ROUTES.keys())
            | set(self._PREFIX_ROUTES.keys())
            | set(routes.ROUTE_ALIASES.keys())
        )

    @classmethod
    def enable_security_audit(cls) -> None:
        """Opt-in PEP 578 Audit Hook to track and log runtime network events.

        Enterprise security teams can enable this during SDK boot to gain instant
        visibility into API requests sent via the SDK without altering standard logs.
        """
        if cls._audit_hook_enabled:
            return

        def audit_hook(event: str, args: tuple[Any, ...]) -> None:
            if event == "mailgun.api.request":
                method, url = args
                logger.info("SECURITY AUDIT: Outbound API call tracked - %s %s", method, url)

        sys.addaudithook(audit_hook)
        cls._audit_hook_enabled = True
        logger.info("Mailgun Security Audit Hooks Enabled.")
