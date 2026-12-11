# Contributing to Calculatro

Thanks for your interest! Bug reports, ideas and pull requests are all welcome. For anything bigger than a small
fix, consider opening an issue first so we can talk about the approach.

## How it fits together

Calculatro has two halves, connected by two JSON files in `%AppData%\Balatro\calculatro_data`:

- **The mod** (`mod/Calculatro/`, Lua, loaded by [Lovely](https://github.com/ethangreen-dev/lovely-injector)):
  writes the game state to `state.json` (at most ~5×/sec, only when something changes), reads the odds
  back from `odds.json` and draws the panel. It also owns what's tracked, through the panel's target
  editor.
- **The app** (`calculatro/`, Python, no runtime dependencies): reads the state, computes exact odds and the best
  discards, and writes the odds file.

The detailed developer reference is in `docs/`: [architecture.md](docs/architecture.md) (both halves and the contract
between them), [panel.md](docs/panel.md), [probability-model.md](docs/probability-model.md),
[jokers.md](docs/jokers.md) and [blinds.md](docs/blinds.md) (the game's rules, from its code) and
[performance](docs/performance/README.md).

If you use a coding agent, [AGENTS.md](AGENTS.md) is its short guide: the commands, the rules that must not break and
which page to read for what. Most agents read it on their own. `CLAUDE.md` and `GEMINI.md` only import it, for the
tools that look for those names, so edit `AGENTS.md` rather than them.

## Setup

You need Windows, Balatro with the [Lovely injector](https://github.com/ethangreen-dev/lovely-injector/releases)
(see the [README](README.md#installation-users)) and [uv](https://docs.astral.sh/uv/getting-started/installation/),
which installs Python 3.14 if you don't have it. The scripts run in Windows PowerShell 5.1 (built into Windows) or
PowerShell 7.

1. Clone the repository and install the app with its dev tools (`pytest`, `lupa`, `ruff`, `ty`) into `.venv`, at the
   versions `uv.lock` pins:
   ```pwsh
   git clone https://github.com/sleeklymauler/Calculatro.git
   cd Calculatro
   uv sync
   ```
   `uv run` syncs again before each command, so `.venv` follows `uv.lock` as you pull. To change a dependency, edit
   `pyproject.toml`, then run `uv lock` and commit `uv.lock` with it (CI installs with `--locked`, and fails on a
   stale lock). Without uv, `python -m venv .venv` and `.venv\Scripts\pip install -e . --group dev` (pip 25.1+)
   install the same tools, unpinned.
2. Install the mod into the game:
   ```pwsh
   powershell -ExecutionPolicy Bypass -File scripts\install_mod.ps1
   ```
   This replaces `%AppData%\Balatro\Mods\Calculatro` (a release install included) with `mod/Calculatro`, and
   writes the venv's `pythonw.exe` to the mod's `launch.txt`, so the game starts the app from your checkout. Pass
   `-NoAutoStart` to start the app yourself instead (until you do, the panel says "App didn't start"), and `-GameDir <folder>` if Balatro isn't in Steam's default
   folder (it's only used to check that Lovely is installed).
3. Launch Balatro. The app runs in the background and exits with the game; errors go to
   `%AppData%\Balatro\calculatro_data\calculatro.log`.

Python changes take effect the next time the game starts the app (the install is editable). **Lua changes need
`install_mod.ps1` again**, then a restart of the game.

### Running the app by hand

```pwsh
uv run calculatro watch
```

This writes the odds for the panel, as the app the game starts does, and prints its errors. Only one app writes
the odds file: if the game already started one, this one says so and exits. To see your changes on the panel,
install with `-NoAutoStart` and start the app by hand. `--file` reads the state from another path.

To see the odds as text instead, for debugging, run `uv run calculatro odds`. It prints the
current state and its odds once (and the best discard, with `--search ROW`), and runs beside the game's app.
Give it a file to read another state, such as the `state.json` from a bug report.

## Tests and lint

```pwsh
uv run pytest                            # everything but the performance timings and slowest scenarios, one worker per core
uv run pytest -n0 tests\test_engine.py   # a few tests, without starting the workers
uv run pytest -m fuzz                    # random states against brute force (--fuzz-seeds N for more)
uv run ruff check .                      # lint (--fix applies the safe fixes)
uv run ty check                          # type check the app and the test helpers (not test_*.py)
```

The tests run in parallel with `pytest-xdist`. In VS Code's test explorer, a full run fails with
`Error attempting to connect to extension named pipe ... [Errno 22] Invalid argument` and an `INTERNALERROR`: each
worker connects to the extension's results pipe, which takes only a few connections at once. Cap the workers in
`.vscode/settings.json` (`-n0` if it still fails):

```json
"python.testing.pytestArgs": ["tests", "-n", "4"]
```

The tests cover the app, and run the mod's real Lua (via `lupa`, under both LuaJIT and a newer Lua) against a mocked
game: the exported snapshot, the panel and its animation, and a lint of the mod's globals. So most mod changes can be tested without the game, but
please also try them in game, and on a 16:9 screen if you can, since the panel's layout and shadows aren't covered.

A plain `pytest` also checks the exact results of the performance scenarios, bar the slowest, without timing them.
The full performance tests are separate:

```pwsh
uv run python tests\perf\benchmark.py                                  # time the engine on a set of game situations
uv run python tests\perf\benchmark.py --save tests\perf\baseline.json  # record your machine's baseline
uv run pytest -m perf                                                  # check exact results, and timings against it
```

Run them before and after changing the engine or the search. See [docs/performance](docs/performance/README.md).

## Things to keep in mind

- **No cheating.** The mod must never export anything the player can't see: the deck goes out as a sorted multiset
  (no draw order), merged with the face-down cards so which cards are face down doesn't show. Odds have to come from what's on screen.
- **The mod runs on LuaJIT (Lua 5.1)**, so avoid Lua 5.2+ features: the Lua tests run under LuaJIT too. The mod may
  not assign globals, and reads only the game's and LuaJIT's (`tests/test_lua_globals.py`).
- **JSON shapes are versioned.** If you change what the state or odds file contains, bump the schema on both
  sides (`SCHEMA` in `state.py` with `schema` in `core.lua`, `overlay.SCHEMA` with `odds_schema`).
- **Panel text must be ASCII:** the game's font has no arrows or suit symbols, so those are drawn instead.
  Place UI relative to game objects in the game's own units, never in pixels, so it works on any screen.
- **Keep slow work cancellable:** a new selection cancels the odds being calculated (`engine.Cancelled`).
- **New joker or boss rules** belong in `docs/jokers.md` or `docs/blinds.md` with the game's exact behaviour, and
  joker rules need a benchmark scenario in `tests/perf/scenarios.py`.

## Pull requests

- Keep each one to one change, with tests for it, and `pytest`, `ruff check .` and `ty check` passing.
  [CI](.github/workflows/ci.yml) runs them on every pull request, the tests on Python 3.14.
- Update AGENTS.md, the README or `docs/` when you change what they describe.

## Releases

For maintainers: set the same version in `pyproject.toml` and `mod/Calculatro/lovely.toml`, commit and push, then
tag it:

```pwsh
git tag -a v0.2.0 -m "Calculatro 0.2.0"
git push origin v0.2.0
```

The [Release workflow](.github/workflows/release.yml) runs the tests, builds `Calculatro-0.2.0-windows.zip` with
`scripts/build_release.ps1` (the mod with an embeddable Python and the app inside, so players don't need Python)
and attaches it to a draft release, to check and publish on GitHub. To build the zip locally:
`powershell -ExecutionPolicy Bypass -File scripts\build_release.ps1`, which writes it to `dist\`.

By contributing, you agree that your contributions are licensed under the [GPL-3.0](LICENSE), like the rest of
Calculatro.
