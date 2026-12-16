import contextlib
import logging
import re
from collections.abc import Mapping
from typing import Any, Final


class RedactingFilter(logging.Filter):
    """Centralized Log Sanitization Filter (CWE-316, CWE-117).

    Scrubs Mailgun private, public, 32-8-8 hex, Bearer/JWT, and Basic credential patterns.
    """

    JWT_PATTERN: Final[re.Pattern[str]] = re.compile(r"\beyJ[\w-]{8,}\.eyJ[\w-]{8,}\.[\w\-+/=]{8,}")
    SECRET_PATTERN: Final[re.Pattern[str]] = re.compile(
        r"(key-|pubkey-|Bearer\s+|Basic\s+)[\w\-+/=]+(?:\.[\w\-+/=]+)*"
    )
    HEX_KEY_PATTERN: Final[re.Pattern[str]] = re.compile(
        r"\b[0-9a-fA-F]{32}-[0-9a-fA-F]{8}-[0-9a-fA-F]{8}\b"
    )
    URL_USERINFO_PATTERN: Final[re.Pattern[str]] = re.compile(r"(https?://[^:/@\s]+:)([^@\s]+)(@)")
    MAX_REDACTION_DEPTH: Final[int] = 5

    # Standard LogRecord attributes to ignore for maximum performance
    _STANDARD_ATTRS: Final[frozenset[str]] = frozenset(
        {
            "args",
            "asctime",
            "created",
            "exc_info",
            "exc_text",
            "filename",
            "funcName",
            "levelname",
            "levelno",
            "lineno",
            "message",
            "module",
            "msecs",
            "msg",
            "name",
            "pathname",
            "process",
            "processName",
            "relativeCreated",
            "stack_info",
            "thread",
            "threadName",
            "taskName",
        },
    )

    def _redact_str(self, data: str) -> str:
        """Sanitize a string using the compiled regex pattern.

        Args:
            data: The string to sanitize.

        Returns:
            The sanitized string with matching secrets redacted.
        """
        try:
            redacted = self.JWT_PATTERN.sub("[REDACTED_JWT]", str(data))
            redacted = self.SECRET_PATTERN.sub(r"\1[REDACTED]", redacted)
            redacted = self.URL_USERINFO_PATTERN.sub(r"\1[REDACTED]\3", redacted)
            return self.HEX_KEY_PATTERN.sub("[REDACTED]", redacted)
        except Exception:  # ruff: ignore[blind-except]
            return str(data) if isinstance(data, str) else ""

    def _redact_dict(self, data: Mapping[Any, Any], depth: int) -> Any:
        """Recursively sanitize mapping values into a dictionary.

        Args:
            data: The mapping to sanitize.
            depth: The current recursion depth.

        Returns:
            A sanitized dictionary with redacted values.
        """
        try:
            return {
                self._deep_redact(k, depth + 1): self._deep_redact(v, depth + 1)
                for k, v in list(data.items())
            }
        except Exception:  # ruff: ignore[blind-except]
            return data

    def _redact_list(self, data: list[Any], depth: int) -> list[Any]:
        """Recursively sanitize list items.

        Args:
            data: The list to sanitize.
            depth: The current recursion depth.

        Returns:
            A sanitized list with redacted values.
        """
        try:
            return [self._deep_redact(item, depth + 1) for item in data]
        except Exception:  # ruff: ignore[blind-except]
            return data

    def _redact_set(self, data: set[Any] | frozenset[Any], depth: int) -> Any:
        """Recursively sanitize set items with unhashable fallback.

        Args:
            data: The set or frozenset to sanitize.
            depth: The current recursion depth.

        Returns:
            A sanitized set, frozenset, or list with redacted values.
        """
        try:
            redacted = {self._deep_redact(item, depth + 1) for item in data}
            return type(data)(redacted)
        except TypeError:
            # Fallback if redacted items become unhashable (e.g. dicts/lists)
            try:
                return [self._deep_redact(item, depth + 1) for item in data]
            except Exception:  # ruff: ignore[blind-except]
                return data
        except Exception:  # ruff: ignore[blind-except]
            return data

    def _redact_tuple(self, data: tuple[Any, ...], depth: int) -> tuple[Any, ...]:
        """Recursively sanitize tuple items preserving namedtuple structure.

        Args:
            data: The tuple to sanitize.
            depth: The current recursion depth.

        Returns:
            A sanitized tuple or NamedTuple instance with redacted values.
        """
        try:
            redacted_items = tuple(self._deep_redact(item, depth + 1) for item in data)
        except Exception:  # ruff: ignore[blind-except]
            return data
        else:
            if hasattr(data, "_fields"):  # Safely unpack NamedTuples
                with contextlib.suppress(TypeError, ValueError):
                    return type(data)(*redacted_items)
            return redacted_items

    def _redact_object(self, data: Any, depth: int) -> Any:
        """Recursively sanitize custom objects, dataclasses, and Pydantic models.

        Args:
            data: The object instance to sanitize.
            depth: The current recursion depth.

        Returns:
            A sanitized representation of the object.
        """
        with contextlib.suppress(
            AttributeError, TypeError, ValueError, RuntimeError, RecursionError
        ):
            if hasattr(data, "model_dump") and callable(data.model_dump):
                return self._deep_redact(data.model_dump(), depth + 1)

        with contextlib.suppress(
            AttributeError, TypeError, ValueError, RuntimeError, RecursionError
        ):
            if hasattr(data, "__dict__"):
                return self._deep_redact(vars(data), depth + 1)

        try:
            str_val = str(data)
        except Exception:  # ruff: ignore[blind-except]
            return "<UNSTRINGIFIABLE_OBJECT>"

        return self._redact_str(str_val)

    def _deep_redact(self, data: Any, depth: int = 0) -> Any:
        """Recursively sanitize strings, dictionaries, and iterables safely.

        Args:
            data: The data structure to sanitize.
            depth: The current recursion depth.

        Returns:
            A safely sanitized copy of the input data with secrets redacted.
        """
        if depth > self.MAX_REDACTION_DEPTH:
            return "<MAX_DEPTH_REDACTED>"

        if isinstance(data, str):
            return self._redact_str(data)
        if isinstance(data, (int, float, bool, type(None))):
            return data

        try:
            if isinstance(data, Mapping):
                return self._redact_dict(data, depth)
            if isinstance(data, list):
                return self._redact_list(data, depth)
            if isinstance(data, (set, frozenset)):
                return self._redact_set(data, depth)
            if isinstance(data, tuple):
                return self._redact_tuple(data, depth)

            return self._redact_object(data, depth)
        except (TypeError, ValueError, AttributeError, RuntimeError, RecursionError):
            return data

    def filter(self, record: logging.LogRecord) -> bool:
        """Filter out sensitive secrets from log records safely.

        Args:
            record: The logging record to inspect and redact.

        Returns:
            True to allow the record to be logged.
        """
        try:
            # 1. Redact tuple/mapping args WITHOUT changing formatting semantics
            raw_args: Any = record.args
            if raw_args:
                if isinstance(raw_args, tuple):
                    record.args = tuple(self._deep_redact(arg, 0) for arg in raw_args)
                elif isinstance(raw_args, Mapping):
                    record.args = {k: self._deep_redact(v, 0) for k, v in list(raw_args.items())}
                elif isinstance(raw_args, list):
                    record.args = [self._deep_redact(item, 0) for item in raw_args]  # type: ignore[assignment]
                else:
                    record.args = self._deep_redact(raw_args, 0)

            # 2. Redact cross-boundary format expansions before mutating record.msg
            cross_boundary_redacted = False
            if isinstance(record.msg, str) and record.args:
                with contextlib.suppress(TypeError, ValueError, KeyError):
                    formatted = record.getMessage()
                    redacted_formatted = self._redact_str(formatted)
                    if redacted_formatted != formatted:
                        record.msg = redacted_formatted
                        record.args = None
                        cross_boundary_redacted = True

            # 3. Redact primary message when not already resolved via formatted output
            if not cross_boundary_redacted:
                if isinstance(record.msg, str):
                    record.msg = self._redact_str(record.msg)
                elif record.msg is not None:
                    record.msg = self._deep_redact(record.msg, 0)

            if record.exc_info and not record.exc_text:
                with contextlib.suppress(Exception):
                    record.exc_text = logging.Formatter().formatException(record.exc_info)

            if isinstance(record.exc_text, str):
                record.exc_text = self._redact_str(record.exc_text)

            # 3. Redact dynamically injected 'extra' attributes
            extra_keys = [k for k in list(record.__dict__.keys()) if k not in self._STANDARD_ATTRS]
            for attr_name in extra_keys:
                record.__dict__[attr_name] = self._deep_redact(record.__dict__[attr_name], 0)
        except (TypeError, ValueError, AttributeError, KeyError, RuntimeError, RecursionError):
            # Never let logging filters crash application execution
            return True

        return True
