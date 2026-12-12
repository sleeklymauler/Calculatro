"""Says whether python.org has a newer bugfix release of the Python the release zip bundles.

Reads `$PythonVersion` and `$PythonSha256` from build_release.ps1, and checks them against
python.org's release API: the bundled version's 64-bit embeddable package must still have the
pinned SHA-256, and the newest published release of the same minor version (3.14.x) is reported
with its own SHA-256, ready to paste into the build script. A new minor version (3.15) isn't
reported: moving to one is a decision, not an update.

Exits 0 whether or not there's a newer release, and 1 if the pinned hash doesn't match
python.org's or the API can't be read. With GITHUB_OUTPUT set (in a workflow), it also writes
`current`, `latest`, `sha256` and `outdated` (true or false) there.

Standard library only: `python scripts/check_python_release.py`.
"""

import json
import os
import re
import sys
import urllib.request
from pathlib import Path
from typing import Any

BUILD_SCRIPT = Path(__file__).with_name("build_release.ps1")
API = "https://www.python.org/api/v2/downloads"


def fetch(url: str) -> Any:  # JSON from python.org
    request = urllib.request.Request(url, headers={"User-Agent": "calculatro-python-check"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def pinned() -> tuple[str, str]:
    text = BUILD_SCRIPT.read_text(encoding="utf-8")
    version = re.search(r'^\$PythonVersion = "([^"]+)"', text, re.MULTILINE)
    sha256 = re.search(r'^\$PythonSha256 = "([0-9a-fA-F]{64})"', text, re.MULTILINE)
    if not version or not sha256:
        sys.exit(f"Couldn't find $PythonVersion and $PythonSha256 in {BUILD_SCRIPT.name}")
    return version.group(1), sha256.group(1).lower()


def releases(minor: str) -> dict[tuple[int, ...], str]:
    """Every published final release of the minor version, by version, with its API resource."""
    found = {}
    for release in fetch(f"{API}/release/?is_published=true"):
        match = re.fullmatch(rf"Python ({re.escape(minor)}\.\d+)", release["name"])
        if match and not release["pre_release"]:
            found[tuple(int(part) for part in match.group(1).split("."))] = release["resource_uri"]
    return found


def embeddable_sha256(resource_uri: str, version: str) -> str:
    release_id = resource_uri.rstrip("/").rsplit("/", 1)[-1]
    name = f"python-{version}-embed-amd64.zip"
    for file in fetch(f"{API}/release_file/?release={release_id}"):
        if file["url"].endswith("/" + name):
            return file["sha256_sum"].lower()
    sys.exit(f"python.org lists no {name}")


def main() -> None:
    current, current_sha256 = pinned()
    minor = current.rsplit(".", 1)[0]
    found = releases(minor)
    key = tuple(int(part) for part in current.split("."))
    if key not in found:
        sys.exit(f"python.org has no published release {current}")
    if embeddable_sha256(found[key], current) != current_sha256:
        sys.exit(f"The SHA-256 pinned for {current} isn't python.org's: check build_release.ps1")

    newest = max(found)
    latest = ".".join(map(str, newest))
    sha256 = embeddable_sha256(found[newest], latest) if newest > key else current_sha256
    outdated = newest > key
    if outdated:
        print(f"Python {latest} is out; the release bundles {current}.")
        print(f'$PythonVersion = "{latest}"')
        print(f'$PythonSha256 = "{sha256}"')
    else:
        print(f"The release bundles Python {current}, the newest {minor}.x.")

    if output := os.environ.get("GITHUB_OUTPUT"):
        with open(output, "a", encoding="utf-8") as file:
            file.write(f"current={current}\nlatest={latest}\nsha256={sha256}\n")
            file.write(f"outdated={str(outdated).lower()}\n")


if __name__ == "__main__":
    main()
