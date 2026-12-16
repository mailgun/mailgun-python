"""Provide the main client and helper classes for interacting with the Mailgun API.

The `mailgun.client` module includes the core `Client` class for managing
API requests, configuration, and error handling, as well as utility functions
and classes for building request headers, URLs, and parsing responses.
Classes:
    - SecurityGuard: Centralized OWASP API security guardrails.
    - Config: Manages configuration settings for the Mailgun API.
    - Endpoint: Represents specific API endpoints and provides methods for
      common HTTP operations like GET, POST, PUT, and DELETE.
    - AsyncEndpoint: Async version of Endpoint using httpx for async HTTP operations.
    - BaseClient: Base class for API clients that holds common logic.
    - Client: The main API client for authenticating and making requests.
    - AsyncClient: Async version of Client using httpx for async API requests.
"""

from __future__ import annotations

import copy
import difflib
import ssl
import threading
import warnings
import weakref
from http import HTTPStatus
from typing import TYPE_CHECKING, Any, Self, cast

import requests  # pyright: ignore[reportMissingModuleSource]

from mailgun import routes
from mailgun._httpx_compat import get_httpx2, require_httpx2
from mailgun.config import Config
from mailgun.endpoints import AsyncEndpoint, BaseEndpoint, Endpoint
from mailgun.filters import RedactingFilter
from mailgun.security import SecretAuth, SecureHTTPAdapter, SecurityGuard


if TYPE_CHECKING:
    import types

    import httpx2 as _httpx2_mod

    from mailgun.types import TimeoutType

# ==============================================================================
# 1. PUBLIC API & GLOBALS
# ==============================================================================

__all__ = [
    "AsyncClient",
    "AsyncEndpoint",
    "BaseClient",
    "BaseEndpoint",
    "Client",
    "Config",
    "Endpoint",
    "RedactingFilter",
    "SecretAuth",
    "SecureHTTPAdapter",
    "SecurityGuard",
]


# Constants for API error handling and logging
_DEFAULT_TIMEOUT = 60.0


def _coerce_timeout(timeout: Any) -> float | tuple[float, float]:
    """Coerce and validate timeout to a float or ``(connect, read)`` tuple within ``(0, 300]``.

    Returns:
        Validated float or ``(connect, read)`` float tuple.
    """
    res = SecurityGuard.sanitize_timeout(timeout)
    if isinstance(res, tuple):
        return (float(res[0]), float(res[1]))
    return float(cast("float", res))


def _emit_unclosed_warning(active_flag: list[bool], message: str) -> None:
    """Emit ResourceWarning from weakref.finalize when the client is still active."""
    if active_flag[0]:
        warnings.warn(message, ResourceWarning, stacklevel=2)


def _resolve_httpx2() -> Any:
    """Resolve optional httpx2 module, honoring test monkeypatches on ``mailgun.client.httpx2``.

    Returns:
        Any: The imported ``httpx2`` module.

    Raises:
        ImportError: If the optional ``httpx2`` dependency is not installed.
    """
    if "httpx2" in globals():
        mod = globals()["httpx2"]
        if mod is None:
            msg = "AsyncClient requires the 'async' extra. Install it with: pip install 'mailgun[async]'"
            raise ImportError(msg)
        return mod
    return require_httpx2()


def __getattr__(name: str) -> Any:
    """Lazily expose ``httpx2`` on ``mailgun.client`` for patch compatibility.

    Returns:
        Any: The lazily loaded ``httpx2`` module or ``None``.

    Raises:
        AttributeError: If ``name`` is not ``"httpx2"``.
    """
    if name == "httpx2":
        return get_httpx2()
    msg = f"module {__name__!r} has no attribute {name!r}"
    raise AttributeError(msg)


# ==============================================================================
# 1. BASE CLASS (Abstract Interface)
# ==============================================================================


