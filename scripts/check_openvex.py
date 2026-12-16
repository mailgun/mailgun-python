"""Verify OpenVEX v0.2.0 attestation, orjson quarantine, and CycloneDX SBOM compliance."""

from __future__ import annotations

import argparse
import importlib
import json
import sys
import tomllib
from pathlib import Path
from typing import Any, Final


ROOT_DIR: Final[Path] = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

EXPECTED_CONTEXT: Final[str] = "https://openvex.dev/ns/v0.2.0"
REQUIRED_ALIASES: Final[frozenset[str]] = frozenset(
    {"PYSEC-2026-4403", "PYSEC-2026-4404", "PYSEC-2026-4405", "PYSEC-2026-4406"},
)


def _check_vex(vex_path: Path) -> list[str]:
    errors: list[str] = []
    if not vex_path.is_file():
        return [f"Missing OpenVEX file: {vex_path}"]
    doc: Any = json.loads(vex_path.read_text(encoding="utf-8"))
    if not isinstance(doc, dict) or doc.get("@context") != EXPECTED_CONTEXT:
        errors.append(f"OpenVEX @context must equal {EXPECTED_CONTEXT!r}")
        return errors

    statements = doc.get("statements")
    if not isinstance(statements, list) or not statements:
        errors.append("OpenVEX statements must be a non-empty list")
        return errors

    matched = None
    for stmt in statements:
        if (
            isinstance(stmt, dict)
            and isinstance(stmt.get("vulnerability"), dict)
            and stmt["vulnerability"].get("name") == "CERT-VU-691395"
        ):
            matched = stmt
            break
    if matched is None:
        errors.append("Missing CERT-VU-691395 statement in OpenVEX")
        return errors

    aliases = set(matched["vulnerability"].get("aliases", []))
    missing_aliases = sorted(REQUIRED_ALIASES - aliases)
    if missing_aliases:
        errors.append(f"OpenVEX CERT-VU-691395 missing aliases: {missing_aliases}")
    if matched.get("status") != "not_affected":
        errors.append("OpenVEX status must be 'not_affected'")
    if matched.get("justification") != "inline_mitigations_already_exist":
        errors.append("OpenVEX justification must be 'inline_mitigations_already_exist'")

    products = matched.get("products", [])
    has_mailgun = any(
        isinstance(p, dict)
        and p.get("@id") == "pkg:pypi/mailgun"
        and any(
            isinstance(sc, dict) and sc.get("@id") == "pkg:pypi/orjson"
            for sc in p.get("subcomponents", [])
        )
        for p in products
    )
    if not has_mailgun:
        errors.append("OpenVEX products must link pkg:pypi/mailgun -> pkg:pypi/orjson")
    return errors


def _check_runtime_and_packaging() -> list[str]:
    mg_json = importlib.import_module("mailgun._json")

    errors: list[str] = []
    if getattr(mg_json, "MIN_SAFE_ORJSON_VERSION", (0, 0, 0)) < (3, 13, 1):
        errors.append("mailgun._json.MIN_SAFE_ORJSON_VERSION must be >= (3, 13, 1)")

    pyproject = tomllib.loads((ROOT_DIR / "pyproject.toml").read_text(encoding="utf-8"))
    opt = pyproject.get("project", {}).get("optional-dependencies", {})
    if opt.get("speedups") != []:
        errors.append("pyproject.toml optional-dependencies.speedups must be empty []")
    if any("orjson" in dep for dep in opt.get("all", [])):
        errors.append("pyproject.toml optional-dependencies.all must not include orjson")
    return errors


def _check_sbom(sbom_path: Path) -> list[str]:
    errors: list[str] = []
    if not sbom_path.is_file():
        return [f"Missing SBOM file: {sbom_path}"]
    sbom: Any = json.loads(sbom_path.read_text(encoding="utf-8"))
    if not isinstance(sbom, dict) or sbom.get("bomFormat") != "CycloneDX":
        return ["SBOM bomFormat must be 'CycloneDX'"]
    comp = sbom.get("metadata", {}).get("component", {})
    if comp.get("name") != "mailgun":
        errors.append("SBOM metadata.component.name must be 'mailgun'")
    version = str(comp.get("version", "")).strip()
    if not version:
        errors.append("SBOM metadata.component.version must be non-empty")
    purl = str(comp.get("purl", ""))
    if not purl.startswith("pkg:pypi/mailgun@"):
        errors.append("SBOM metadata.component.purl must start with 'pkg:pypi/mailgun@'")
    return errors


def main(argv: list[str] | None = None) -> int:
    """Validate OpenVEX attestation, runtime quarantine, and optional CycloneDX SBOM.

    Returns:
        0 if all checks pass, 1 otherwise.
    """
    parser = argparse.ArgumentParser(description="Validate OpenVEX and orjson quarantine.")
    parser.add_argument(
        "--vex",
        type=Path,
        default=ROOT_DIR / "security" / "mailgun.openvex.json",
        help="Path to OpenVEX JSON document.",
    )
    parser.add_argument("--sbom", type=Path, default=None, help="Optional CycloneDX SBOM JSON.")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output.")
    args = parser.parse_args(argv)

    errors = _check_vex(args.vex) + _check_runtime_and_packaging()
    if args.sbom is not None:
        errors.extend(_check_sbom(args.sbom))

    ok = not errors
    if args.as_json:
        sys.stdout.write(json.dumps({"ok": ok, "errors": errors}, indent=2) + "\n")
    elif ok:
        sys.stdout.write("OpenVEX and orjson quarantine checks passed.\n")
    else:
        for err in errors:
            sys.stderr.write(f"ERROR: {err}\n")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
