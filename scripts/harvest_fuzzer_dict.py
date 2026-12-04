#!/usr/bin/env python3
"""Deterministic libFuzzer dictionary harvester for ``tests/fuzz/fuzz.dict``.

Extracts string tokens from ``mailgun/routes.py``, ``mailgun/handlers/*.py``,
``mailgun/security.py``, ``tests/integration/fixtures/openapi_operations_manifest.json``
(if present), and optional libFuzzer ``fuzz_output.log`` files, formatting them as
sorted, escaped 1..128-byte libFuzzer dictionary entries.
"""

from __future__ import annotations

import argparse
import ast
import json
import string
import sys
from pathlib import Path
from typing import Final


REPO_ROOT: Final[Path] = Path(__file__).resolve().parent.parent
DEFAULT_DICT_PATH: Final[Path] = REPO_ROOT / "tests" / "fuzz" / "fuzz.dict"
DEFAULT_MANIFEST_PATH: Final[Path] = (
    REPO_ROOT / "tests" / "integration" / "fixtures" / "openapi_operations_manifest.json"
)
MIN_TOKEN_BYTES: Final[int] = 1
MAX_TOKEN_BYTES: Final[int] = 128
_PRINTABLE_MIN: Final[int] = 0x20
_PRINTABLE_MAX: Final[int] = 0x7E
_MIN_QUOTED_LEN: Final[int] = 2
_MAX_SPACE_TOKEN_LEN: Final[int] = 64
_FOUR_CHAR_ESCAPE_LEN: Final[int] = 4
_MAX_BYTE_VAL: Final[int] = 0xFF
_OCTAL_CHARS: Final[frozenset[str]] = frozenset(string.octdigits)
_SIMPLE_ESCAPES: Final[dict[str, int]] = {
    "\\": ord("\\"),
    '"': ord('"'),
    "n": 0x0A,
    "r": 0x0D,
    "t": 0x09,
}
_REC_DICT_START: Final[str] = "###### Recommended dictionary."
_REC_DICT_END: Final[str] = "###### End of recommended dictionary."


def escape_dict_token(raw: bytes) -> str:
    """Format raw bytes as a libFuzzer dictionary line.

    Args:
        raw: Raw token bytes (1..128 bytes).

    Returns:
        str: Quoted and escaped dictionary entry.
    """
    parts: list[str] = ['"']
    for byte in raw:
        if byte == ord("\\"):
            parts.append("\\\\")
        elif byte == ord('"'):
            parts.append('\\"')
        elif _PRINTABLE_MIN <= byte <= _PRINTABLE_MAX:
            parts.append(chr(byte))
        else:
            parts.append(f"\\x{byte:02x}")
    parts.append('"')
    return "".join(parts)


def _consume_escape(inner: str, idx: int) -> tuple[int, int] | None:
    """Decode a backslash escape sequence starting at ``inner[idx]``.

    Args:
        inner: Unquoted body of a dictionary line.
        idx: Current character offset pointing at double slashes.

    Returns:
        tuple[int, int] | None: ``(decoded_byte, chars_consumed)`` or ``None`` if not a valid escape.
    """
    if idx + 1 >= len(inner):
        return None
    nxt = inner[idx + 1]
    if nxt == "x" and idx + _FOUR_CHAR_ESCAPE_LEN <= len(inner):
        hex_part = inner[idx + 2 : idx + _FOUR_CHAR_ESCAPE_LEN]
        try:
            return int(hex_part, 16), _FOUR_CHAR_ESCAPE_LEN
        except ValueError:
            return None
    if idx + _FOUR_CHAR_ESCAPE_LEN <= len(inner):
        oct_part = inner[idx + 1 : idx + _FOUR_CHAR_ESCAPE_LEN]
        if all(ch in _OCTAL_CHARS for ch in oct_part):
            val = int(oct_part, 8)
            if val <= _MAX_BYTE_VAL:
                return val, _FOUR_CHAR_ESCAPE_LEN
    if nxt in _SIMPLE_ESCAPES:
        return _SIMPLE_ESCAPES[nxt], 2
    return None


