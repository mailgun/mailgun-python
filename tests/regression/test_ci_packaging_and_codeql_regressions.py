"""Regression tests for CI security, ClusterFuzzLite pinning, stubs, and CodeQL AST hygiene."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

from scripts.check_codeql_hygiene import scan_repository


ROOT_DIR = Path(__file__).resolve().parents[2]


class TestCIPackagingAndCodeQLRegressions:
    """Enforces CI, packaging, ClusterFuzzLite, and CodeQL hygiene invariants."""

    def test_codeql_hygiene_script_passes_on_package_and_tests(self) -> None:
        res = subprocess.run(
            [
                sys.executable,
                str(ROOT_DIR / "scripts" / "check_codeql_hygiene.py"),
                "--dirs",
                "mailgun",
                "tests/unit",
                "tests/property",
                "tests/regression",
                "tests/test_boot.py",
                "tests/test_perf.py",
                "--json",
            ],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        assert res.returncode == 0, f"CodeQL hygiene failed:\n{res.stdout}\n{res.stderr}"

    def test_codeql_hygiene_catches_special_method_raises_and_file_args(
        self,
        tmp_path: Path,
    ) -> None:
        bad_file = tmp_path / "bad_dunder.py"
        bad_file.write_text(
            "import builtins\n"
            "class Bad:\n"
            "    def __getattribute__(self, name: str) -> object:\n"
            "        raise RuntimeError('boom')\n"
            "    def __getattr__(self, name: str) -> object:\n"
            "        raise builtins.RuntimeError('attr boom')\n"
            "    def __iter__(self) -> object:\n"
            "        raise RuntimeError('iter boom')\n",
            encoding="utf-8",
        )
        findings = scan_repository(root=tmp_path, dirs=(bad_file.name,))
        messages = [f.message for f in findings]
        assert any(f.rule == "py/unexpected-raise-in-special-method" for f in findings)
        assert any("__getattribute__ raises RuntimeError" in msg for msg in messages)
        assert any("__getattr__ raises RuntimeError" in msg for msg in messages)
        assert any("__iter__ raises RuntimeError" in msg for msg in messages)

    def test_stub_completeness_check_passes(self) -> None:
        res = subprocess.run(
            [sys.executable, str(ROOT_DIR / "scripts" / "check_stubs.py"), "--check"],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        assert res.returncode == 0, f"Stub check failed:\n{res.stdout}\n{res.stderr}"

    def test_clusterfuzzlite_docker_and_requirements_pinning(self) -> None:
        cfl_dir = ROOT_DIR / ".clusterfuzzlite"
        dockerfile = (cfl_dir / "Dockerfile").read_text(encoding="utf-8")
        build_sh = (cfl_dir / "build.sh").read_text(encoding="utf-8")
        reqs = (cfl_dir / "requirements.txt").read_text(encoding="utf-8")

        # Base image must be digest-pinned (@sha256:...)
        assert "@sha256:" in dockerfile
        # pip install in Dockerfile/build.sh must enforce --require-hashes
        assert "--require-hashes" in dockerfile or "--require-hashes" in build_sh
        # Non-empty requirement lines must carry --hash=sha256:
        req_lines = [
            line.strip()
            for line in reqs.splitlines()
            if line.strip() and not line.strip().startswith("#")
        ]
        assert len(req_lines) > 0
        assert any("--hash=sha256:" in line for line in req_lines)

    def test_github_workflows_disable_persist_credentials(self) -> None:
        wf_dir = ROOT_DIR / ".github" / "workflows"
        hardened_workflows = (
            "cflite_batch.yml",
            "cflite_pr.yml",
            "codeql.yml",
            "commit_checks.yaml",
            "publish.yml",
            "scorecard.yml",
            "security.yml",
        )
        checkout_re = re.compile(r"uses:\s*actions/checkout@")
        for wf_name in hardened_workflows:
            wf = wf_dir / wf_name
            assert wf.exists(), f"Missing expected workflow {wf_name}"
            content = wf.read_text(encoding="utf-8")
            if checkout_re.search(content):
                assert "persist-credentials: false" in content, (
                    f"{wf.name} uses actions/checkout without persist-credentials: false"
                )
