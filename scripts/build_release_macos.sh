#!/usr/bin/env bash
# Builds dist/Calculatro-<version>-macos-<arch>.zip: the mod with a bundled, relocatable Python and the app
# in its python/ folder, which the mod runs when there's no launch.txt. Players unzip it into
# ~/Library/Application Support/Balatro/Mods; no Python install needed.
#
# A macOS embeddable Python doesn't exist. Pass the unpacked directory of a python-build-standalone
# "install_only" archive (the same builds uv installs), for the architecture being built:
#   ./scripts/build_release_macos.sh --arch arm64 --python /path/to/python/install --tag v0.1.0
# Download the archive for your CPU from python-build-standalone's releases and check its SHA-256 against
# the release's checksums before unpacking. Build one zip per architecture (arm64, x86_64).
#
# An unsigned Python downloaded in a zip is quarantined by Gatekeeper. Until the release is signed and
# notarized, tell players to run, after unzipping:
#   xattr -dr com.apple.quarantine ~/Library/Application\ Support/Balatro/Mods/Calculatro
set -euo pipefail

arch=""
python_dir=""
tag=""
while [[ $# -gt 0 ]]; do
    case "$1" in
        --arch) arch="$2"; shift 2 ;;
        --python) python_dir="$2"; shift 2 ;;
        --tag) tag="$2"; shift 2 ;;
        *) echo "Unknown option: $1" >&2; exit 2 ;;
    esac
done
if [[ "$arch" != "arm64" && "$arch" != "x86_64" ]]; then
    echo "--arch must be arm64 or x86_64" >&2; exit 2
fi
if [[ -z "$python_dir" || ! -x "$python_dir/bin/python3" ]]; then
    echo "--python must be an unpacked python-build-standalone install (with bin/python3)" >&2; exit 2
fi

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
version="$(grep -m1 -E '^version = ' "$root/pyproject.toml" | cut -d'"' -f2)"
for file in "mod/Calculatro/lovely.toml" "mod/Calculatro/Calculatro.json" "calculatro/__init__.py"; do
    grep -q "$version" "$root/$file" || { echo "Version mismatch in $file" >&2; exit 1; }
done
if [[ -n "$tag" && "$tag" != "v$version" ]]; then
    echo "Tag $tag doesn't match the version ($version)" >&2; exit 1
fi

dist="$root/dist"
stage="$dist/stage-macos-$arch"
rm -rf "$stage"
mkdir -p "$stage/Calculatro"
cp -R "$root"/mod/Calculatro/. "$stage/Calculatro/"
cp "$root/LICENSE" "$stage/Calculatro/"
rm -f "$stage/Calculatro/launch.txt"
# The repository's lovely.toml dumps patched game files; players don't need that.
sed 's/^dump_lua = true$/dump_lua = false/' "$stage/Calculatro/lovely.toml" > "$stage/Calculatro/lovely.toml.tmp"
mv "$stage/Calculatro/lovely.toml.tmp" "$stage/Calculatro/lovely.toml"
mkdir -p "$stage/Calculatro/python"
cp -R "$python_dir"/. "$stage/Calculatro/python/"
cp -R "$root/calculatro" "$stage/Calculatro/python/calculatro"

# Check the bundled Python can import and run the app (including worker processes).
( cd "$stage/Calculatro/python" && PYTHONPATH=. ./bin/python3 -m calculatro --help > /dev/null )
find "$stage/Calculatro/python" -type d -name __pycache__ -prune -exec rm -rf {} +

zip="$dist/Calculatro-$version-macos-$arch.zip"
rm -f "$zip"
( cd "$stage" && zip -q -r "$zip" Calculatro )
echo "Built $zip ($(du -h "$zip" | cut -f1), Python $("$python_dir/bin/python3" --version))"
echo "Before playing, remove Gatekeeper's quarantine if the release isn't signed:"
echo "  xattr -dr com.apple.quarantine ~/Library/Application\\ Support/Balatro/Mods/Calculatro"
