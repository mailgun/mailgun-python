"""Internal JSON serialization helpers with optional ``orjson`` fast-path."""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, Any, Final


MIN_SAFE_ORJSON_VERSION: Final[tuple[int, int, int]] = (3, 13, 1)
_VERSION_RE: Final[re.Pattern[str]] = re.compile(r"^(\d+)\.(\d+)\.(\d+)(?:\.post\d+)?$")


def _is_safe_orjson(_orjson_mod: Any) -> bool:
    """Return True if *_orjson_mod* is safe from CERT VU#691395 (orjson <= 3.13.0)."""
    if _orjson_mod is None:
        return False
    version_attr = getattr(_orjson_mod, "__version__", None)
    if version_attr is None:
        # Allow synthetic in-memory test modules that omit __version__, __spec__, and __file__.
        return (
            getattr(_orjson_mod, "__spec__", None) is None
            and getattr(_orjson_mod, "__file__", None) is None
        )
    if not isinstance(version_attr, str):
        return False
    match = _VERSION_RE.fullmatch(version_attr.strip())
    if match is None:
        return False
    parsed = (int(match.group(1)), int(match.group(2)), int(match.group(3)))
    return parsed >= MIN_SAFE_ORJSON_VERSION


_orjson: Any
try:
    import orjson as _orjson_mod

    _orjson = _orjson_mod if _is_safe_orjson(_orjson_mod) else None
except ImportError:  # pragma: no cover
    _orjson = None


if TYPE_CHECKING:
    from collections.abc import Callable


HAS_ORJSON: Final[bool] = _orjson is not None


def dumps(
    obj: Any,
    *,
    sort_keys: bool = False,
    default: Callable[[Any], Any] | None = str,
) -> str:
    """Serialize *obj* to a compact JSON string.

    Uses ``orjson`` when available and falls back to stdlib ``json`` on
    missing dependency or ``orjson``-unsupported edge cases (e.g. >64-bit ints).

    Returns:
        Compact JSON string representation of *obj*.
    """
    if _orjson is not None:
        option = _orjson.OPT_NON_STR_KEYS
        if sort_keys:
            option |= _orjson.OPT_SORT_KEYS
        try:
            encoded: bytes = _orjson.dumps(obj, default=default, option=option)
            return encoded.decode("utf-8")
        except (TypeError, ValueError):
            # Fallback to stdlib json for >64-bit ints or non-orjson edge cases
            pass

    return json.dumps(
        obj,
        sort_keys=sort_keys,
        separators=(",", ":"),
        default=default,
        allow_nan=False,
    )


def loads(data: str | bytes | bytearray) -> Any:
    """Deserialize a JSON string or bytes-like object into Python values.

    Returns:
        The deserialized Python object.
    """
    if _orjson is not None:
        return _orjson.loads(data)
    return json.loads(data)
