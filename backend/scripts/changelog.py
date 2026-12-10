"""Read CHANGELOG.md for the release workflow (Day 22, Decision 4A): the version to tag and its notes.

    python -m scripts.changelog version  ../CHANGELOG.md   # 0.4.1
    python -m scripts.changelog previous ../CHANGELOG.md   # 0.4.0  (generated notes start there)
    python -m scripts.changelog notes    ../CHANGELOG.md   # the 0.4.1 section, for the GitHub Release

The release version is the first released heading, `## [X.Y.Z] - YYYY-MM-DD`; `## [Unreleased]` is
skipped. A heading that looks like a release but isn't well-formed is an error, not skipped: a typo must
never make the workflow tag an older version. Stdlib only; never imports the app.
"""
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

RELEASE_HEADING = re.compile(r"^## \[(\d+\.\d+\.\d+)\] - (\d{4}-\d{2}-\d{2})\s*$")
UNRELEASED_HEADING = re.compile(r"^## \[Unreleased\]\s*$", re.IGNORECASE)
ANY_SECTION = re.compile(r"^## ")


class ChangelogError(ValueError):
    pass


@dataclass(frozen=True)
class Release:
    version: str
    date: str
    notes: str


def parse(text: str) -> List[Release]:
    """Every released section, newest first (file order)."""
    releases: List[Release] = []
    current: Optional[tuple[str, str]] = None
    body: List[str] = []

    def close() -> None:
        if current is not None:
            releases.append(Release(current[0], current[1], "\n".join(body).strip()))

    for number, line in enumerate(text.splitlines(), 1):
        if not ANY_SECTION.match(line):
            if current is not None:
                body.append(line)
            continue
        close()
        body = []
        if UNRELEASED_HEADING.match(line):
            current = None
            continue
        found = RELEASE_HEADING.match(line)
        if found is None:
            raise ChangelogError(
                f"line {number}: {line.strip()!r} is not '## [Unreleased]' or '## [X.Y.Z] - YYYY-MM-DD'"
            )
        current = (found.group(1), found.group(2))
    close()

    versions = [release.version for release in releases]
    duplicates = sorted({v for v in versions if versions.count(v) > 1})
    if duplicates:
        raise ChangelogError(f"version listed twice: {', '.join(duplicates)}")
    if not releases:
        raise ChangelogError("no released version (## [X.Y.Z] - YYYY-MM-DD) found")
    if not releases[0].notes:
        raise ChangelogError(f"the {releases[0].version} section is empty")
    return releases


def main(argv: Optional[List[str]] = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 2 or args[0] not in ("version", "previous", "notes"):
        sys.stderr.write("usage: python -m scripts.changelog {version|previous|notes} <CHANGELOG.md>\n")
        return 2
    command, path = args
    try:
        releases = parse(Path(path).read_text(encoding="utf-8"))
    except (OSError, ChangelogError) as error:
        sys.stderr.write(f"CHANGELOG.md: {error}\n")
        return 1
    if command == "version":
        sys.stdout.write(releases[0].version + "\n")
    elif command == "previous":
        sys.stdout.write((releases[1].version if len(releases) > 1 else "") + "\n")
    else:
        sys.stdout.write(releases[0].notes + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
