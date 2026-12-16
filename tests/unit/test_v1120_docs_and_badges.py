"""Unit tests for v1.12.0 documentation, README badge header, and Makefile cleanup."""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import urlparse


REPO_ROOT = Path(__file__).resolve().parents[2]
README_PATH = REPO_ROOT / "README.md"
MAKEFILE_PATH = REPO_ROOT / "Makefile"
SECURITY_PATH = REPO_ROOT / "SECURITY.md"
MIGRATION_PATH = REPO_ROOT / "MIGRATION.md"
CHANGELOG_PATH = REPO_ROOT / "CHANGELOG.md"

_HEADING_RE = re.compile(r"^(#{1,6})\s+(?P<title>.+?)\s*$")


def _parse_badge_line(line: str) -> tuple[str, str, str] | None:
    """Parse a Markdown badge line `[![alt](https://...)](target)` without regex."""
    if not line.startswith("[!["):
        return None
    alt_end = line.find("](https://", 3)
    if alt_end == -1:
        return None
    alt = line[3:alt_end]
    img_start = alt_end + 2
    img_end = line.find(")](", img_start)
    if img_end == -1 or not line.endswith(")"):
        return None
    img_url = line[img_start:img_end]
    target_url = line[img_end + 3 : -1]
    if not alt or not img_url or not target_url:
        return None
    return alt, img_url, target_url


def _github_slug(title: str) -> str:
    """Convert a Markdown heading title into a GitHub-compatible anchor slug."""
    slug = title.strip().lower()
    slug = re.sub(r"[^\w\s-]", "", slug)
    return slug.replace(" ", "-")


def _extract_readme_anchors(text: str) -> set[str]:
    """Return all GitHub-style heading anchors in README.md outside fenced code blocks."""
    anchors: set[str] = set()
    counts: dict[str, int] = {}
    in_fence = False

    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        match = _HEADING_RE.match(line)
        if not match:
            continue
        base = _github_slug(match.group("title"))
        idx = counts.get(base, 0)
        counts[base] = idx + 1
        anchors.add(base if idx == 0 else f"{base}-{idx}")

    return anchors


def _extract_header_badges(text: str) -> list[tuple[str, str, str]]:
    """Extract (alt, img_url, target_url) tuples from the top badge header."""
    badges: list[tuple[str, str, str]] = []
    for line in text.splitlines()[:40]:
        parsed = _parse_badge_line(line.strip())
        if parsed is not None:
            badges.append(parsed)
    return badges


def test_readme_two_row_badges_and_anchors() -> None:
    """Verify every README badge URL and #anchor resolves to an actual README heading."""
    readme = README_PATH.read_text(encoding="utf-8")
    anchors = _extract_readme_anchors(readme)
    badges = _extract_header_badges(readme)

    assert len(badges) == 17, f"Expected 17 header badges (9 + 8), got {len(badges)}"

    expected_anchors = {
        "#compatibility",
        "#license",
        "#quick-start",
        "#asyncclient",
        "#security",
        "#type-hinting",
        "#runtime-dependencies",
        "#pip-install",
        "#client-configuration--transport-hardening",
        "#usage",
    }
    found_anchors: set[str] = set()

    for alt, img_url, target_url in badges:
        parsed_img = urlparse(img_url)
        assert parsed_img.scheme == "https", f"Badge {alt!r} image must be HTTPS: {img_url}"
        assert parsed_img.netloc == "img.shields.io", (
            f"Badge {alt!r} must use img.shields.io: {img_url}"
        )

        if target_url.startswith("#"):
            found_anchors.add(target_url)
            assert target_url[1:] in anchors, (
                f"Badge {alt!r} anchor {target_url!r} does not resolve to any README heading"
            )
        else:
            parsed_target = urlparse(target_url)
            assert parsed_target.scheme == "https", (
                f"Badge {alt!r} target must be HTTPS: {target_url}"
            )
            assert parsed_target.netloc, f"Badge {alt!r} target missing host: {target_url}"

    assert expected_anchors.issubset(found_anchors), (
        f"Missing expected badge anchors: {sorted(expected_anchors - found_anchors)}"
    )


def test_readme_speedups_and_v1120_helpers_documented() -> None:
    """Verify README documents CERT VU#691395 orjson quarantine, 3.14t, and new helpers."""
    readme = README_PATH.read_text(encoding="utf-8")
    for token in (
        "CERT VU#691395",
        "MIN_SAFE_ORJSON_VERSION = (3, 13, 1)",
        "3.14t",
        "WebhookEvent",
        "parse_webhook_batch",
        "MockMailgunClient",
    ):
        assert token in readme, f"README.md missing {token!r}"


def test_makefile_cleaned_and_modern_targets_wired() -> None:
    """Verify obsolete Makefile targets are removed and modern CI gates are wired."""
    makefile = MAKEFILE_PATH.read_text(encoding="utf-8")

    obsolete_tokens = (
        "lint-black",
        "lint-isort",
        "lint-flake8",
        "lint-pylint",
        "lint-refurb",
        "format-black",
        "format-isort",
        "format-docs",
        "twine upload",
        "$(CONDA_ENV_NAME)-dev",
        "ENV_VAR",
    )
    for token in obsolete_tokens:
        assert token not in makefile, f"Obsolete token {token!r} still present in Makefile"

    for target in (
        "lint:",
        "typecheck:",
        "test:",
        "check-stubs:",
        "check-semver:",
        "check-openvex:",
        "check-pr-size:",
    ):
        assert target in makefile, f"Modern target {target!r} missing from Makefile"


def test_release_docs_cover_v1120_controls() -> None:
    """Verify SECURITY.md, MIGRATION.md, and CHANGELOG.md document v1.12.0 changes."""
    security = SECURITY_PATH.read_text(encoding="utf-8")
    migration = MIGRATION_PATH.read_text(encoding="utf-8")
    changelog = CHANGELOG_PATH.read_text(encoding="utf-8")

    for doc_name, content in (
        ("SECURITY.md", security),
        ("MIGRATION.md", migration),
        ("CHANGELOG.md", changelog),
    ):
        for token in ("1.12", "CERT VU#691395", "security/mailgun.openvex.json", "3.14t"):
            assert token in content, f"{doc_name} missing {token!r}"
