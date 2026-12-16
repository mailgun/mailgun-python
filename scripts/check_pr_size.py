"""Enforce maximum non-test, non-markdown changed LOC per PR or commit."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess  # ruff: ignore[suspicious-subprocess-import]
import sys
from pathlib import Path
from typing import Final


DEFAULT_MAX_LINES: Final[int] = 700
EXPECTED_NUMSTAT_PARTS: Final[int] = 3
MD_SUFFIXES: Final[tuple[str, ...]] = (".md", ".mdx", ".markdown")


def _is_excluded(rel_path: str) -> bool:
    norm = rel_path.replace("\\", "/")
    name = Path(norm).name
    if norm.startswith("tests/") or "/tests/" in norm:
        return True
    if name.startswith("test_") or name.endswith("_test.py"):
        return True
    return norm.lower().endswith(MD_SUFFIXES)


def count_non_test_non_md_lines(numstat_output: str) -> dict[str, int]:
    """Count added, deleted, and total changed lines excluding tests and markdown.

    Returns:
        Dictionary with ``added``, ``deleted``, ``total_changed``, and ``files_counted``.
    """
    added = 0
    deleted = 0
    files_counted = 0
    for raw_line in numstat_output.splitlines():
        parts = raw_line.split("\t", 2)
        if len(parts) != EXPECTED_NUMSTAT_PARTS:
            continue
        add_s, del_s, path = parts
        if add_s == "-" or del_s == "-" or _is_excluded(path):
            continue
        added += int(add_s)
        deleted += int(del_s)
        files_counted += 1
    return {
        "added": added,
        "deleted": deleted,
        "total_changed": added + deleted,
        "files_counted": files_counted,
    }


def main(argv: list[str] | None = None) -> int:
    """Run PR/commit size gate against git diff --numstat.

    Returns:
        0 if within budget, 1 if exceeded or git diff fails.
    """
    parser = argparse.ArgumentParser(description="Check non-test, non-markdown changed LOC budget.")
    parser.add_argument("--base", default="HEAD~1", help="Base git ref (default: HEAD~1).")
    parser.add_argument("--staged", action="store_true", help="Inspect staged index changes.")
    parser.add_argument(
        "--max-non-test-lines",
        type=int,
        default=DEFAULT_MAX_LINES,
        help="Maximum allowed non-test, non-markdown changed LOC.",
    )
    parser.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output.")
    args = parser.parse_args(argv)

    git_bin = shutil.which("git") or "git"
    cmd = [git_bin, "diff", "--numstat"]
    if args.staged:
        cmd.append("--cached")
    else:
        cmd.append(f"{args.base}...HEAD")

    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)  # ruff: ignore[subprocess-without-shell-equals-true]
    if proc.returncode != 0 and not args.staged:
        proc = subprocess.run(  # ruff: ignore[subprocess-without-shell-equals-true]
            [git_bin, "diff", "--numstat", str(args.base)],
            capture_output=True,
            text=True,
            check=False,
        )
    if proc.returncode != 0:
        sys.stderr.write(proc.stderr or "git diff failed\n")
        return 1

    stats = count_non_test_non_md_lines(proc.stdout)
    ok = stats["total_changed"] <= args.max_non_test_lines
    payload = {**stats, "max_non_test_lines": args.max_non_test_lines, "ok": ok}
    if args.as_json:
        sys.stdout.write(json.dumps(payload, indent=2) + "\n")
    else:
        status = "PASS" if ok else "FAIL"
        sys.stdout.write(
            f"[{status}] non-test/non-md changed LOC: {stats['total_changed']} "
            f"(+{stats['added']}/-{stats['deleted']}, limit={args.max_non_test_lines})\n",
        )
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
