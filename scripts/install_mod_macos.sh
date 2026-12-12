#!/usr/bin/env bash
# Installs the mod into Balatro's macOS save directory. For a player's release zip, unzip it into
# ~/Library/Application Support/Balatro/Mods and skip this script; it's for developers and for installing
# a copy of this repository. Lovely must be installed first (liblovely.dylib and run_lovely_macos.sh in the
# game's folder, with the game started from that script in Terminal).
#
# With no --python, launch.txt is removed and the release's bundled Python is used. With --python, the
# interpreter's path (a venv's bin/python) is written to launch.txt, and the app package beside this script
# is installed into that venv so it can be imported.
set -euo pipefail

python_path=""
while [[ $# -gt 0 ]]; do
    case "$1" in
        --python) python_path="$2"; shift 2 ;;
        *) echo "Unknown option: $1" >&2; exit 2 ;;
    esac
done

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
mods="$HOME/Library/Application Support/Balatro/Mods"
mkdir -p "$mods"
rm -rf "$mods/Calculatro"
cp -R "$root/mod/Calculatro" "$mods/Calculatro"
if [[ -n "$python_path" ]]; then
    printf '%s\n' "$python_path" > "$mods/Calculatro/launch.txt"
    "$python_path" -m pip install --quiet --editable "$root"
else
    rm -f "$mods/Calculatro/launch.txt"
fi
echo "Installed $mods/Calculatro. Start the game with run_lovely_macos.sh from Terminal."
