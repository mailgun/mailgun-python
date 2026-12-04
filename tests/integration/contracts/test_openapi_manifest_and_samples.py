"""OpenAPI manifest coverage and credential-free example sanity tests."""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path
from typing import Any

from mailgun import routes
from mailgun.config import Config


_REPO_ROOT = Path(__file__).resolve().parents[3]
_MANIFEST_PATH = (
    _REPO_ROOT / "tests" / "integration" / "fixtures" / "openapi_operations_manifest.json"
)
_EXAMPLES_DIR = _REPO_ROOT / "mailgun" / "examples"

_SECRET_PATTERN = re.compile(r"(?:key|pubkey)-[0-9a-fA-F]{24,}")


def _load_manifest() -> dict[str, Any]:
    return json.loads(_MANIFEST_PATH.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def test_openapi_manifest_meets_265_paths_and_411_operations() -> None:
    """Manifest must cover at least 265 unique OpenAPI paths and 411 operations."""
    manifest = _load_manifest()
    operations: list[dict[str, Any]] = manifest["operations"]
    unique_paths = {op["path_template"] for op in operations}

    assert manifest["unique_paths"] >= 265
    assert manifest["unique_operations"] >= 411
    assert len(unique_paths) >= 265
    assert len(operations) >= 411


def test_all_routes_and_manifest_keys_resolve_in_config() -> None:
    """Every EXACT_ROUTES, PREFIX_ROUTES, DOMAIN_ENDPOINTS, and manifest route_key resolves."""
    cfg = Config(api_url="https://127.0.0.1:8443")

    for route_key in routes.EXACT_ROUTES:
        route_spec, _headers = cfg[route_key]
        assert isinstance(route_spec, dict)
        assert route_spec

    for prefix_key in routes.PREFIX_ROUTES:
        route_spec, _headers = cfg[prefix_key]
        assert isinstance(route_spec, dict)
        assert route_spec

    for endpoints in routes.DOMAIN_ENDPOINTS.values():
        for endpoint in endpoints:
            attr = f"domains_{endpoint}"
            route_spec, _headers = cfg[attr]
            assert isinstance(route_spec, dict)
            assert route_spec

    manifest = _load_manifest()
    for op in manifest["operations"]:
        route_spec, _headers = cfg[op["route_key"]]
        assert isinstance(route_spec, dict)
        assert route_spec


def test_examples_ast_and_credential_free_sanity() -> None:
    """All mailgun/examples/*.py files must parse cleanly and contain no real credentials."""
    example_files = sorted(_EXAMPLES_DIR.glob("*.py"))
    assert len(example_files) >= 10

    for py_file in example_files:
        source = py_file.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(py_file))
        assert isinstance(tree, ast.Module)
        assert not _SECRET_PATTERN.search(source), f"Potential secret found in {py_file.name}"
