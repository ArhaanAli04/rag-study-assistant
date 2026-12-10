"""backend/scripts/changelog.py (Day 22): what release.yml tags is read from CHANGELOG.md, strictly."""
from pathlib import Path

import pytest

from scripts.changelog import ChangelogError, main, parse

REPO_CHANGELOG = Path(__file__).resolve().parents[2] / "CHANGELOG.md"

GOOD = """# Changelog

Intro text.

## [Unreleased]
- something not released yet

## [0.4.1] - 2026-12-10
### Added
- Post-deploy checks.

## [0.4.0] - 2026-12-05
- Projects.
"""


def test_the_newest_released_section_is_the_version_to_tag() -> None:
    releases = parse(GOOD)

    assert [r.version for r in releases] == ["0.4.1", "0.4.0"]
    assert releases[0].date == "2026-12-10"
    assert releases[0].notes == "### Added\n- Post-deploy checks."


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("## [0.4.1] 2026-12-10\n- x\n", "is not"),  # missing " - ": must not fall back to an older version
        ("## [v0.4.1] - 2026-12-10\n- x\n", "is not"),
        ("## [0.4.1] - 10-12-2026\n- x\n", "is not"),
        ("## [0.4.1] - 2026-12-10\n- x\n## [0.4.1] - 2026-12-09\n- y\n", "listed twice"),
        ("## [Unreleased]\n- x\n", "no released version"),
        ("## [0.4.1] - 2026-12-10\n\n## [0.4.0] - 2026-12-05\n- y\n", "is empty"),
    ],
)
def test_a_malformed_changelog_is_refused(text: str, message: str) -> None:
    with pytest.raises(ChangelogError, match=message):
        parse(text)


def test_main_prints_version_previous_and_notes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "CHANGELOG.md"
    path.write_text(GOOD, encoding="utf-8")

    assert main(["version", str(path)]) == 0
    assert main(["previous", str(path)]) == 0
    assert main(["notes", str(path)]) == 0
    assert capsys.readouterr().out == "0.4.1\n0.4.0\n### Added\n- Post-deploy checks.\n"


def test_main_fails_on_a_bad_file_and_on_bad_arguments(tmp_path: Path) -> None:
    path = tmp_path / "CHANGELOG.md"
    path.write_text("## [0.4.1]\n", encoding="utf-8")

    assert main(["version", str(path)]) == 1
    assert main(["version", str(tmp_path / "missing.md")]) == 1
    assert main(["tag", str(path)]) == 2


def test_the_repos_own_changelog_parses() -> None:
    releases = parse(REPO_CHANGELOG.read_text(encoding="utf-8"))

    assert releases[-1].version == "0.1.0"
    assert all(r.notes for r in releases)
