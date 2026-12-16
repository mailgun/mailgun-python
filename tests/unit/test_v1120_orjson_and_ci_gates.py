"""Unit tests for v1.12.0 orjson quarantine, packaging cleanup, and CI/security gates."""

from __future__ import annotations

import importlib
import json
import subprocess
import sys
import tomllib
import types
from pathlib import Path
from typing import Any

import pytest

import mailgun._json as mg_json


ROOT_DIR = Path(__file__).resolve().parents[2]


class TestOrjsonQuarantine:
    """Tests for CERT VU#691395 / PYSEC-2026-4403..4406 orjson quarantine."""

    def test_min_safe_orjson_version_constant(self) -> None:
        assert mg_json.MIN_SAFE_ORJSON_VERSION == (3, 13, 1)

    @pytest.mark.parametrize(
        ("version_str", "expected"),
        [
            ("3.10.0", False),
            ("3.13.0", False),
            ("3.13.0rc1", False),
            ("3.13.1", True),
            ("3.13.1rc1", True),
            ("3.14.0", True),
            ("4.0.0", True),
            ("invalid", False),
        ],
    )
    def test_is_safe_orjson_version_matrix(self, version_str: str, expected: bool) -> None:
        mod = types.ModuleType("orjson")
        mod.__version__ = version_str  # type: ignore[attr-defined]
        assert mg_json._is_safe_orjson(mod) is expected

    def test_is_safe_orjson_rejects_none_and_non_string_version(self) -> None:
        assert mg_json._is_safe_orjson(None) is False
        mod = types.ModuleType("orjson")
        mod.__version__ = 31301  # type: ignore[attr-defined]
        assert mg_json._is_safe_orjson(mod) is False

    def test_quarantines_vulnerable_orjson_on_reload_and_falls_back(self) -> None:
        vuln_orjson = types.ModuleType("orjson")
        vuln_orjson.__version__ = "3.13.0"  # type: ignore[attr-defined]
        vuln_orjson.OPT_NON_STR_KEYS = 1  # type: ignore[attr-defined]
        vuln_orjson.OPT_SORT_KEYS = 2  # type: ignore[attr-defined]
        vuln_orjson.dumps = lambda *a, **kw: pytest.fail("quarantined orjson.dumps called")  # type: ignore[attr-defined]
        vuln_orjson.loads = lambda *a, **kw: pytest.fail("quarantined orjson.loads called")  # type: ignore[attr-defined]

        saved_orjson = sys.modules.get("orjson")
        sys.modules["orjson"] = vuln_orjson
        try:
            reloaded = importlib.reload(mg_json)
            assert reloaded.HAS_ORJSON is False
            assert reloaded._orjson is None
            assert reloaded.dumps({"b": 1, "a": 2}, sort_keys=True) == '{"a":2,"b":1}'
            assert reloaded.loads('{"ok":true}') == {"ok": True}
            with pytest.raises(ValueError):
                reloaded.dumps({"nan": float("nan")})
        finally:
            if saved_orjson is None:
                sys.modules.pop("orjson", None)
            else:
                sys.modules["orjson"] = saved_orjson
            importlib.reload(mg_json)

    def test_allows_safe_orjson_on_reload(self) -> None:
        safe_orjson = types.ModuleType("orjson")
        safe_orjson.__version__ = "3.13.1"  # type: ignore[attr-defined]
        safe_orjson.OPT_NON_STR_KEYS = 1  # type: ignore[attr-defined]
        safe_orjson.OPT_SORT_KEYS = 2  # type: ignore[attr-defined]
        safe_orjson.dumps = lambda obj, default=None, option=0: json.dumps(  # type: ignore[attr-defined]
            obj,
            sort_keys=bool(option & 2),
            separators=(",", ":"),
            default=default,
        ).encode("utf-8")
        safe_orjson.loads = json.loads  # type: ignore[attr-defined]

        saved_orjson = sys.modules.get("orjson")
        sys.modules["orjson"] = safe_orjson
        try:
            reloaded = importlib.reload(mg_json)
            assert reloaded.HAS_ORJSON is True
            assert reloaded.dumps({"b": 1, "a": 2}, sort_keys=True) == '{"a":2,"b":1}'
            assert reloaded.loads(b'{"ok":true}') == {"ok": True}
        finally:
            if saved_orjson is None:
                sys.modules.pop("orjson", None)
            else:
                sys.modules["orjson"] = saved_orjson
            importlib.reload(mg_json)