def unescape_dict_line(line: str) -> bytes | None:
    """Parse a single libFuzzer dictionary line into raw bytes.

    Args:
        line: Line from ``fuzz.dict`` or a libFuzzer recommended dictionary block.

    Returns:
        bytes | None: Unescaped token bytes, or ``None`` for comments/blank lines.
    """
    stripped = line.strip()
    if not stripped or stripped.startswith("#"):
        return None
    uses_marker = '" # Uses:'
    if uses_marker in stripped:
        prefix = stripped.rsplit(uses_marker, 1)[0]
        stripped = f'{prefix}"'
    if not (stripped.startswith('"') and stripped.endswith('"')) or len(stripped) < _MIN_QUOTED_LEN:
        return None
    inner = stripped[1:-1]
    out = bytearray()
    idx = 0
    while idx < len(inner):
        if inner[idx] == "\\":
            decoded = _consume_escape(inner, idx)
            if decoded is not None:
                byte_val, width = decoded
                out.append(byte_val)
                idx += width
                continue
        out.extend(inner[idx].encode("utf-8"))
        idx += 1
    return bytes(out)


def extract_recommended_from_logs(logs_dir: Path) -> tuple[list[bytes], int]:
    """Extract recommended dictionary tokens from ``logs/*/fuzz_output.log``.

    Args:
        logs_dir: Directory containing per-fuzzer log subdirectories.

    Returns:
        tuple[list[bytes], int]: Extracted valid token bytes and count of log files scanned.
    """
    if not logs_dir.is_dir():
        return [], 0
    log_files = sorted(logs_dir.glob("*/fuzz_output.log"))
    extracted: list[bytes] = []
    for log_file in log_files:
        in_block = False
        for raw_line in log_file.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw_line.strip()
            if line.startswith(_REC_DICT_START):
                in_block = True
                continue
            if line.startswith(_REC_DICT_END):
                in_block = False
                continue
            if in_block and line.startswith('"'):
                parsed = unescape_dict_line(line)
                if parsed is not None and MIN_TOKEN_BYTES <= len(parsed) <= MAX_TOKEN_BYTES:
                    extracted.append(parsed)
    return extracted, len(log_files)


def _extract_ast_strings(py_file: Path) -> set[bytes]:
    tokens: set[bytes] = set()
    if not py_file.is_file():
        return tokens
    tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            val = node.value.strip()
            if not val or (" " in val and len(val) > _MAX_SPACE_TOKEN_LEN):
                continue
            raw = val.encode("utf-8")
            if MIN_TOKEN_BYTES <= len(raw) <= MAX_TOKEN_BYTES:
                tokens.add(raw)
    return tokens


def _extract_manifest_tokens(manifest_path: Path) -> set[bytes]:
    tokens: set[bytes] = set()
    if not manifest_path.is_file():
        return tokens
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    for op in payload.get("operations", []):
        if not isinstance(op, dict):
            continue
        for field in ("path_template", "expected_path", "route_key", "method", "version"):
            val = op.get(field)
            if isinstance(val, str) and val:
                raw = val.encode("utf-8")
                if MIN_TOKEN_BYTES <= len(raw) <= MAX_TOKEN_BYTES:
                    tokens.add(raw)
    return tokens


def harvest_tokens(
    repo_root: Path = REPO_ROOT,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
) -> set[bytes]:
    """Harvest deterministic fuzzer tokens from SDK sources and OpenAPI manifest.

    Args:
        repo_root: Repository root directory.
        manifest_path: Path to optional ``openapi_operations_manifest.json``.

    Returns:
        set[bytes]: Harvested 1..128-byte raw token set.
    """
    tokens: set[bytes] = set()
    tokens.update(_extract_ast_strings(repo_root / "mailgun" / "routes.py"))
    tokens.update(_extract_ast_strings(repo_root / "mailgun" / "security.py"))
    handlers_dir = repo_root / "mailgun" / "handlers"
    if handlers_dir.is_dir():
        for handler_file in sorted(handlers_dir.glob("*.py")):
            tokens.update(_extract_ast_strings(handler_file))
    tokens.update(_extract_manifest_tokens(manifest_path))
    return tokens


