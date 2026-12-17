"""scripts/bump_version.py, run on copies of the real files."""

import json
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

import calculatro

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "bump_version.py"
FILES = ["pyproject.toml", "calculatro/__init__.py", "mod/Calculatro/lovely.toml", "mod/Calculatro/Calculatro.json"]


@pytest.fixture
def root(tmp_path: Path) -> Path:
    for name in FILES:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, tmp_path / name)
    return tmp_path


def bump(root: Path, version: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(SCRIPT), version, "--no-lock", "--root", str(root)],
                          capture_output=True, text=True, encoding="utf-8")


def versions(root: Path) -> list[str]:
    namespace: dict[str, str] = {}
    exec((root / "calculatro/__init__.py").read_text(encoding="utf-8"), namespace)
    return [
        tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"],
        namespace["__version__"],
        tomllib.loads((root / "mod/Calculatro/lovely.toml").read_text(encoding="utf-8"))["manifest"]["version"],
        json.loads((root / "mod/Calculatro/Calculatro.json").read_text(encoding="utf-8"))["version"],
    ]


def newer() -> str:
    major, minor, patch = calculatro.__version__.split(".")
    return f"{major}.{minor}.{int(patch) + 1}"


def test_the_repository_versions_match():
    assert versions(ROOT) == [calculatro.__version__] * 4


def test_bump_sets_every_version_and_changes_nothing_else(root: Path):
    before = {name: (root / name).read_bytes() for name in FILES}
    result = bump(root, newer())
    assert result.returncode == 0, result.stderr
    assert versions(root) == [newer()] * 4
    for name in FILES:
        assert (root / name).read_bytes() == before[name].replace(
            calculatro.__version__.encode(), newer().encode(), 1), name


@pytest.mark.parametrize("version", ["v9.0.0", "9.0", "9.0.0-beta", "0.0.1"])
def test_bump_refuses_a_bad_or_older_version(root: Path, version: str):
    before = {name: (root / name).read_bytes() for name in FILES}
    result = bump(root, version)
    assert result.returncode == 1 and result.stderr
    assert {name: (root / name).read_bytes() for name in FILES} == before


def test_bump_refuses_files_that_already_differ(root: Path):
    init = root / "calculatro/__init__.py"
    init.write_text(init.read_text(encoding="utf-8").replace(calculatro.__version__, "0.9.0"), encoding="utf-8")
    result = bump(root, "9.0.0")
    assert result.returncode == 1 and "differ" in result.stderr
    assert versions(root)[0] == calculatro.__version__