class BaseClient:
    """Base class for API clients that holds common state and initialization logic."""

    __slots__ = (
        "__weakref__",
        "_auth_backup",
        "_endpoint_cache",
        "_finalizer",
        "_finalizer_active",
        "_lock",
        "_ssl_context",
        "_trust_env",
        "_warn_unclosed",
        "auth",
        "config",
        "timeout",
    )

    def __init__(
        self,
        auth: tuple[str, str] | None = None,
        *,
        trust_env: bool = False,
        user_agent: str | None = None,
        warn_unclosed: bool = True,
        ssl_context: Any | None = None,
        **kwargs: Any,
    ) -> None:
        """Initialize common client configuration and state.

        Args:
            auth: A tuple containing the API user and API key (e.g., ("api", "key-123")).
            trust_env: Whether to inherit ambient proxy/netrc environment settings.
            user_agent: Optional custom User-Agent prefix.
            warn_unclosed: Emit ResourceWarning if garbage-collected without closing.
            ssl_context: Optional custom ssl.SSLContext for outbound TLS connections.
            **kwargs: Additional configuration parameters, such as 'api_url'.
        """
        self.auth = SecurityGuard.validate_auth(auth)
        self._auth_backup = self.auth
        if ssl_context is not None:
            SecurityGuard.validate_ssl_context(ssl_context)
        self._ssl_context: ssl.SSLContext | None = ssl_context
        self.config = Config(
            api_url=kwargs.get("api_url"),
            dry_run=kwargs.get("dry_run", False),
            retry_policy=kwargs.get("retry_policy"),
            user_agent=user_agent,
        )
        self._trust_env: bool = bool(trust_env)
        self._warn_unclosed: bool = bool(warn_unclosed)
        self._lock = threading.RLock()
        self._endpoint_cache: dict[str, Any] = {}
        self._finalizer_active: list[bool] = [False]
        self._finalizer: weakref.finalize[..., Any] | None = None

        # DX Guardrail: Constructor Deprecation Interceptions
        if "api_version" in kwargs:
            warnings.warn(
                "The 'api_version' parameter is deprecated. The SDK now handles "
                "API versioning (v1, v3, v4, v5) automatically via dynamic routing.",
                DeprecationWarning,
                stacklevel=2,
            )

        timeout_arg = kwargs.get("timeout", _DEFAULT_TIMEOUT)
        if isinstance(timeout_arg, int) and not isinstance(timeout_arg, bool):
            warnings.warn(
                "Passing an integer for 'timeout' is deprecated. Please pass a "
                "bipartite tuple (connect_timeout, read_timeout) e.g., (10.0, 60.0).",
                DeprecationWarning,
                stacklevel=2,
            )
        self.timeout: float | tuple[float, float] = _coerce_timeout(timeout_arg)

    def __repr__(self) -> str:
        """OWASP Secrets Management: Redact sensitive information from object representation.

        Returns:
            A redacted string representation of the Client.
        """
        return f"<{self.__class__.__name__} api_url={self.config.api_url!r}>"

    def __str__(self) -> str:
        """OWASP Secrets Management: Redact sensitive information from string representation.

        Returns:
            A safe human-readable string representation.
        """
        return f"Mailgun {self.__class__.__name__}"

    def __deepcopy__(self, memo: dict[int, Any]) -> Self:
        """Create a deep copy with a fresh ``RLock`` and empty endpoint cache.

        Returns:
            Self: A deep-copied client instance safe for Python 3.14+ ``RLock``.
        """
        cls = self.__class__
        dup = cls.__new__(cls)
        memo[id(self)] = dup
        overrides: dict[str, Any] = {
            "_endpoint_cache": {},
            "_finalizer_active": [False],
            "_lock": threading.RLock(),
            "_finalizer": None,
        }
        for base in cls.__mro__:
            slots = getattr(base, "__slots__", ())
            if isinstance(slots, str):
                slots = (slots,)
            for slot in slots:
                if slot == "__weakref__" or slot in overrides:
                    continue
                if hasattr(self, slot):
                    setattr(dup, slot, copy.deepcopy(getattr(self, slot), memo))
        for slot_name, slot_val in overrides.items():
            setattr(dup, slot_name, slot_val)
        return dup

    def __dir__(self) -> list[str]:
        """DX: Expose true config endpoints for IDE Introspection.

        Returns:
            A list of available attributes including dynamic endpoints.
        """
        return sorted(set(super().__dir__()) | self.config.available_endpoints)

    @staticmethod
    def _is_healthy_response(response: Any) -> bool:
        """Return True when a readiness probe response has HTTP 200 OK status."""
        return bool(hasattr(response, "status_code") and response.status_code == HTTPStatus.OK)

    def _restore_auth(self) -> None:
        """Restore backed-up credentials if the client was previously closed."""
        if self.auth is None and self._auth_backup is not None:
            self.auth = self._auth_backup

    def _effective_tls_context(self) -> Any:
        """Return caller-supplied SSLContext or the shared hardened TLS 1.2+ context.

        Returns:
            An SSLContext instance for outbound HTTPS connections.
        """
        return (
            self._ssl_context
            if self._ssl_context is not None
            else SecurityGuard.create_tls_context()
        )

    def _arm_finalizer(self, message: str) -> None:
        """Register weakref.finalize to warn when a client is GC'd unclosed."""
        self._finalizer_active = [True]
        self._finalizer = weakref.finalize(
            self,
            _emit_unclosed_warning,
            self._finalizer_active,
            message,
        )

    def _get_route_config(self, name: str) -> tuple[dict[str, Any], dict[str, str]]:
        """Look up dynamic endpoint route config, rejecting private/protected attrs.

        Returns:
            Tuple of ``(url_dict, headers_dict)`` for the resolved endpoint.

        Raises:
            AttributeError: If the requested route is unknown or protected.
        """
        if name.startswith("_") or name in {"config", "auth"}:
            msg = f"'{self.__class__.__name__}' object has no attribute '{name}'"
            raise AttributeError(msg)
        try:
            return self.config[name]
        except KeyError:
            candidates = (
                set(routes.EXACT_ROUTES.keys())
                | set(routes.PREFIX_ROUTES.keys())
                | set(routes.ROUTE_ALIASES.keys())
            )
            matches = difflib.get_close_matches(name, sorted(candidates), n=3, cutoff=0.6)
            msg = f"'{self.__class__.__name__}' object has no attribute '{name}'"
            if matches:
                msg = f"{msg}. Did you mean: {', '.join(matches)}?"
            raise AttributeError(msg) from None


