"""Stamp CycloneDX SBOM root component metadata with package name, version, and PURL."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Final


DEFAULT_PACKAGE_NAME: Final[str] = "mailgun"


def _require_non_empty(value: str, flag_name: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        msg = f"{flag_name} must be a non-empty string."
        raise ValueError(msg)
    return cleaned


def stamp_sbom(
    sbom_path: Path,
    *,
    version: str,
    name: str = DEFAULT_PACKAGE_NAME,
    purl: str | None = None,
) -> dict[str, Any]:
    """Update CycloneDX SBOM ``metadata.component`` with ``name``, ``version``, and ``purl``.

    Returns:
        Updated CycloneDX SBOM JSON document.

    Raises:
        TypeError: If SBOM root, metadata, or component is not a JSON object.
    """
    clean_name = _require_non_empty(name, "--name")
    clean_version = _require_non_empty(version, "--version")
    resolved_purl = (
        _require_non_empty(purl, "--purl")
        if purl is not None
        else f"pkg:pypi/{clean_name}@{clean_version}"
    )

    resolved_path = sbom_path.resolve()
    doc: Any = json.loads(resolved_path.read_text(encoding="utf-8"))
    if not isinstance(doc, dict):
        msg = f"SBOM root document in {sbom_path} must be a JSON object."
        raise TypeError(msg)

    metadata = doc.setdefault("metadata", {})
    if not isinstance(metadata, dict):
        msg = f"SBOM 'metadata' field in {sbom_path} must be a JSON object."
        raise TypeError(msg)

    component = metadata.setdefault("component", {})
    if not isinstance(component, dict):
        msg = f"SBOM 'metadata.component' field in {sbom_path} must be a JSON object."
        raise TypeError(msg)

    component["name"] = clean_name
    component["version"] = clean_version
    component["purl"] = resolved_purl
    resolved_path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    return doc


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for stamping CycloneDX SBOM component metadata.

    Returns:
        Process exit code (0 on success, 1 on failure).
    """
    parser = argparse.ArgumentParser(
        description="Stamp CycloneDX SBOM metadata.component with package name, version, and PURL.",
    )
    parser.add_argument("--sbom", type=Path, required=True, help="Path to CycloneDX JSON SBOM.")
    parser.add_argument("--name", default=DEFAULT_PACKAGE_NAME, help="Package distribution name.")
    parser.add_argument("--version", required=True, help="Package version string.")
    parser.add_argument("--purl", default=None, help="Explicit Package URL (PURL).")
    args = parser.parse_args(argv)

    try:
        stamp_sbom(
            args.sbom,
            version=str(args.version),
            name=str(args.name),
            purl=str(args.purl) if args.purl is not None else None,
        )
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
        sys.stderr.write(f"ERROR: {exc}\n")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
