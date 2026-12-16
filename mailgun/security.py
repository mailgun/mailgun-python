import contextlib
import errno
import functools
import hashlib
import hmac
import math
import os
import re
import socket
import ssl
import sys
import tempfile
import time
import unicodedata
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, BinaryIO, Final, TypedDict, cast
from urllib.parse import quote, unquote, urlparse

from requests.adapters import HTTPAdapter  # pyright: ignore[reportMissingModuleSource]
from urllib3.connection import HTTPConnection

from mailgun._json import dumps as json_dumps
from mailgun.logger import get_logger
from mailgun.types import TimeoutType


logger = get_logger(__name__)

# Constants for API error handling and logging (fixes Ruff PLR2004)
_AUTH_TUPLE_LEN: Final = 2
_MAX_IDEMPOTENCY_DEPTH: Final = 50
# Regex to detect any ASCII control character EXCEPT horizontal tab (\x09)
# Compliant with RFC 9110 Section 5.5
_CONTROL_CHAR_RE: Final = re.compile(r"[\x00-\x08\x0a-\x1f\x7f]")

_PATH_CONTROL_CHAR_RE: Final = re.compile(r"[\x00-\x1f\x7f]")
_XSS_PATTERN: Final = re.compile(r"<(script|svg)|javascript:|onload=", re.IGNORECASE)
_EVENT_ATTR_RE: Final = re.compile(r"^on[a-z]+$", re.IGNORECASE)

PREFERRED_TLS_GROUPS_DEFAULT: Final[tuple[str, ...]] = (
    "SecP384r1MLKEM1024",
    "X25519MLKEM768",
    "X448MLKEM1024",
    "SecP256r1MLKEM768",
    "secp384r1",
    "secp521r1",
    "X448",
    "X25519",
    "prime256v1",
)
PREFERRED_TLS_GROUPS_STRICT: Final[tuple[str, ...]] = (
    "SecP384r1MLKEM1024",
    "X25519MLKEM768",
    "X448MLKEM1024",
    "secp384r1",
    "secp521r1",
    "X448",
)

PREFERRED_TLS12_CIPHERS: Final[str] = (
    "ECDHE+AESGCM:ECDHE+CHACHA20:DHE+AESGCM:!aNULL:!eNULL:!MD5:!3DES:!RC4:!SHA1:!kRSA"
)
_LOOPBACK_HOSTS: Final[frozenset[str]] = frozenset({"localhost", "127.0.0.1", "::1"})
_ALLOWED_HOSTS: Final[frozenset[str]] = (
    frozenset({"mailgun.net", "mailgun.org", "mailgun.com"}) | _LOOPBACK_HOSTS
)
_ALLOWED_SUFFIXES: Final[tuple[str, ...]] = (".mailgun.net", ".mailgun.org", ".mailgun.com")
_ALLOWED_SCHEMES: Final[frozenset[str]] = frozenset({"https", "http"})

LOOPBACK_HOSTS: Final[frozenset[str]] = _LOOPBACK_HOSTS
ALLOWED_HOSTS: Final[frozenset[str]] = _ALLOWED_HOSTS
ALLOWED_SUFFIXES: Final[tuple[str, ...]] = _ALLOWED_SUFFIXES
ALLOWED_SCHEMES: Final[frozenset[str]] = _ALLOWED_SCHEMES


def _configure_tls_groups(
    context: ssl.SSLContext,
    *,
    allow_256bit_ecc: bool = True,
) -> tuple[str, ...]:
    """Configure post-quantum hybrid and P-384+ TLS key-exchange groups when supported.

    Follows the NSA Dec 2, 2026 advisory by prioritizing ML-KEM hybrids and
    higher-bit-security classical curves over standalone 256-bit ECC.
    Gracefully no-ops on older Python/OpenSSL builds lacking ``set_groups``.

    Returns:
        tuple[str, ...]: The ordered group names applied to *context*, or ``()``.
    """
    set_groups = getattr(context, "set_groups", None)
    if not callable(set_groups):
        return ()

    candidates = PREFERRED_TLS_GROUPS_DEFAULT if allow_256bit_ecc else PREFERRED_TLS_GROUPS_STRICT
    get_groups = getattr(context, "get_groups", None)
    available: set[str] = set()
    if callable(get_groups):
        with contextlib.suppress(ssl.SSLError, OSError, AttributeError, TypeError):
            raw_groups = get_groups()
            if isinstance(raw_groups, (list, tuple, set, frozenset)):
                available = {str(g) for g in raw_groups}

    if available:
        selected = tuple(g for g in candidates if g in available)
        if not selected:
            return ()
        try:
            set_groups(":".join(selected))
        except (ssl.SSLError, ValueError, OSError):
            return ()
        return selected

    try:
        set_groups(":".join(candidates))
    except (ssl.SSLError, ValueError, OSError):
        return ()
    return candidates


def _resolve_allow_256bit_ecc(*, allow_256bit_ecc: bool | None) -> bool:
    if allow_256bit_ecc is not None:
        return bool(allow_256bit_ecc)
    return os.environ.get("MAILGUN_TLS_STRICT_PQC") != "1"


def _build_tls_context(
    ca_bundle: str | None = None,
    *,
    allow_256bit_ecc: bool | None = None,
) -> ssl.SSLContext:
    """Construct a fresh, uncached hardened SSL context enforcing TLS 1.2+.

    Returns:
        ssl.SSLContext: Freshly constructed hardened SSL context.
    """
    context = ssl.create_default_context(cafile=ca_bundle)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    if hasattr(ssl, "OP_NO_COMPRESSION"):
        context.options |= ssl.OP_NO_COMPRESSION
    set_ciphers = getattr(context, "set_ciphers", None)
    if callable(set_ciphers):
        with contextlib.suppress(ssl.SSLError, OSError, AttributeError, TypeError):
            set_ciphers(PREFERRED_TLS12_CIPHERS)
    _configure_tls_groups(
        context,
        allow_256bit_ecc=_resolve_allow_256bit_ecc(allow_256bit_ecc=allow_256bit_ecc),
    )
    return context


