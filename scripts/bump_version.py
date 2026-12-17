"""Sets Calculatro's version everywhere it's written, then relocks.

The version is in four files, because four programs each read their own: pyproject.toml (packaging),
calculatro/__init__.py (the app, at runtime: a release has no package metadata), and the mod's
lovely.toml (Lovely) and Calculatro.json (Steamodded's mod list). build_release.ps1 refuses to build
if they differ; this keeps them the same.

    uv run python scripts/bump_version.py 1.0.1

Each file must hold the same version beforehand, and the new one must be a newer MAJOR.MINOR.PATCH.
Only the version's line changes in each file. Then `uv lock` updates uv.lock's copy (`--no-lock` skips it).
Commit, and tag the commit `v<version>` to release (docs/architecture.md, Releases).

Standard library only.
"""

import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VERSION = re.compile(r"(\d+)\.(\d+)\.(\d+)")
# Each file's version line: the version is the pattern's one group. A line may end in \r\n.
FILES = {
    "pyproject.toml": re.compile(r'^version = "([^"]+)"\r?$', re.MULTILINE),
    "calculatro/__init__.py": re.compile(r'^__version__ = "([^"]+)"\r?$', re.MULTILINE),
    "mod/Calculatro/lovely.toml": re.compile(r'^version = "([^"]+)"\r?$', re.MULTILINE),
    "mod/Calculatro/Calculatro.json": re.compile(r'^\s*"version": "([^"]+)",?\r?$', re.MULTILINE),
}


def parsed(version: str) -> tuple[int, int, int]:
    match = VERSION.fullmatch(version)
    if not match:
        sys.exit(f"{version!r} isn't a version like 1.2.3")
    major, minor, patch = (int(part) for part in match.groups())
    return major, minor, patch


def current(root: Path) -> dict[str, tuple[str, re.Match[str]]]:
    """Each file's text and its version line's match; exits if one has none, or not exactly one."""
    found = {}
    for name, pattern in FILES.items():
        # newline="" keeps the file's line endings as they are when it's written back.
        text = (root / name).read_text(encoding="utf-8", newline="")
        matches = list(pattern.finditer(text))
        if len(matches) != 1:
            sys.exit(f"Expected one version line in {name}, found {len(matches)}")
        found[name] = text, matches[0]
    return found


def main() -> None:
    parser = argparse.ArgumentParser(description="Set Calculatro's version in every file that has it.")
    parser.add_argument("version", help="the new version, MAJOR.MINOR.PATCH (no leading v)")
    parser.add_argument("--no-lock", action="store_true", help="don't run uv lock afterwards")
    parser.add_argument("--root", type=Path, default=ROOT, help=argparse.SUPPRESS)  # for the tests
    args = parser.parse_args()

    new = parsed(args.version)
    found = current(args.root)
    versions = {name: match.group(1) for name, (_, match) in found.items()}
    if len(set(versions.values())) != 1:
        listed = "\n".join(f"  {name}: {version}" for name, version in versions.items())
        sys.exit(f"The files' versions differ; make them the same first:\n{listed}")
    old = next(iter(versions.values()))
    if new <= parsed(old):
        sys.exit(f"{args.version} isn't newer than the current version, {old}")

    for name, (text, match) in found.items():
        start, end = match.span(1)
        (args.root / name).write_text(text[:start] + args.version + text[end:], encoding="utf-8", newline="")
        print(f"{name}: {old} -> {args.version}")

    if not args.no_lock:
        subprocess.run(["uv", "lock"], cwd=args.root, check=True)


if __name__ == "__main__":
    main()
