#!/usr/bin/env python3
"""Deterministic libFuzzer dictionary harvester for ``tests/fuzz/fuzz.dict``.

Extracts string tokens from ``mailgun/routes.py``, ``mailgun/handlers/*.py``,
``mailgun/security.py``, and ``tests/integration/fixtures/openapi_operations_manifest.json``
(if present), formats them as sorted, escaped 1..128-byte libFuzzer dictionary
entries, and supports ``--check`` and ``--write`` modes.
"""

from __future__ import annotations

import argparse
import ast
import json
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


def unescape_dict_line(line: str) -> bytes | None:
    """Parse a single libFuzzer dictionary line into raw bytes.

    Args:
        line: Line from ``fuzz.dict``.

    Returns:
        bytes | None: Unescaped token bytes, or ``None`` for comments/blank lines.
    """
    stripped = line.strip()
    if not stripped or stripped.startswith("#"):
        return None
    if not (stripped.startswith('"') and stripped.endswith('"')) or len(stripped) < 2:  # ruff: ignore[magic-value-comparison]
        return None
    inner = stripped[1:-1]
    out = bytearray()
    idx = 0
    while idx < len(inner):
        ch = inner[idx]
        if ch == "\\" and idx + 1 < len(inner):
            nxt = inner[idx + 1]
            if nxt == "x" and idx + 3 < len(inner):
                hex_part = inner[idx + 2 : idx + 4]
                try:
                    out.append(int(hex_part, 16))
                    idx += 4
                    continue
                except ValueError:
                    # Fall back to literal characters on invalid hex escape
                    pass
            if nxt in {"\\", '"'}:
                out.append(ord(nxt))
                idx += 2
                continue
            if nxt == "n":
                out.append(0x0A)
                idx += 2
                continue
            if nxt == "r":
                out.append(0x0D)
                idx += 2
                continue
            if nxt == "t":
                out.append(0x09)
                idx += 2
                continue
        out.extend(ch.encode("utf-8"))
        idx += 1
    return bytes(out)


def _extract_ast_strings(py_file: Path) -> set[bytes]:
    tokens: set[bytes] = set()
    if not py_file.is_file():
        return tokens
    tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            val = node.value.strip()
            if not val or (" " in val and len(val) > 64):  # ruff: ignore[magic-value-comparison]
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
    args = parser.parse_args(argv)

    harvested = harvest_tokens(REPO_ROOT, args.manifest)
    existing = load_existing_dict_tokens(args.dict_path)

    if args.write:
        merged = existing | harvested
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