class TestPackagingAndWorkflows:
    """Tests for pyproject.toml, conda/env cleanup, and CI workflow hardening."""

    def test_pyproject_quarantines_orjson_and_updates_test_deps(self) -> None:
        data = tomllib.loads((ROOT_DIR / "pyproject.toml").read_text(encoding="utf-8"))
        opt = data["project"]["optional-dependencies"]
        assert opt["speedups"] == []
        assert all("orjson" not in dep for dep in opt["all"])
        assert all("codecov" not in dep for dep in opt["tests"])
        assert any(dep.startswith("coverage>=7.16.2") for dep in opt["tests"])
        for dead_extra in ("docs", "metrics", "other"):
            assert dead_extra not in opt

    def test_conda_and_env_files_cleaned(self) -> None:
        env_dev = (ROOT_DIR / "environment-dev.yaml").read_text(encoding="utf-8")
        env_fuzz = (ROOT_DIR / "environment-fuzz.yaml").read_text(encoding="utf-8")
        meta_yaml = (ROOT_DIR / "conda.recipe" / "meta.yaml").read_text(encoding="utf-8")
        pre_commit = (ROOT_DIR / ".pre-commit-config.yaml").read_text(encoding="utf-8")
        manifest = (ROOT_DIR / "MANIFEST.in").read_text(encoding="utf-8")

        assert "orjson" not in env_dev
        assert "orjson" not in env_fuzz
        assert "orjson >=3.13.1" in meta_yaml
        assert "httpx>=0.24" not in pre_commit
        assert "exclude environment-dev.yaml" in manifest
        assert "exclude environment-fuzz.yaml" in manifest

    def test_workflows_updated(self) -> None:
        wf_dir = ROOT_DIR / ".github" / "workflows"
        commit_checks = (wf_dir / "commit_checks.yaml").read_text(encoding="utf-8")
        security_yml = (wf_dir / "security.yml").read_text(encoding="utf-8")
        publish_yml = (wf_dir / "publish.yml").read_text(encoding="utf-8")
        cflite_pr = (wf_dir / "cflite_pr.yml").read_text(encoding="utf-8")
        cflite_batch = (wf_dir / "cflite_batch.yml").read_text(encoding="utf-8")

        assert "3.14t" in commit_checks
        assert "check_semver_surface.py" in commit_checks
        assert "check_openvex.py" in commit_checks
        assert "check_openvex.py" in security_yml
        assert "gh api --paginate" in publish_yml
        assert "scripts/stamp_sbom.py" in publish_yml
        assert "scripts/check_openvex.py" in publish_yml
        assert 'category: "cflite-${{ matrix.sanitizer }}"' in cflite_pr
        assert 'category: "cflite-${{ matrix.sanitizer }}"' in cflite_batch


class TestGateScripts:
    """Tests for check_semver_surface, check_openvex, check_pr_size, and stamp_sbom."""

    def test_check_semver_surface_passes(self) -> None:
        res = subprocess.run(
            [
                sys.executable,
                str(ROOT_DIR / "scripts" / "check_semver_surface.py"),
                "--check",
                "--json",
            ],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        assert res.returncode == 0, f"{res.stdout}\n{res.stderr}"
        payload: dict[str, Any] = json.loads(res.stdout)
        assert payload["ok"] is True

    def test_check_openvex_passes_with_synthetic_sbom(self, tmp_path: Path) -> None:
        from scripts.stamp_sbom import stamp_sbom

        sbom_path = tmp_path / "mailgun-1.12.0.cdx.json"
        sbom_path.write_text(
            json.dumps(
                {"bomFormat": "CycloneDX", "specVersion": "1.5", "metadata": {"component": {}}}
            ),
            encoding="utf-8",
        )
        stamped = stamp_sbom(sbom_path, version="1.12.0", name="mailgun")
        assert stamped["metadata"]["component"]["purl"] == "pkg:pypi/mailgun@1.12.0"

        res = subprocess.run(
            [
                sys.executable,
                str(ROOT_DIR / "scripts" / "check_openvex.py"),
                "--vex",
                str(ROOT_DIR / "security" / "mailgun.openvex.json"),
                "--sbom",
                str(sbom_path),
                "--json",
            ],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        assert res.returncode == 0, f"{res.stdout}\n{res.stderr}"
        payload: dict[str, Any] = json.loads(res.stdout)
        assert payload["ok"] is True

    def test_check_pr_size_helper(self) -> None:
        from scripts.check_pr_size import count_non_test_non_md_lines

        numstat = (
            "10\t2\tmailgun/_json.py\n"
            "250\t0\ttests/unit/test_v1120_orjson_and_ci_gates.py\n"
            "100\t5\tREADME.md\n"
            "-\t-\tassets/logo.png\n"
        )
        stats = count_non_test_non_md_lines(numstat)
        assert stats["total_changed"] == 12
        assert stats["added"] == 10
        assert stats["deleted"] == 2