# ==============================================================================
# 2. SYNCHRONOUS IMPLEMENTATION
# ==============================================================================


class Client(BaseClient):
    """Synchronous client class."""

    __slots__ = ("_closed", "_session")

    def __init__(
        self,
        auth: tuple[str, str] | None = None,
        *,
        trust_env: bool = False,
        user_agent: str | None = None,
        warn_unclosed: bool = True,
        ssl_context: Any | None = None,
        **kwargs: Any,
    ) -> None:
        """Initialize a new Client instance for API interaction.

        This method sets up API authentication, configuration, connection pooling,
        and automatic network resiliency (retries).

        Args:
            auth: A tuple containing the API user and API key.
            trust_env: Whether to inherit ambient proxy/netrc environment settings.
            user_agent: Optional custom User-Agent prefix.
            warn_unclosed: Emit ResourceWarning if garbage-collected without closing.
            ssl_context: Optional custom ssl.SSLContext for outbound TLS connections.
            **kwargs: Additional configuration parameters.
        """
        super().__init__(
            auth=auth,
            trust_env=trust_env,
            user_agent=user_agent,
            warn_unclosed=warn_unclosed,
            ssl_context=ssl_context,
            **kwargs,
        )
        self._closed: bool = False
        self._session: requests.Session | None = self._build_resilient_session()
        if self._warn_unclosed:
            self._arm_finalizer(
                "Unclosed Client detected. Please use the client as a context manager or call client.close() explicitly.",
            )

    def _build_resilient_session(self) -> requests.Session:
        """Set up connection pooling and automatic retries for transient failures.

        Returns:
            A configured requests.Session instance.
        """
        session = requests.Session()
        session.trust_env = self._trust_env

        adapter = SecureHTTPAdapter(
            pool_connections=100,
            pool_maxsize=100,
            ssl_context=self._effective_tls_context(),
        )
        session.mount("https://", adapter)
        session.mount("http://", adapter)
        return session

    def _ensure_session(self) -> requests.Session:
        """Return the active session, self-healing if previously closed."""
        if not self._closed and self._session is not None:
            return self._session
        with self._lock:
            if self._closed or self._session is None:
                self._restore_auth()
                self._session = self._build_resilient_session()
                self._closed = False
                if self._warn_unclosed and (self._finalizer is None or not self._finalizer.alive):
                    self._arm_finalizer(
                        "Unclosed Client detected. Please use the client as a context manager or call client.close() explicitly.",
                    )
            return self._session

    def __getattr__(self, name: str) -> Any:
        """Resolve and return the requested API endpoint instance.

        Splits the provided attribute name to execute the corresponding endpoint handler.

        Args:
            name: The endpoint attribute name (e.g., 'domains_ips' maps to ["domains", "ips"]).

        Returns:
            An endpoint instance configured for the requested route.
        """
        cached = self._endpoint_cache.get(name)
        if cached is not None:
            return cached

        with self._lock:
            cached = self._endpoint_cache.get(name)
            if cached is not None:
                return cached
            url, headers = self._get_route_config(name)
            session = self._ensure_session()
            endpoint = Endpoint(
                url=url,
                headers=headers,
                auth=self.auth,
                session=session,
                timeout=self.timeout,
                dry_run=self.config.dry_run,
            )
            endpoint.retry_policy = getattr(self.config, "retry_policy", None)
            self._endpoint_cache[name] = endpoint
            return endpoint

    def close(self) -> None:
        """Close the underlying requests.Session connection pool and purge memory."""
        with self._lock:
            self._closed = True
            self._endpoint_cache.clear()
            self._finalizer_active[0] = False
            if self._finalizer is not None:
                self._finalizer.detach()
            # Safely fetch without triggering AttributeError on unbound slots
            session = getattr(self, "_session", None)
            if session:
                try:
                    # CWE-316: Clear session resources
                    session.auth = None
                    session.headers.clear()
                    session.close()
                finally:
                    self._session = None
            self.auth = None

    def __enter__(self) -> Self:
        """Enter the synchronous context manager, healing closed sessions if needed.

        Returns:
            The Client instance itself.
        """
        self._ensure_session()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: types.TracebackType | None,
    ) -> None:
        """Exit the synchronous context manager, ensuring connection pools are closed."""
        self.close()

    def ping(self, timeout: TimeoutType = None) -> bool:
        """Perform a fast, low-overhead health check to verify API credentials.

        This checks network connectivity to the Mailgun infrastructure.
        This method is fail-safe: it will never raise network exceptions or
        authentication errors to the application layer. Instead, it returns a
        clean boolean value, making it ideal for container readiness probes.

        Args:
            timeout: Optional request timeout override.

        Returns:
            bool: True if the connection succeeds and credentials are valid (HTTP 200),
                  False on network timeouts, DNS drops, or invalid API keys.
        """
        try:
            # Query the domains endpoint with a strict limit of 1
            response = self.domains.get(filters={"limit": 1}, timeout=timeout)
        except Exception:  # ruff: ignore[blind-except] - Explicitly failing closed on readiness probe
            return False
        return self._is_healthy_response(response)