def _clone_ssl_context(
    source: ssl.SSLContext,
    *,
    ca_bundle: str | None = None,
) -> ssl.SSLContext:
    """Clone an SSLContext for isolated per-call mTLS/CA overrides without mutating *source*.

    Returns:
        ssl.SSLContext: Isolated SSL context preserving *source* TLS settings.
    """
    cloned = ssl.SSLContext(source.protocol)
    cloned.verify_mode = source.verify_mode
    cloned.check_hostname = source.check_hostname
    cloned.minimum_version = source.minimum_version
    cloned.maximum_version = source.maximum_version
    cloned.options = source.options
    cloned.verify_flags = source.verify_flags

    set_ciphers = getattr(cloned, "set_ciphers", None)
    get_ciphers = getattr(source, "get_ciphers", None)
    if callable(set_ciphers):
        cipher_names: list[str] = []
        if callable(get_ciphers):
            with contextlib.suppress(ssl.SSLError, OSError, AttributeError, TypeError):
                raw_ciphers = get_ciphers()
                if isinstance(raw_ciphers, list):
                    cipher_names = [
                        str(entry["name"])
                        for entry in raw_ciphers
                        if isinstance(entry, dict) and "name" in entry
                    ]
        cipher_spec = ":".join(cipher_names) if cipher_names else PREFERRED_TLS12_CIPHERS
        with contextlib.suppress(ssl.SSLError, OSError, AttributeError, TypeError):
            set_ciphers(cipher_spec)

    if ca_bundle is not None:
        cloned.load_verify_locations(cafile=ca_bundle)
    else:
        ca_ders = source.get_ca_certs(binary_form=True)
        if ca_ders:
            pem_bundle = "\n".join(ssl.DER_cert_to_PEM_cert(der) for der in ca_ders)
            cloned.load_verify_locations(cadata=pem_bundle)
        else:
            cloned.load_default_certs()

    return cloned


@functools.lru_cache(maxsize=8)
def _cached_tls_context(ca_bundle: str | None, *, allow_256bit_ecc: bool) -> ssl.SSLContext:
    """Cache hardened SSL contexts keyed by CA bundle and ECC policy.

    Returns:
        ssl.SSLContext: Cached hardened SSL context.
    """
    return _build_tls_context(ca_bundle=ca_bundle, allow_256bit_ecc=allow_256bit_ecc)


def _create_tls_context(
    ca_bundle: str | None = None,
    *,
    allow_256bit_ecc: bool | None = None,
) -> ssl.SSLContext:
    """Create and cache a hardened SSL context enforcing TLS 1.2+ and PQC/P-384 groups.

    Returns:
        ssl.SSLContext: Cached hardened SSL context.
    """
    return _cached_tls_context(
        ca_bundle,
        allow_256bit_ecc=_resolve_allow_256bit_ecc(allow_256bit_ecc=allow_256bit_ecc),
    )


_create_tls_context.cache_clear = _cached_tls_context.cache_clear  # type: ignore[attr-defined]
_create_tls_context.cache_info = _cached_tls_context.cache_info  # type: ignore[attr-defined]


