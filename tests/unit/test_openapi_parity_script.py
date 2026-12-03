"""Unit tests for scripts/verify_openapi_parity.py."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from scripts import verify_openapi_parity as parity


REAL_SPECS_DIR = Path(__file__).resolve().parents[3] / "release-docs-mailgun-python"


def _write_minimal_spec(path: Path, paths_obj: dict[str, dict[str, Any]]) -> None:
    payload = {
        "openapi": "3.0.3",
        "info": {"title": "Test Mailgun Spec", "version": "1.0.0"},
        "paths": paths_obj,
    }
    path.write_text(json.dumps(payload), encoding="utf-8")


def _build_synthetic_265_specs(specs_dir: Path) -> None:
    """Populate specs_dir with 4 OpenAPI files totaling 265 unique paths and 411 ops."""
    paths_a: dict[str, dict[str, Any]] = {}
    # 146 paths with 2 methods = 292 ops
    for idx in range(73):
        paths_a[f"/v1/alerts/syn_{idx}"] = {"get": {}, "post": {}}
    for idx in range(73):
        paths_a[f"/v5/accounts/syn_{idx}"] = {"get": {}, "put": {}}

    # 119 paths with 1 method = 119 ops -> 146 + 119 = 265 paths, 292 + 119 = 411 ops
    paths_b: dict[str, dict[str, Any]] = {}
    for idx in range(60):
        paths_b[f"/v1/inspect/syn_{idx}"] = {"get": {}}

    paths_c: dict[str, dict[str, Any]] = {}
    for idx in range(40):
        paths_c[f"/v2/preview/syn_{idx}"] = {"get": {}}

    paths_d: dict[str, dict[str, Any]] = {
        "/v1/spamtraps": {"get": {}},  # Explicitly covered by deprecated regex
    }
    for idx in range(18):
        paths_d[f"/v4/address/syn_{idx}"] = {"get": {}}

    _write_minimal_spec(specs_dir / "mailgun.json", paths_a)
    _write_minimal_spec(specs_dir / "inboxready.json", paths_b)
    _write_minimal_spec(specs_dir / "openapi-final (2).json", paths_c)
    _write_minimal_spec(specs_dir / "openapi-validate-final (1).json", paths_d)


def test_allow_missing_specs_runs_builtin_manifest_and_semver(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    missing_dir = tmp_path / "missing-specs"
    exit_code = parity.main(
        ["--specs-dir", str(missing_dir), "--allow-missing-specs", "--json"],
    )
    assert exit_code == 0

    report = json.loads(capsys.readouterr().out)
    assert report["ok"] is True
    assert report["allow_missing_specs"] is True
    assert report["builtin_manifest"]["versions_covered"] == ["v1", "v2", "v3", "v4", "v5"]
    assert report["builtin_manifest"]["passed"] == report["builtin_manifest"]["total_probes"]
    assert report["semver_invariants"]["passed"] is True
    assert report["openapi_specs"]["status"] == "skipped_missing"


def test_missing_specs_without_allow_flag_fails(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    missing_dir = tmp_path / "missing-specs"
    exit_code = parity.main(["--specs-dir", str(missing_dir), "--json"])
    assert exit_code == 1

    report = json.loads(capsys.readouterr().out)
    assert report["ok"] is False
    assert report["openapi_specs"]["status"] == "missing_error"
    assert len(report["openapi_specs"]["missing_files"]) == 4


def test_specs_dir_mode_synthetic_265_paths_411_ops_passes(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _build_synthetic_265_specs(tmp_path)
    exit_code = parity.main(["--specs-dir", str(tmp_path), "--json"])
    assert exit_code == 0

    report = json.loads(capsys.readouterr().out)
    specs = report["openapi_specs"]
    assert specs["status"] == "verified"
    assert specs["unique_paths"] == 265
    assert specs["unique_operations"] == 411
    assert specs["active_covered_paths"] == 264
    assert specs["deprecated_covered_paths"] == 1
    assert specs["uncovered_paths"] == []


def test_specs_dir_mode_detects_uncovered_path(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _build_synthetic_265_specs(tmp_path)
    # Replace one file to include an uncovered v9 endpoint
    _write_minimal_spec(
        tmp_path / "openapi-validate-final (1).json",
        {"/v9/nonexistent/resource": {"get": {}}},
    )
    exit_code = parity.main(["--specs-dir", str(tmp_path), "--json"])
    assert exit_code == 1

    report = json.loads(capsys.readouterr().out)
    assert report["ok"] is False
    assert "/v9/nonexistent/resource" in report["openapi_specs"]["uncovered_paths"]


@pytest.mark.skipif(
    not all((REAL_SPECS_DIR / name).is_file() for name in parity.SPEC_FILENAMES),
    reason="Complete local OpenAPI spec corpus not present",
)
def test_real_specs_dir_265_paths_411_ops(capsys: pytest.CaptureFixture[str]) -> None:
    exit_code = parity.main(["--specs-dir", str(REAL_SPECS_DIR), "--json"])
    assert exit_code == 0

    report = json.loads(capsys.readouterr().out)
    specs = report["openapi_specs"]
    assert specs["status"] == "verified"
    assert specs["unique_paths"] == 265
    assert specs["unique_operations"] == 411
    assert specs["uncovered_paths"] == []
