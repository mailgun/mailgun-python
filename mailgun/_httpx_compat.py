"""Compatibility layer for optional ``httpx2`` async transport."""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING, Any


if TYPE_CHECKING:
    HAS_HTTPX2: bool
    httpx: Any

_httpx2_lock = threading.RLock()
_httpx2_cache: list[Any] = []


def get_httpx2() -> Any:
    """Lazily import and cache the optional ``httpx2`` module in a thread-safe manner.

    Returns:
        Any: The ``httpx2`` module if installed, otherwise ``None``.
    """
    if _httpx2_cache:
        try:
            return _httpx2_cache[0]
        except IndexError:
            # Concurrent _httpx2_cache.clear() race; fall through to _httpx2_lock.
            _ = None

    with _httpx2_lock:
        if _httpx2_cache:
            return _httpx2_cache[0]
        try:
            import httpx2 as mod  # ruff: ignore[import-outside-top-level]
        except ImportError:
            mod = None
        _httpx2_cache.append(mod)
        return mod


def require_httpx2() -> Any:
    """Return the optional ``httpx2`` module or raise an actionable ``ImportError``.

    Returns:
        Any: The imported ``httpx2`` module.

    Raises:
        ImportError: If ``httpx2`` is not installed.
    """
    mod = get_httpx2()
    if mod is None:
        msg = "AsyncClient requires the 'async' extra. Install it with: pip install 'mailgun[async]'"
        raise ImportError(msg)
    return mod


def __getattr__(name: str) -> Any:
    """Resolve ``httpx`` and ``HAS_HTTPX2`` lazily without eager ``httpx2`` import.

    Returns:
        Any: The lazily loaded ``httpx2`` module (or ``None``) or availability bool.

    Raises:
        AttributeError: If ``name`` is not a supported compatibility export.
    """
    if name == "httpx":
        return get_httpx2()
    if name == "HAS_HTTPX2":
        return get_httpx2() is not None
    msg = f"module {__name__!r} has no attribute {name!r}"
    raise AttributeError(msg)


__all__ = ["HAS_HTTPX2", "get_httpx2", "httpx", "require_httpx2"]