def _default_socket_options() -> list[tuple[int, int, int]]:
    """Build socket options including TCP keep-alive when supported by the OS.

    Returns:
        list[tuple[int, int, int]]: Socket options list for urllib3 connections.
    """
    opts: list[tuple[int, int, int]] = list(
        getattr(HTTPConnection, "default_socket_options", []),
    )
    if hasattr(socket, "SO_KEEPALIVE"):
        keepalive_opt = (socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        if keepalive_opt not in opts:
            opts.append(keepalive_opt)
    return opts


class SecureHTTPAdapter(HTTPAdapter):
    """Enforce Minimum TLS 1.2+ Protocol Context (MITM & Downgrade Prevention).

    Mitigates CWE-319 and CWE-295.
    """

    def __init__(
        self,
        *args: Any,
        ssl_context: ssl.SSLContext | None = None,
        **kwargs: Any,
    ) -> None:
        """Initialize the adapter with an optional pre-configured SSLContext."""
        if ssl_context is not None:
            SecurityGuard.validate_ssl_context(ssl_context)
        self._ssl_context: ssl.SSLContext | None = ssl_context
        super().__init__(*args, **kwargs)

    def _get_secure_ssl_context(self) -> ssl.SSLContext:
        """Return the configured or cached hardened SSL context enforcing TLS 1.2+.

        Returns:
            ssl.SSLContext: A hardened SSL context.
        """
        if self._ssl_context is not None:
            return self._ssl_context
        return _create_tls_context()

    def init_poolmanager(self, *args: Any, **kwargs: Any) -> None:
        """Initialize the pool manager with a secure TLS context and TCP keep-alive."""
        kwargs["ssl_context"] = self._get_secure_ssl_context()
        kwargs.setdefault("socket_options", _default_socket_options())
        super_obj: Any = super()
        super_obj.init_poolmanager(*args, **kwargs)

    def proxy_manager_for(self, proxy: str, **proxy_kwargs: Any) -> Any:
        """Ensure proxy connections also strictly enforce TLS 1.2+ and TCP keep-alive.

        Returns:
            Any: The proxy manager instance.
        """
        proxy_kwargs["ssl_context"] = self._get_secure_ssl_context()
        proxy_kwargs.setdefault("socket_options", _default_socket_options())
        super_obj: Any = super()
        return cast("Any", super_obj.proxy_manager_for(proxy, **proxy_kwargs))

    def cert_verify(self, conn: Any, url: str, verify: Any, cert: Any) -> None:
        """Enforce TLS verification and isolate custom CA/client-cert contexts."""
        resolved_verify = SecurityGuard.resolve_tls_verify(verify)
        super_obj: Any = super()
        super_obj.cert_verify(conn, url, resolved_verify, cert)

        if self._ssl_context is not None and resolved_verify is True and cert is None:
            conn.ssl_context = self._ssl_context
            conn.ca_certs = None
            conn.ca_cert_dir = None
        elif isinstance(resolved_verify, str) and cert is None and self._ssl_context is None:
            conn.ssl_context = SecurityGuard.create_tls_context(ca_bundle=resolved_verify)
            conn.ca_certs = None
            conn.ca_cert_dir = None
        elif isinstance(resolved_verify, str) or cert is not None:
            ca_bundle = resolved_verify if isinstance(resolved_verify, str) else None
            if self._ssl_context is not None and isinstance(self._ssl_context, ssl.SSLContext):
                isolated_ctx = _clone_ssl_context(self._ssl_context, ca_bundle=ca_bundle)
            else:
                isolated_ctx = _build_tls_context(ca_bundle=ca_bundle)
            if cert is not None:
                if isinstance(cert, tuple) and len(cert) == _AUTH_TUPLE_LEN:
                    isolated_ctx.load_cert_chain(certfile=cert[0], keyfile=cert[1])
                else:
                    isolated_ctx.load_cert_chain(
                        certfile=cast("str | bytes | os.PathLike[str]", cert),
                    )
            conn.ssl_context = isolated_ctx
            conn.ca_certs = None
            conn.ca_cert_dir = None


class SecretAuth(tuple[str, str]):
    """OWASP: Obfuscate credentials in memory dumps and tracebacks."""

    __slots__ = ()  # DX & Performance: Prevent __dict__ creation to optimize memory usage.

    def __repr__(self) -> str:
        """Return a safe representation of the credential."""
        return "('api', '***REDACTED***')"

    __str__ = __repr__


class SecurityGuard:
    """Centralized security validation and sanitization (Defense in Depth).

    This class isolates all Zero-Trust guardrails, enforcing SRP and making it
    easy to extract into a dedicated security module in future releases.
    """

    @staticmethod
    def validate_ssl_context(ssl_context: ssl.SSLContext) -> ssl.SSLContext:
        """Reject insecure custom SSLContext configurations (CWE-295, CWE-326).

        Args:
            ssl_context: Custom ``ssl.SSLContext`` instance.

        Returns:
            The validated ``ssl.SSLContext`` instance.

        Raises:
            TypeError: If *ssl_context* is not an ``ssl.SSLContext`` instance.
            ValueError: If verification, hostname checking, or TLS 1.2+ bounds are violated.
        """
        if not isinstance(cast("Any", ssl_context), ssl.SSLContext):
            msg = (
                "Security Alert: Custom ssl_context must be an ssl.SSLContext instance, "
                f"got {type(ssl_context).__name__}."
            )
            raise TypeError(msg)
        if ssl_context.verify_mode == ssl.CERT_NONE or not ssl_context.check_hostname:
            msg = "Security Alert: Custom ssl_context must enforce certificate verification (CERT_REQUIRED) and check_hostname=True."
            raise ValueError(msg)
        min_ver = getattr(ssl_context, "minimum_version", None)
        if min_ver is not None and min_ver < ssl.TLSVersion.TLSv1_2:
            msg = "Security Alert (CWE-326): Custom ssl_context must enforce minimum_version >= TLSv1_2."
            raise ValueError(msg)
        max_ver = getattr(ssl_context, "maximum_version", None)
        if (
            max_ver is not None
            and max_ver != ssl.TLSVersion.MAXIMUM_SUPPORTED
            and max_ver < ssl.TLSVersion.TLSv1_2
        ):
            msg = "Security Alert (CWE-326): Custom ssl_context cannot cap maximum_version below TLSv1_2."
            raise ValueError(msg)
        return ssl_context

    LOOPBACK_HOSTS: Final[frozenset[str]] = _LOOPBACK_HOSTS
    ALLOWED_SCHEMES: Final[frozenset[str]] = _ALLOWED_SCHEMES
    ALLOWED_HTTP_METHODS: Final[frozenset[str]] = frozenset(
        {"GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS", "HEAD"},
    )
    ALLOWED_API_HOSTS: Final[tuple[str, ...]] = (
        "mailgun.net",
        "mailgun.org",
        "mailgun.com",
        "localhost",
        "127.0.0.1",
        "::1",
    )
    ALLOWED_SUFFIXES: Final[tuple[str, ...]] = _ALLOWED_SUFFIXES
    ALLOWED_KWARGS: Final[frozenset[str]] = frozenset({"proxies", "cert"})
    SAFE_KEY_PATTERN: Final[re.Pattern[str]] = re.compile(r"^[a-z0-9_]+$")
    CRLF_SLASH_PATTERN: Final[re.Pattern[str]] = re.compile(r"[\r\n/\\]+")

    @staticmethod
    def create_tls_context(
        ca_bundle: str | None = None,
        *,
        allow_256bit_ecc: bool | None = None,
    ) -> ssl.SSLContext:
        """Create a hardened SSLContext enforcing TLS 1.2+ and PQC/P-384 group preference.

        Returns:
            ssl.SSLContext: Hardened SSL context.
        """
        resolved_ca = os.fspath(ca_bundle) if ca_bundle is not None else None
        return _create_tls_context(ca_bundle=resolved_ca, allow_256bit_ecc=allow_256bit_ecc)

    @staticmethod
    def resolve_tls_verify(verify: Any) -> bool | str:
        """Validate TLS verification configuration, forbidding ``verify=False`` or ``None`` (CWE-295).

        Returns:
            bool | str: ``True`` or a validated CA bundle path string.

        Raises:
            ValueError: If verification is disabled (``False``/``None``) or the CA path is invalid.
        """
        if verify is False or verify is None:
            msg = "Security Alert (CWE-295): TLS certificate verification cannot be disabled (verify=False/None)."
            raise ValueError(msg)
        if verify is True:
            return True
        if isinstance(verify, (str, os.PathLike)):
            try:
                # Path(verify) invokes os.fspath() and raises TypeError on bytes PathLike
                path_obj = Path(verify)
                ca_path = str(verify) if isinstance(verify, str) else str(path_obj)
            except TypeError as err:
                msg = "Security Alert (CWE-295): CA bundle path must be a string path, not bytes."
                raise ValueError(msg) from err

            if not ca_path or not ca_path.strip() or not verify:
                msg = "Security Alert (CWE-295): CA bundle path cannot be empty."
                raise ValueError(msg)

            if _PATH_CONTROL_CHAR_RE.search(ca_path):
                msg = "Security Alert (CWE-295): CA bundle path contains forbidden control characters."
                raise ValueError(msg)

            try:
                path_exists = path_obj.exists()
            except (OSError, ValueError) as err:
                msg = f"Security Alert (CWE-295): Invalid or inaccessible CA bundle path: {ca_path}"
                raise ValueError(msg) from err

            if not path_exists:
                msg = f"Security Alert (CWE-295): CA bundle path does not exist: {ca_path}"
                raise ValueError(msg)
            return ca_path
        msg = f"Security Alert (CWE-295): Invalid TLS verify value of type {type(verify).__name__}."
        raise ValueError(msg)

    @classmethod
    def _parse_and_validate_url(
        cls,
        raw_url: str,
        *,
        allow_implicit_https: bool,
        reject_control_chars: bool,
    ) -> tuple[str, str, bool]:
        """Parse and validate URL scheme, userinfo, and host trust uniformly.

        Returns:
            tuple[str, str, bool]: ``(normalized_url, hostname, is_trusted_host)``.

        Raises:
            ValueError: If URL syntax, userinfo, scheme, or cleartext HTTP policy fails.
        """
        if reject_control_chars and any(c in raw_url for c in ("\r", "\n", "\t")):
            raise ValueError("Security Alert (CWE-113): Control characters detected in URL.")

        normalized = raw_url
        if allow_implicit_https:
            normalized = normalized.strip().replace("\r", "").replace("\n", "")
            if normalized.startswith("//"):
                msg = "Security Alert (CWE-918): Protocol-relative URLs ('//host') are forbidden."
                raise ValueError(msg)

        try:
            parsed = urlparse(normalized)
            if allow_implicit_https and not parsed.scheme:
                normalized = f"https://{normalized}"
                parsed = urlparse(normalized)
            hostname = (parsed.hostname or "").lower()
            scheme = (parsed.scheme or "").lower()
        except ValueError as err:
            raise ValueError("Security Alert: Invalid URL format.") from err

        if parsed.username is not None or parsed.password is not None:
            raise ValueError(
                "Security Alert (CWE-918): Embedded URL userinfo (user@host) is forbidden.",
            )

        if not hostname:
            raise ValueError("Security Alert: Missing hostname in URL.")

        if not scheme or scheme not in cls.ALLOWED_SCHEMES:
            if "sys" in sys.modules:
                sys.audit("mailgun.security.ssrf_scheme_violation", scheme)
            msg = f"Security Alert (CWE-319 / CWE-918): Forbidden URL scheme '{scheme}'."
            raise ValueError(msg)

        if scheme == "http" and hostname not in cls.LOOPBACK_HOSTS:
            msg = (
                "CRITICAL SECURITY (CWE-319): Plaintext HTTP is forbidden; "
                "cleartext HTTP transmission is prohibited. Use HTTPS."
            )
            raise ValueError(msg)

        is_trusted_host = hostname in ALLOWED_HOSTS or hostname.endswith(ALLOWED_SUFFIXES)
        return normalized, hostname, is_trusted_host

    @classmethod
    def sanitize_api_url(cls, raw_url: str) -> str:
        """Sanitize and validate the base API URL to prevent SSRF and Cleartext transmission.

        Args:
            raw_url: The raw URL string to sanitize.

        Returns:
            The sanitized URL string without a trailing slash.
        """
        normalized, hostname, is_trusted_host = cls._parse_and_validate_url(
            raw_url,
            allow_implicit_https=True,
            reject_control_chars=False,
        )
        if not is_trusted_host:
            msg = (
                f"SECURITY WARNING: Invalid API host '{hostname}'. Ensure this is a trusted proxy."
            )
            logger.warning(msg)

        return normalized.rstrip("/")

    @classmethod
    def validate_auth(cls, auth: tuple[str, str] | None) -> tuple[str, str] | None:
        """Sanitize and validate credentials against Header Injection vulnerabilities.

        Args:
            auth: A tuple containing the API user and API key, or None.

        Returns:
            A SecretAuth tuple with cleaned credentials, or None if no auth was provided.

        Raises:
            ValueError: If the API key contains invalid characters (e.g., newlines).
        """
        if auth and isinstance(auth, tuple) and len(auth) == _AUTH_TUPLE_LEN:
            clean_user = str(auth[0]).strip()
            clean_key = str(auth[1]).strip()

            if "\n" in clean_key or "\r" in clean_key:
                raise ValueError("API Key contains invalid characters (Header Injection risk).")

            return SecretAuth((clean_user, clean_key))
        return auth

    @classmethod
    def sanitize_key(cls, key: str) -> str:
        """Normalize and validate the endpoint key from IDE Introspection.

        Args:
            key: The raw endpoint key to sanitize.

        Returns:
            The sanitized and validated endpoint key.

        Raises:
            KeyError: If the resulting key is invalid or empty.
        """
        clean_key: str = key.lower()
        if not cls.SAFE_KEY_PATTERN.fullmatch(clean_key):
            clean_key = re.sub(r"[^a-z0-9_]", "", clean_key)
        if not clean_key:
            msg = f"Invalid endpoint key: {key}"
            raise KeyError(msg)
        return clean_key

    @staticmethod
    def _decode_and_normalize(raw: Any, passes: int = 3) -> str:
        """Iteratively unquote URL-encoded input and apply NFKC Unicode normalization.

        Returns:
            Normalized string after bounded URL-decoding.

        Raises:
            ValueError: If excessive URL encoding (> ``passes`` layers) is detected.
        """
        decoded = str(raw)
        for _ in range(passes):
            new_decoded = unquote(decoded)
            if new_decoded == decoded:
                break
            decoded = new_decoded
        else:
            raise ValueError("Security Alert (CWE-116): Excessive URL encoding detected.")
        return unicodedata.normalize("NFKC", decoded)

    @classmethod
    def sanitize_domain(cls, domain: str | None) -> str | None:
        """Protect against Path Traversal and Encoding Bypasses in URL construction.

        Args:
            domain: Target domain name to sanitize.

        Returns:
            The sanitized domain name or None.

        Raises:
            ValueError: If path traversal characters or excessive encodings are detected.
        """
        if not domain:
            return None

        decoded = cls._decode_and_normalize(domain)

        # Poka-yoke: Cut CRLF and slashes, normalize whitespaces
        safe_domain = cls.CRLF_SLASH_PATTERN.sub("", decoded).strip()

        # Check path traversal after removing slashes ("mytest.com/....//path" -> "mytest.com....path")
        if ".." in safe_domain:
            raise ValueError(
                "CRITICAL SECURITY: Path traversal characters detected in domain parameter.",
            )

        return safe_domain

    @classmethod
    def sanitize_http_method(cls, method: str) -> str:
        """Prevent HTTP Verb Tampering and Attribute Injection.

        Args:
            method: The HTTP method requested.

        Returns:
            A safely formatted HTTP method string.

        Raises:
            ValueError: If the method is not in the allowed list.
        """
        safe_method = str(method).strip().upper()
        if safe_method not in cls.ALLOWED_HTTP_METHODS:
            msg = f"CRITICAL SECURITY: HTTP method '{safe_method}' is prohibited."
            raise ValueError(msg)
        return safe_method

    @classmethod
    def sanitize_timeout(cls, timeout: TimeoutType) -> TimeoutType:
        """Prevent Infinite Timeout Thread Exhaustion (DoS).

        Strict Creation-Time Timeout Constraints & Float Validation.
        Prevents thread pool exhaustion from infinite blocking.
        Enforces a strict maximum boundary of 300 seconds (CWE-400).

        Args:
            timeout: The requested timeout value.

        Returns:
            The safely verified timeout value.

        Raises:
            ValueError: If timeout is None, non-finite, out of bounds, or an invalid tuple.
        """
        if timeout is None:
            msg = (
                "Security Alert (CWE-400): Infinite timeouts are forbidden. Provide a finite value."
            )
            raise ValueError(msg)

        # Extract values from httpx2.Timeout object cleanly
        if hasattr(timeout, "read") and hasattr(timeout, "connect"):
            timeout = (getattr(timeout, "connect", 60.0), getattr(timeout, "read", 60.0))

        def _validate_float(val: Any) -> float:
            """Validate float value.

            Args:
                val: The timeout value.

            Returns:
                The timeout float value.

            Raises:
                TypeError: If the timeout is not a numeric type.
                ValueError: If the timeout is NaN, Infinity, less than/equal to zero, or exceeds 300.
            """
            if isinstance(val, bool) or not isinstance(val, (int, float)):
                msg = f"Timeout must be a numeric value, got {type(val).__name__}"
                raise TypeError(msg)

            # In SecurityGuard._validate_float (mailgun/security.py)
            try:
                f_val = float(val)
            except OverflowError as e:
                raise ValueError("Timeout value exceeds maximum scalar float capacity.") from e

            if math.isnan(f_val) or math.isinf(f_val):
                raise ValueError("Timeout must be a finite number.")
            if f_val <= 0:
                raise ValueError("Timeout must be a strictly positive finite number.")
            if f_val > 300.0:  # noqa: PLR2004
                raise ValueError(
                    "Security Alert: Timeout exceeds maximum allowed boundary of 300 seconds.",
                )

            return f_val

        if isinstance(timeout, tuple):
            expected_tuple_length = 2
            if len(timeout) != expected_tuple_length:
                raise ValueError(
                    "Timeout must be a tuple containing exactly two elements: (connect, read).",
                )
            return _validate_float(timeout[0]), _validate_float(timeout[1])

        return _validate_float(timeout)

    @classmethod
    def filter_safe_kwargs(cls, kwargs: dict[str, Any]) -> dict[str, Any]:
        """Prevent Mass Assignment of internal HTTP client states.

        Args:
            kwargs: Dictionary of keyword arguments passed to the network layer.

        Returns:
            A filtered dictionary containing only allowed low-level HTTP settings.
        """
        return {k: v for k, v in kwargs.items() if k in cls.ALLOWED_KWARGS}

    @staticmethod
    def sanitize_headers(headers: dict[Any, Any] | None) -> dict[str, str] | None:
        """Poka-yoke: Prevent HTTP Header Injection (CWE-113 / RFC 9110).

        Validates header keys and values against CRLF injection, control characters,
        and non-ASCII/non-Latin-1 encodings that cause runtime divergences across
        HTTP engines (requests vs. httpx). Multi-value headers (lists/tuples/sets)
        are safely joined into RFC 9110 comma-delimited strings.

        Args:
            headers: Dictionary of headers to sanitize, or None.

        Returns:
            The sanitized, strictly string-typed headers dictionary, or None if headers is None.

        Raises:
            ValueError: If CRLF sequences or forbidden control characters are detected.
            UnicodeEncodeError: If headers cannot be encoded to ISO-8859-1 (Latin-1).
        """
        if headers is None:
            return None

        sanitized: dict[str, str] = {}
        for raw_key, raw_value in headers.items():
            if raw_key is None:
                continue

            k_str = str(raw_key)

            # Flatten multi-value headers (e.g. list, tuple, set) per RFC 9110
            if isinstance(raw_value, (list, tuple, set)):
                items = [str(item) for item in raw_value if item is not None]
                v_str = ", ".join(items)
            elif raw_value is None:
                v_str = ""
            else:
                v_str = str(raw_value)

            # 1. Block CRLF and forbidden control characters (CWE-113 / RFC 9110)
            if _CONTROL_CHAR_RE.search(k_str) or _CONTROL_CHAR_RE.search(v_str):
                if "sys" in sys.modules:
                    sys.audit("mailgun.security.header_injection", k_str)

                msg = f"CRLF injection detected in header: {k_str}"
                raise ValueError(msg)

            # 2. Strict HTTP Wire Encoding Check (RFC 9110 / ISO-8859-1 Parity)
            try:
                k_str.encode("latin-1")
                v_str.encode("latin-1")
            except UnicodeEncodeError as err:
                if "sys" in sys.modules:
                    sys.audit("mailgun.security.header_encoding_divergence", k_str)
                raise UnicodeEncodeError(
                    err.encoding,
                    err.object,
                    err.start,
                    err.end,
                    f"Header '{k_str}' contains characters outside the ISO-8859-1/Latin-1 standard",
                ) from err

            sanitized[k_str] = v_str

        return sanitized

    @staticmethod
    def validate_no_control_characters(value: str, context: str = "Input") -> None:
        """Poka-yoke: Prevent Control Character Injection (CWE-20 / CWE-113).

        Raises:
            ValueError: If control characters are detected.
        """
        if _CONTROL_CHAR_RE.search(str(value)):
            if "sys" in sys.modules:
                sys.audit("mailgun.security.control_characters", context)

            msg = f"Security Alert (CWE-20): Control characters detected in {context}: {value!r}"
            raise ValueError(msg)

    @classmethod
    def sanitize_path_segment(cls, segment: Any) -> str:
        """Poka-yoke: URL-encode path segments and prevent Path Traversal/Injection.

        Returns:
            The URL-encoded path segment string.

        Raises:
            TypeError: If the segment is a complex container or boolean.
            ValueError: If path traversal or invalid characters are detected.
        """
        if segment is None:
            return ""

        if isinstance(segment, (dict, list, set, tuple, bool)):
            msg = f"Security Alert: Invalid segment type {type(segment).__name__}."
            raise TypeError(msg)

        # CWE-116 & CWE-128: Defeat Double-Encoding bypasses and normalize Unicode
        decoded = cls._decode_and_normalize(segment)

        # 1. CWE-20: Strict path validation
        if _PATH_CONTROL_CHAR_RE.search(decoded):
            if "sys" in sys.modules:
                sys.audit("mailgun.security.control_characters", "path_segment")
            raise ValueError("Security Alert (CWE-20): Forbidden control characters.")

        # 2. CWE-22: Path Traversal
        if ".." in decoded or "/" in decoded or "\\" in decoded:
            if "sys" in sys.modules:
                sys.audit("mailgun.security.path_traversal", decoded)
            raise ValueError("Security Alert (CWE-22): Path traversal attempt.")

        # 3. CWE-94: Template Injection
        if any(marker in decoded for marker in ("{{", "}}", "{%")):
            raise ValueError("Security Alert (CWE-94): Template injection attempt.")

        # 4. CWE-79: XSS
        if _XSS_PATTERN.search(decoded):
            raise ValueError("Security Alert (CWE-79): XSS attempt detected.")

        return quote(decoded, safe="")

    @staticmethod
    def validate_mailgun_url(url: str) -> str:
        """Poka-yoke: Protection against SSRF and API key leakage (CWE-918).

        Returns:
            The validated URL string.

        Raises:
            ValueError: If the URL scheme, host, control characters, or userinfo is invalid.
        """
        _, hostname, is_safe = SecurityGuard._parse_and_validate_url(
            url,
            allow_implicit_https=False,
            reject_control_chars=True,
        )
        if not is_safe:
            if "sys" in sys.modules:
                sys.audit("mailgun.security.ssrf_attempt", url)
            msg = f"Security Alert (CWE-918): Untrusted external hostname '{hostname}'."
            raise ValueError(msg)

        return url

    @staticmethod
    def validate_attachment_path(
        file_path: str | Path,
        safe_base_dir: str | Path | None = None,
    ) -> Path:
        """Poka-yoke: Prevent Path Traversal (CWE-22) when reading attachments.

        Args:
            file_path: The requested file to attach.
            safe_base_dir: The directory that the file MUST reside within.

        Returns:
            A fully resolved, safe Path object.

        Raises:
            ValueError: If the resolved path escapes the safe base directory or is invalid.
        """
        original_path = str(file_path)
        if not original_path or _PATH_CONTROL_CHAR_RE.search(original_path):
            msg = f"Security Alert: Invalid attachment path containing control characters: {original_path!r}"
            raise ValueError(msg)

        try:
            target_path = Path(file_path).resolve()
            is_valid_file = target_path.exists() and target_path.is_file()
        except (OSError, ValueError) as err:
            msg = f"Security Alert: Invalid attachment path or OS resolution error: {file_path}"
            raise ValueError(msg) from err

        if not is_valid_file:
            msg = f"Security Alert: Invalid attachment path or not a file: {file_path}"
            raise ValueError(msg)

        if safe_base_dir is not None:
            try:
                base_path = Path(safe_base_dir).resolve()
            except (OSError, ValueError) as err:
                msg = f"Security Alert: Invalid safe_base_dir path: {safe_base_dir}"
                raise ValueError(msg) from err
            if not target_path.is_relative_to(base_path):
                raise ValueError("Security Alert (CWE-22): Path traversal attempt detected.")
        else:
            # Fallback zero-trust checks if no specific sandbox is provided
            if ".." in original_path:
                raise ValueError(
                    "Security Alert (CWE-22): Path traversal tokens ('..') are explicitly forbidden.",
                )

            # Allow files residing in the OS temporary directory
            with contextlib.suppress(Exception):
                temp_dir = Path(tempfile.gettempdir()).resolve()
                if target_path.is_relative_to(temp_dir):
                    return target_path

            # Cross-platform component and prefix check for sensitive system directories
            forbidden_roots = ("/etc", "/var", "/root", "/boot", "C:\\Windows", "C:\\System32")
            path_str = str(target_path).lower()
            if any(path_str.startswith(root.lower()) for root in forbidden_roots):
                raise ValueError(
                    "Security Alert: Access to sensitive OS system directories is explicitly forbidden.",
                )

            # Cross-platform component check for sensitive system directories
            forbidden_components = {
                "etc",
                "var",
                "sys",
                "proc",
                "dev",
                "windows",
                "system32",
                "root",
                "boot",
            }
            if any(part.lower() in forbidden_components for part in target_path.parts):
                raise ValueError(
                    "Security Alert: Access to sensitive OS system directories is explicitly forbidden.",
                )

        return target_path

    @staticmethod
    def check_file_size(file_path: str | Path, max_size_mb: int = 25) -> None:
        """Guardrail against Out-Of-Memory (OOM) / CWE-400 resource exhaustion.

        Mailgun's API strictly rejects payloads > 25MB. We should fail-fast locally
        instead of wasting memory reading it and wasting bandwidth sending it.

        Raises:
            ValueError: If the file is invalid or exceeds the maximum allowed size.
        """
        path = Path(file_path)

        try:
            is_regular = path.is_file()
            size_bytes = path.stat().st_size if is_regular else 0
        except (OSError, ValueError) as err:
            msg = f"Security Alert (CWE-400): Invalid or inaccessible file path: {path}"
            raise ValueError(msg) from err

        # MUST assert it's a regular file to reject infinite /dev/zero or FIFOs
        if not is_regular:
            msg = f"Security Alert (CWE-400): Path is not a regular file: {path}"
            raise ValueError(msg)

        max_bytes = max_size_mb * 1024 * 1024

        if size_bytes > max_bytes:
            msg = (
                f"Security Alert (CWE-400): File exceeds Mailgun's {max_size_mb}MB limit. "
                f"Detected size: {size_bytes / (1024 * 1024):.2f}MB."
            )
            raise ValueError(msg)

    @staticmethod
    def sanitize_log_trace(value: Any) -> str:
        """Centralized CWE-117 Log Forging protection.

        Returns:
            The sanitized string safe for logging.
        """
        # Force cast to string safely to avoid AttributeError on dicts/ints
        safe_str = str(value)
        # _PATH_CONTROL_CHAR_RE is already defined in your security.py
        return _PATH_CONTROL_CHAR_RE.sub("_", safe_str)

    @staticmethod
    def verify_webhook(
        signing_key: str | bytes,
        token: str,
        timestamp: str | int,
        signature: str,
        max_age_seconds: int = 900,
    ) -> bool:
        """Cryptographically verify a Mailgun webhook signature.

        Protects against CWE-347, CWE-208 (Timing Attacks), and CWE-294 (Replay Attacks).

        Args:
            signing_key: The Mailgun webhook signing key from the dashboard.
            token: The token provided in the webhook payload.
            timestamp: The timestamp provided in the webhook payload.
            signature: The signature provided in the webhook payload.
            max_age_seconds: Maximum allowed age in seconds (default 15m; <=0 disables TTL).

        Returns:
            True if the signature mathematically matches and is within TTL, False otherwise.

        Raises:
            TypeError: If signature components are invalid types.
            ValueError: If cryptographic payload or timestamp is invalid or out of bounds.
        """
        # 1. Type Guard: Prevent AttributeError and Type Confusion
        if not isinstance(token, str) or not isinstance(signature, str):
            raise TypeError("Security Alert: Webhook token and signature must be strings.")

        if not isinstance(signing_key, (str, bytes)):
            raise TypeError("Security Alert: Signing key must be a string or bytes.")

        if not signing_key.strip():
            raise ValueError("Security Alert: Signing key cannot be empty.")

        if isinstance(timestamp, bool):
            raise TypeError("Security Alert: Webhook timestamp cannot be a boolean.")

        if not isinstance(timestamp, (int, str)):
            raise TypeError("Security Alert: Webhook timestamp must be a valid integer.")

        if isinstance(max_age_seconds, bool) or not isinstance(max_age_seconds, (int, float)):
            raise TypeError("Security Alert: max_age_seconds must be a finite int or float.")

        if not math.isfinite(max_age_seconds):
            raise ValueError("Security Alert: max_age_seconds must be finite.")

        if isinstance(timestamp, str):
            stripped_ts = timestamp.strip()
            if (
                not stripped_ts
                or not stripped_ts.isascii()
                or not stripped_ts.lstrip("-+").isdigit()
            ):
                raise TypeError("Security Alert: Webhook timestamp must be an ASCII integer.")
            timestamp = stripped_ts

            # 2. Extract integer for math, but DO NOT mutate the raw timestamp string
        try:
            ts_math = int(timestamp)
        except (ValueError, TypeError) as e:
            raise TypeError("Security Alert: Webhook timestamp must be a valid integer.") from e

        if ts_math < 0:
            raise ValueError("Security Alert: Webhook timestamp cannot be negative.")

        # 3. TTL/Replay Attack Prevention (CWE-294)
        if max_age_seconds > 0:
            try:
                if abs(time.time() - ts_math) > max_age_seconds:
                    logger.warning("Security Alert (CWE-294): Webhook timestamp expired.")
                    return False
            except (TypeError, ValueError, OverflowError) as e:
                # If the timestamp is wildly out of bounds, it's invalid.
                raise ValueError(
                    "Security Alert: Invalid cryptographic payload or timestamp out of bounds.",
                ) from e

        # 4. Canonicalization: Encode securely
        if isinstance(signing_key, str):
            signing_key = signing_key.encode("utf-8")

        # Hash the exact raw string representation, not the integer cast.
        raw_timestamp = str(timestamp)
        msg = f"{raw_timestamp}{token}".encode()

        # 5. Cryptographic Hashing
        expected_mac = hmac.new(key=signing_key, msg=msg, digestmod=hashlib.sha256).hexdigest()

        # 6. Timing Attack Prevention (CWE-208): NEVER use '==' for crypto comparisons.
        return hmac.compare_digest(expected_mac, signature)

    @staticmethod
    def normalize_domain(domain: str | None) -> str:
        """Natively convert internationalized domain names (IDN) to Punycode (RFC 3490).

        This prevents UnicodeEncodeError when HTTP clients (like requests/httpx)
        attempt to route to or build URLs with non-ASCII domains (e.g., Cyrillic).

        Args:
            domain: The target domain or email address.

        Returns:
            The ASCII-safe Punycode string.

        Raises:
            ValueError: If invalid domain name encoding.
        """
        if not domain or not isinstance(domain, str):
            return ""

        if any(c in domain for c in ("\r", "\n", "\x00")):
            msg = "Domain contains illegal control characters"
            raise ValueError(msg)

        try:
            local_part, sep, domain_part = domain.rpartition("@")
            if sep:
                if not domain_part:
                    msg = f"Invalid domain name encoding: {domain}"
                    raise ValueError(msg)
                normalized_host = domain_part.encode("idna").decode("ascii")
                return f"{local_part}@{normalized_host}"
            return domain.encode("idna").decode("ascii")
        except UnicodeError as e:
            msg = f"Invalid domain name encoding: {domain}"
            raise ValueError(msg) from e

    @staticmethod
    def open_safe_file(path: str | os.PathLike[str]) -> BinaryIO:
        """Open a local file safely without following symlinks (CWE-59).

        Uses ``os.O_NOFOLLOW`` when available to prevent symlink TOCTOU traversal,
        falling back cleanly on virtual filesystems (e.g. ``pyfakefs``) that raise
        ``ENOSYS`` or ``NotImplementedError`` while still rejecting symlinks.

        Returns:
            BinaryIO: Opened read-only binary file handle.

        Raises:
            ValueError: If *path* is a symlink or triggers ``ELOOP``.
            OSError: If opening the underlying file descriptor fails.
        """
        path_obj = Path(path)
        if path_obj.is_symlink():
            msg = f"Security Alert (CWE-59): Symlink traversal forbidden: {path}"
            raise ValueError(msg)

        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(path_obj, flags)
        except OSError as err:
            if err.errno == errno.ELOOP:
                msg = f"Security Alert (CWE-59): Symlink traversal forbidden: {path}"
                raise ValueError(msg) from err
            if err.errno == errno.ENOSYS and hasattr(os, "O_NOFOLLOW"):
                if path_obj.is_symlink():
                    msg = f"Security Alert (CWE-59): Symlink traversal forbidden: {path}"
                    raise ValueError(msg) from err
                fd = os.open(path_obj, os.O_RDONLY)
            else:
                raise
        except NotImplementedError:
            if path_obj.is_symlink():
                msg = f"Security Alert (CWE-59): Symlink traversal forbidden: {path}"
                raise ValueError(msg) from None
            return path_obj.open("rb")
        return os.fdopen(fd, "rb")


class SpamReport(TypedDict):
    """Schema for the local deliverability check report."""

    score: float
    issues: list[str]
    is_safe: bool


class _SpamGuardParser(HTMLParser):
    """Internal lightning-fast HTML parser for detecting structural spam triggers."""

    _BLOCKED_TAGS: Final = frozenset({"script", "iframe", "object", "embed", "applet"})

    def __init__(self) -> None:
        super().__init__()
        self.issues: list[str] = []
        self.has_alt_tags = True
        self.image_count = 0
        self.has_scripts = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_lower = tag.lower()
        if tag_lower == "img":
            self.image_count += 1
            attr_dict = dict(attrs)
            if "alt" not in attr_dict or attr_dict["alt"] is None:
                self.has_alt_tags = False

        if tag_lower in self._BLOCKED_TAGS:
            self.has_scripts = True
            if tag_lower == "script":
                self.issues.append(
                    "CRITICAL: <script> tags are strictly forbidden in email clients.",
                )
            else:
                self.issues.append(f"CRITICAL: Blocked executable tag: <{tag_lower}>")

        for attr_name, _ in attrs:
            if _EVENT_ATTR_RE.match(attr_name):
                self.has_scripts = True
                self.issues.append(f"CRITICAL: Blocked inline event handler: {attr_name}")


class SpamGuard:
    """Local static analyzer for email HTML templates."""

    __slots__ = ()

    MAX_HTML_SIZE: Final[int] = 5242880  # 5MB
    # 100KB max payload threshold to prevent ReDoS / Memory Exhaustion
    MAX_HTML_SIZE_BYTES: Final[int] = 100 * 1024  # 100KB

    @classmethod
    def check_html(cls, html_content: str | bytes) -> SpamReport:
        """Natively parse HTML and detect known spam/delivery triggers under 1ms.

        This prevents obvious deliverability penalties without requiring network
        requests to premium 3rd-party validation APIs.

        Returns:
            Dictionary with score, issues, and is_safe keys.

        Raises:
            ValueError: If payload exceeds absolute safety limits (5MB).
        """
        if isinstance(html_content, (bytes, bytearray)):
            html_content = bytes(html_content).decode("utf-8", errors="replace")

        # Memory Optimization: isspace() avoids allocating a new string copy in RAM
        if not html_content or html_content.isspace():
            return {"score": 0.0, "issues": ["HTML content cannot be empty."], "is_safe": False}

        # 1. Fail-fast on >5MB before parsing
        if len(html_content) > cls.MAX_HTML_SIZE:
            raise ValueError("Payload exceeds absolute safety limits for static analysis.")

        # 2. Fail-fast memory/CPU protection (MUST occur before parsing)
        if len(html_content) > cls.MAX_HTML_SIZE_BYTES:
            return {
                "score": 0.0,
                "issues": [
                    f"Payload exceeds 100KB ({len(html_content) / 1024:.1f}KB). Validation aborted.",
                ],
                "is_safe": False,
            }

        if not html_content.isascii():
            byte_size = len(html_content.encode("utf-8"))
            if byte_size > cls.MAX_HTML_SIZE_BYTES:
                return {
                    "score": 0.0,
                    "issues": [
                        f"Payload exceeds 100KB ({byte_size / 1024:.1f}KB). Validation aborted.",
                    ],
                    "is_safe": False,
                }

        # 3. Safe to execute synchronous parsing
        parser = _SpamGuardParser()
        try:
            parser.feed(html_content)
            parser.close()
        except Exception as e:  # ruff: ignore[blind-except]
            return {"score": 0.0, "issues": [f"Fatal HTML parsing error: {e}"], "is_safe": False}

        issues = parser.issues
        score = 100.0
        safe_score = 80.0

        if parser.image_count > 0 and not parser.has_alt_tags:
            issues.append("Missing 'alt' attributes on images. This triggers spam filters.")
            score -= 15.0

        if parser.has_scripts:
            score -= 50.0

        score = max(0.0, score)
        return {"score": score, "issues": issues, "is_safe": score >= safe_score}


class IdempotencyGuard:
    """Deterministic idempotency key generator for protection against duplicate requests."""

    __slots__ = ()

    @staticmethod
    def _deep_sanitize(data: Any, depth: int = 0, seen: set[int] | None = None) -> Any:
        """Sanitize nested structures against circular references and recursion overflow.

        Args:
            data: The arbitrary payload data to sanitize.
            depth: The current recursion depth.
            seen: Set of visited object IDs to detect cycles.

        Returns:
            A sanitized structure with pruned cycles and depth limits.
        """
        if seen is None:
            seen = set()
        if id(data) in seen:
            return "[Circular]"
        if depth > _MAX_IDEMPOTENCY_DEPTH:
            return "[MaxDepth]"

        if isinstance(data, dict):
            obj_id = id(data)
            seen.add(obj_id)
            try:
                return {
                    str(k): IdempotencyGuard._deep_sanitize(v, depth + 1, seen)
                    for k, v in data.items()
                }
            finally:
                seen.discard(obj_id)
        if isinstance(data, (list, tuple, set, frozenset)):
            obj_id = id(data)
            seen.add(obj_id)
            try:
                return [IdempotencyGuard._deep_sanitize(item, depth + 1, seen) for item in data]
            finally:
                seen.discard(obj_id)
        return data

    @staticmethod
    def _hash_readable_stream(file_obj: Any) -> str:
        """Compute a SHA-256 hex digest for a seekable/readable stream without mutating its cursor.

        Returns:
            str: SHA-256 hex digest of the stream contents.
        """
        seekable_fn = getattr(file_obj, "seekable", None)
        is_seekable = callable(seekable_fn) and bool(seekable_fn())
        can_seek = is_seekable or (
            seekable_fn is None
            and hasattr(file_obj, "seek")
            and callable(file_obj.seek)
            and hasattr(file_obj, "tell")
            and callable(file_obj.tell)
        )
        if not can_seek:
            return hashlib.sha256(repr(file_obj).encode("utf-8")).hexdigest()

        try:
            current_pos = file_obj.tell()
            file_obj.seek(0)
        except (OSError, ValueError):
            return hashlib.sha256(repr(file_obj).encode("utf-8")).hexdigest()

        file_hash = hashlib.sha256()
        try:
            while chunk := file_obj.read(65536):
                file_hash.update(chunk if isinstance(chunk, bytes) else str(chunk).encode("utf-8"))
        finally:
            with contextlib.suppress(OSError, ValueError):
                file_obj.seek(current_pos)
        return file_hash.hexdigest()

    @classmethod
    def _fingerprint_file_item(cls, f_item: Any) -> str:
        """Compute a deterministic fingerprint string for a single attachment entry.

        Returns:
            str: Deterministic ``<field>_<sha256>`` fingerprint.
        """
        if isinstance(f_item, (tuple, list)) and len(f_item) > 1 and f_item[1] is not None:
            field_name = str(f_item[0])
            file_data = f_item[1]
        else:
            field_name = "attachment"
            file_data = f_item

        file_obj = (
            file_data[1]
            if isinstance(file_data, (tuple, list)) and len(file_data) > 1
            else file_data
        )
        if isinstance(file_obj, (bytes, bytearray)):
            sig = hashlib.sha256(file_obj).hexdigest()
        elif hasattr(file_obj, "read") and callable(file_obj.read):
            sig = cls._hash_readable_stream(file_obj)
        else:
            sig = hashlib.sha256(str(file_obj).encode("utf-8")).hexdigest()
        return f"{field_name}_{sig}"

    @classmethod
    def generate_key(
        cls,
        domain: str,
        payload: dict[str, Any],
        files: list[Any] | None = None,
    ) -> str:
        """Generates a unique, collision-resistant SHA-256 fingerprint of the message payload.

        Returns:
            SHA-256 fingerprint hex digest.
        """
        fingerprint_data: dict[str, Any] = {
            "domain": domain,
            "from": payload.get("from"),
            "to": payload.get("to"),
            "cc": payload.get("cc"),
            "bcc": payload.get("bcc"),
            "subject": payload.get("subject"),
            "template": payload.get("template"),
            "text": payload.get("text"),
            "html": payload.get("html"),
            "v_variables": {k: v for k, v in payload.items() if str(k).startswith("v:")},
            "h_headers": {
                k: v
                for k, v in payload.items()
                if str(k).startswith("h:") and str(k).lower() != "h:x-idempotency-key"
            },
        }
        if files:
            fingerprint_data["files"] = [cls._fingerprint_file_item(item) for item in files]

        safe_data = cls._deep_sanitize(fingerprint_data)
        serialized = json_dumps(safe_data, sort_keys=True, default=str)
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()
