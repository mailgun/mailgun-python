"""Regression tests for CI security, ClusterFuzzLite pinning, stubs, and CodeQL AST hygiene."""

from __future__ import annotations

import ast
import re
import subprocess
import sys
import tomllib
from pathlib import Path
from types import SimpleNamespace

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

    def test_pyproject_pytest_testpaths_and_norecursedirs(self) -> None:
        pyproject_data = tomllib.loads(
            (ROOT_DIR / "pyproject.toml").read_text(encoding="utf-8"),
        )
        ini_opts = pyproject_data["tool"]["pytest"]["ini_options"]
        assert ini_opts["testpaths"] == ["tests"]
        assert "mutants" in ini_opts["norecursedirs"]
        assert "--dist=loadgroup" not in ini_opts.get("addopts", "")

    def test_conftest_pytest_configure_switches_dist_to_loadgroup(self) -> None:
        from tests import conftest

        recorded_markers: list[tuple[str, str]] = []
        fake_config = SimpleNamespace(
            option=SimpleNamespace(numprocesses=4, dist="load"),
            addinivalue_line=lambda name, line: recorded_markers.append((name, line)),
        )
        conftest.pytest_configure(fake_config)  # type: ignore[arg-type]
        assert fake_config.option.dist == "loadgroup"
        assert any("xdist_group:" in line for _, line in recorded_markers)

    def test_domain_credential_delete_order_and_xdist_group(self) -> None:
        targets = (
            (ROOT_DIR / "tests" / "integration" / "test_integration_sync.py", "DomainTests"),
            (ROOT_DIR / "tests" / "integration" / "test_integration_async.py", "AsyncDomainTests"),
        )
        for file_path, class_name in targets:
            tree = ast.parse(file_path.read_text(encoding="utf-8"), filename=str(file_path))
            cls_node = next(
                (
                    node
                    for node in tree.body
                    if isinstance(node, ast.ClassDef) and node.name == class_name
                ),
                None,
            )
            assert cls_node is not None, f"Missing {class_name} in {file_path.name}"

            has_live_domains_group = any(
                isinstance(dec, ast.Call)
                and isinstance(dec.func, ast.Attribute)
                and dec.func.attr == "xdist_group"
                and (
                    (
                        dec.args
                        and isinstance(dec.args[0], ast.Constant)
                        and dec.args[0].value == "live_domains"
                    )
                    or any(
                        kw.arg == "name"
                        and isinstance(kw.value, ast.Constant)
                        and kw.value.value == "live_domains"
                        for kw in dec.keywords
                    )
                )
                for dec in cls_node.decorator_list
            )
            assert has_live_domains_group, (
                f"{class_name} must carry @pytest.mark.xdist_group('live_domains')"
            )

            orders: dict[str, int] = {}
            for node in cls_node.body:
                if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                if node.name not in {
                    "test_delete_domain_creds",
                    "test_delete_all_domain_credentials",
                }:
                    continue
                for dec in node.decorator_list:
                    if not isinstance(dec, ast.Call) or not isinstance(dec.func, ast.Attribute):
                        continue
                    if dec.func.attr == "order" and dec.args:
                        arg0 = dec.args[0]
                        if isinstance(arg0, ast.Constant) and isinstance(arg0.value, int):
                            orders[node.name] = arg0.value

            assert "test_delete_domain_creds" in orders
            assert "test_delete_all_domain_credentials" in orders
            assert (
                orders["test_delete_domain_creds"] < orders["test_delete_all_domain_credentials"]
            ), (
                f"{class_name}: test_delete_domain_creds order ({orders['test_delete_domain_creds']}) "
                f"must be strictly lower than test_delete_all_domain_credentials "
                f"({orders['test_delete_all_domain_credentials']})"
            )
