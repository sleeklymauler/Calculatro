"""Fixtures shared by the test modules. Shared helpers that aren't fixtures are plain modules
beside this one: `mocked_game`, `panel_driver`, `hand_driver`, `poker`, `search_oracle`, `state_oracle`,
`game_order`, `rounds`, `slow_cases`, `pool_tasks` and `fakes`."""

import argparse

import pytest

from calculatro import process, release, search, tasks
from calculatro.engine import sampling
from fakes import FakeClock
from hand_driver import Game
from mocked_game import MOCK_THREAD, new_lua


@pytest.hookimpl(tryfirst=True)
def pytest_xdist_auto_num_workers(config: pytest.Config) -> int | None:
    """No workers for `-n auto` when the perf tests are selected (`-m perf`): their timings are compared with a
    baseline measured on an otherwise idle machine. pyproject.toml's `-m 'not perf and not fuzz and not slow'` is the
    usual expression without them."""
    markexpr = config.getoption("markexpr")
    return 0 if "perf" in markexpr and "not perf" not in markexpr else None


FUZZ_ALWAYS = 3  # seeds of test_fuzz that run with every `pytest`, so its generator keeps working


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--fuzz-seeds", type=int, default=1000, help="how many seeds test_fuzz runs with -m fuzz")
    parser.addoption("--fuzz-base", type=int, default=0, help="test_fuzz's first seed")
    parser.addoption("--shard", type=_shard, metavar="I/N",
                     help="run only the I-th of N parts of the selected tests, as each of CI's test jobs does")


def _shard(text: str) -> tuple[int, int]:
    """`--shard`'s "I/N", I from 1 to N."""
    index, _, count = text.partition("/")
    if not (index.isdecimal() and count.isdecimal() and 1 <= int(index) <= int(count)):
        raise argparse.ArgumentTypeError(f"expected I/N with I from 1 to N, not {text!r}")
    return int(index), int(count)


@pytest.hookimpl(trylast=True)  # after -m and -k have deselected theirs, so the parts are even
def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Keep every N-th test for `--shard`: together the N parts are all the tests. Taking them in turn shares out
    the slow ones, which are mostly cases of the same few tests, next to each other."""
    if shard := config.getoption("shard"):
        index, count = shard
        kept = items[index - 1::count]
        config.hook.pytest_deselected(items=[item for i, item in enumerate(items) if i % count != index - 1])
        items[:] = kept


def pytest_generate_tests(metafunc: pytest.Metafunc) -> None:
    """`fuzz_seed`: --fuzz-base and the --fuzz-seeds after it. All but the first few are marked `fuzz`."""
    if "fuzz_seed" in metafunc.fixturenames:
        base, count = metafunc.config.getoption("fuzz_base"), metafunc.config.getoption("fuzz_seeds")
        metafunc.parametrize("fuzz_seed", [
            pytest.param(base + i, id=str(base + i), marks=() if i < FUZZ_ALWAYS else pytest.mark.fuzz)
            for i in range(max(count, 1))])


@pytest.fixture(params=["lupa", "lupa.luajit21"], ids=["lua", "luajit"])
def lua(request, tmp_path):
    """The mod running against a mocked game, in each Lua runtime: LuaJIT as in the game, and a newer Lua.
    Skipped without `lupa`."""
    return new_lua(request.param, tmp_path)


@pytest.fixture
def luajit(tmp_path):
    """The mod against a mocked game in LuaJIT only, for what the mod does through LuaJIT's FFI, which the newer Lua
    doesn't have: replacing and reading files with Windows' wide functions. Skipped without `lupa`."""
    return new_lua("lupa.luajit21", tmp_path)


@pytest.fixture
def threaded(luajit):
    """The mod with a mocked `love.thread`, whose thread is run by hand (`RUN_THREAD`). LuaJIT only: the thread
    replaces the state file through the FFI."""
    luajit[0].execute(MOCK_THREAD)
    return luajit


@pytest.fixture
def game(lua):
    """A hand moved frame by frame."""
    return Game(lua)


@pytest.fixture(autouse=True)
def priority_kept(monkeypatch) -> None:
    """`main` lowers the app's priority when the game starts it (`process.set_low_priority`), which in a test
    would be the tests' own process's, for every test after it. (test_process checks the real one in a child.)"""
    monkeypatch.setattr(process, "set_low_priority", lambda: True)


@pytest.fixture(autouse=True)
def no_release_check(monkeypatch) -> None:
    """No test asks GitHub for the latest release: `main` checks for one (release.UpdateCheck) while a state has
    "Check for updates" on, as the mod's default does. Tests of the check give it a `fetch` of their own."""
    def offline(*args, **kw):
        raise OSError("tests don't reach GitHub")
    monkeypatch.setattr(release, "fetch_latest", offline)


@pytest.fixture
def no_estimates(monkeypatch) -> None:
    """build_report gets no estimates unless a test gives it some (`estimating`): with the engine stubbed, the real
    ones would estimate odds other than the stub's."""
    monkeypatch.setattr(tasks, "estimate_discard", lambda *args, **kw: None)


@pytest.fixture
def fake_clock(monkeypatch) -> FakeClock:
    """The engine's and the search's clock, moving on 10 µs each time it's read (about a fast machine's time
    between reads). Seeded estimates stop at a deadline: by the real clock, a busy machine (a CI runner running
    the tests in parallel) draws fewer samples, and gets other ranges, which can miss the exact odds."""
    clock = FakeClock(1e-5)
    monkeypatch.setattr(sampling, "monotonic", clock)
    monkeypatch.setattr(search, "monotonic", clock)
    return clock