def load_existing_dict_tokens(dict_path: Path) -> set[bytes]:
    """Load valid 1..128-byte tokens from an existing ``fuzz.dict`` file.

    Args:
        dict_path: Path to ``fuzz.dict``.

    Returns:
        set[bytes]: Existing parsed token bytes.
    """
    tokens: set[bytes] = set()
    if not dict_path.is_file():
        return tokens
    for line in dict_path.read_text(encoding="utf-8").splitlines():
        parsed = unescape_dict_line(line)
        if parsed is not None and MIN_TOKEN_BYTES <= len(parsed) <= MAX_TOKEN_BYTES:
            tokens.add(parsed)
    return tokens


def render_dict(tokens: set[bytes]) -> str:
    """Render sorted, escaped libFuzzer dictionary text.

    Args:
        tokens: Set of raw token bytes.

    Returns:
        str: Formatted dictionary file contents.
    """
    lines = sorted(
        escape_dict_token(tok) for tok in tokens if MIN_TOKEN_BYTES <= len(tok) <= MAX_TOKEN_BYTES
    )
    return "\n".join(lines) + ("\n" if lines else "")


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for fuzzer dictionary harvesting.

    Returns:
        int: Process exit code (``0`` on success, ``1`` on check mismatch).
    """
    parser = argparse.ArgumentParser(
        description="Harvest Mailgun SDK tokens into tests/fuzz/fuzz.dict.",
    )
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--check",
        action="store_true",
        help="Verify tests/fuzz/fuzz.dict contains all harvested tokens.",
    )
    mode_group.add_argument(
        "--write",
        action="store_true",
        help="Write merged, sorted, escaped tokens to tests/fuzz/fuzz.dict.",
    )
    parser.add_argument(
        "--dict-path",
        type=Path,
        default=DEFAULT_DICT_PATH,
        help="Target fuzzer dictionary path (default: tests/fuzz/fuzz.dict).",
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=DEFAULT_MANIFEST_PATH,
        help="Optional OpenAPI operations manifest JSON path.",
    )
    parser.add_argument(
        "--logs-dir",
        type=Path,
        default=None,
        help="Optional directory containing */fuzz_output.log files to harvest recommended tokens.",
    )
    args = parser.parse_args(argv)

    harvested = harvest_tokens(REPO_ROOT, args.manifest)
    existing = load_existing_dict_tokens(args.dict_path)
    recommended_set: set[bytes] = set()

    if args.logs_dir is not None:
        recommended_list, log_count = extract_recommended_from_logs(args.logs_dir)
        recommended_set = set(recommended_list)
        newly_discovered = recommended_set - existing - harvested
        sys.stdout.write(
            f"[DICT] Extracted {len(recommended_list)} recommended entries "
            f"({len(newly_discovered)} new) from {log_count} fuzzer logs.\n",
        )

    if args.write:
        merged = existing | harvested | recommended_set
        args.dict_path.parent.mkdir(parents=True, exist_ok=True)
        args.dict_path.write_text(render_dict(merged), encoding="utf-8")
        sys.stdout.write(
            f"Wrote {len(merged)} tokens ({len(harvested)} harvested) to {args.dict_path}\n",
        )
        return 0

    missing = harvested - existing
    if args.check:
        if missing:
            sys.stderr.write(
                f"Fuzzer dict {args.dict_path} is missing {len(missing)} harvested tokens. "
                "Run with --write to update.\n",
            )
            return 1
        sys.stdout.write(
            f"Fuzzer dict check PASS ({len(existing)} existing, {len(harvested)} harvested)\n",
        )
        return 0

    sys.stdout.write(
        f"Harvested {len(harvested)} tokens (existing={len(existing)}, missing={len(missing)})\n",
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