# ==============================================================================
# 2. ASYNC IMPLEMENTATION
# ==============================================================================


class AsyncClient(BaseClient):
    """Async client class using httpx2."""

    __slots__ = ("_client_kwargs", "_httpx_client")

    endpoint_cls = AsyncEndpoint

    def __init__(
        self,
        auth: tuple[str, str] | None = None,
        *,
        trust_env: bool = False,
        user_agent: str | None = None,
        warn_unclosed: bool = True,
        ssl_context: Any | None = None,
        **kwargs: Any,
    ) -> None:
        """Initialize a new AsyncClient instance for asynchronous API interaction.

        Args:
            auth: A tuple containing the API user and API key.
            trust_env: Whether to inherit ambient proxy/netrc environment settings.
            user_agent: Optional custom User-Agent prefix.
            warn_unclosed: Emit ResourceWarning if garbage-collected without closing.
            ssl_context: Optional custom ssl.SSLContext for outbound TLS connections.
            **kwargs: Additional configuration parameters.
        """
        _resolve_httpx2()
        super().__init__(
            auth=auth,
            trust_env=trust_env,
            user_agent=user_agent,
            warn_unclosed=warn_unclosed,
            ssl_context=ssl_context,
            **kwargs,
        )
        raw_client_kwargs = kwargs.get("client_kwargs")
        self._client_kwargs = dict(raw_client_kwargs) if raw_client_kwargs is not None else {}
        if "verify" in self._client_kwargs:
            verify_opt = self._client_kwargs["verify"]
            if isinstance(verify_opt, ssl.SSLContext):
                SecurityGuard.validate_ssl_context(verify_opt)
            else:
                SecurityGuard.resolve_tls_verify(verify_opt)
        self._httpx_client: _httpx2_mod.AsyncClient | None = None

    def __getattr__(self, name: str) -> Any:
        """Resolve and return the requested API endpoint instance.

        Splits the provided attribute name to execute the corresponding endpoint handler.

        Args:
            name: The endpoint attribute name (e.g., 'domains_ips' maps to ["domains", "ips"]).

        Returns:
            An endpoint instance configured for the requested route.
        """
        cached = self._endpoint_cache.get(name)
        if cached is not None:
            return cached

        with self._lock:
            cached = self._endpoint_cache.get(name)
            if cached is not None:
                return cached
            url, headers = self._get_route_config(name)
            self._restore_auth()
            async_client = self._client
            endpoint = AsyncEndpoint(
                url=url,
                headers=headers,
                auth=self.auth,
                client=async_client,
                timeout=self.timeout,
                dry_run=self.config.dry_run,
            )
            endpoint.retry_policy = getattr(self.config, "retry_policy", None)
            self._endpoint_cache[name] = endpoint
            return endpoint

    @property
    def _client(self) -> _httpx2_mod.AsyncClient:
        """Provide lazy initialization for the underlying httpx2.AsyncClient.

        Returns:
            The active httpx2.AsyncClient instance.
        """
        # Assign to a local variable so Pyright can properly narrow the type
        current_client: _httpx2_mod.AsyncClient | None = getattr(self, "_httpx_client", None)
        if current_client is not None and not current_client.is_closed:
            return current_client

        with self._lock:
            current_client = getattr(self, "_httpx_client", None)
            if current_client is not None and not current_client.is_closed:
                return current_client

            httpx2_mod = _resolve_httpx2()
            self._restore_auth()

            # Enforce hardened TLS 1.2+ / PQC-P384 context for httpx (CWE-319 / CWE-295)
            effective_ctx = self._effective_tls_context()

            # Check if the user already provided a custom transport (e.g. for mocking)
            kwargs = self._client_kwargs.copy()
            if "verify" in kwargs and not isinstance(kwargs["verify"], ssl.SSLContext):
                resolved_verify = SecurityGuard.resolve_tls_verify(kwargs["verify"])
                if isinstance(resolved_verify, str):
                    kwargs["verify"] = SecurityGuard.create_tls_context(ca_bundle=resolved_verify)
                else:
                    kwargs.pop("verify", None)

            if "transport" not in kwargs:
                limits = httpx2_mod.Limits(max_keepalive_connections=100, max_connections=100)
                transport_verify = kwargs.pop("verify", effective_ctx)
                kwargs["transport"] = httpx2_mod.AsyncHTTPTransport(
                    retries=0,
                    limits=limits,
                    verify=transport_verify,
                )
            kwargs.setdefault("trust_env", self._trust_env)

            created_client: _httpx2_mod.AsyncClient = httpx2_mod.AsyncClient(**kwargs)
            self._httpx_client = created_client
            if self._warn_unclosed and (self._finalizer is None or not self._finalizer.alive):
                self._arm_finalizer(
                    f"Unclosed {self.__class__.__name__} detected. You must explicitly "
                    "call '.aclose()' or use the 'async with' context manager to prevent "
                    "socket and memory leaks.",
                )
            return created_client

    async def aclose(self) -> None:
        """Close the underlying httpx2.AsyncClient and purge memory."""
        with self._lock:
            self._endpoint_cache.clear()
            self._finalizer_active[0] = False
            if self._finalizer is not None:
                self._finalizer.detach()
            try:
                if self._httpx_client:
                    try:
                        # CWE-316: Clear async session
                        self._httpx_client.auth = None
                        self._httpx_client.headers.clear()
                        await self._httpx_client.aclose()
                    finally:
                        self._httpx_client = None
            finally:
                self.auth = None

    async def __aenter__(self) -> Self:
        """Enter the asynchronous context manager, restoring auth if previously closed.

        Returns:
            The AsyncClient instance itself.
        """
        self._restore_auth()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: types.TracebackType | None,
    ) -> None:
        """Exit the asynchronous context manager, ensuring client resources are closed.

        Args:
            exc_type: The exception type, if any occurred.
            exc_val: The exception instance, if any occurred.
            exc_tb: The traceback associated with the exception.
        """
        await self.aclose()

    async def ping(self, timeout: TimeoutType = None) -> bool:  # ruff: ignore[async-function-with-timeout]
        """Perform a fast, low-overhead health check to verify API credentials.

        This checks network connectivity to the Mailgun infrastructure.
        This method is fail-safe: it will never raise network exceptions or
        authentication errors to the application layer. Instead, it returns a
        clean boolean value, making it ideal for container readiness probes.

        Args:
            timeout: Optional request timeout override.

        Returns:
            bool: True if the connection succeeds and credentials are valid (HTTP 200),
                  False on network timeouts, DNS drops, or invalid API keys.
        """
        try:
            # Query the domains endpoint with a strict limit of 1
            response = await self.domains.get(filters={"limit": 1}, timeout=timeout)
        except Exception:  # ruff: ignore[blind-except] - Explicitly failing closed on readiness probe
            return False
        return self._is_healthy_response(response)
