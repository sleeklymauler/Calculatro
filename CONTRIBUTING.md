# Contributing to Calculatro

Thanks for your interest! Bug reports, ideas and pull requests are all welcome. For anything bigger than a small
fix, consider opening an issue first so we can talk about the approach.

## Table of contents

- [How it fits together](#how-it-fits-together)
- [Setup](#setup)
  - [Running the app by hand](#running-the-app-by-hand)
- [Tests and lint](#tests-and-lint)
  - [Type checking](#type-checking)
- [Things to keep in mind](#things-to-keep-in-mind)
- [Pull requests](#pull-requests)
- [Releases](#releases)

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
[jokers.md](docs/jokers.md) and [blinds.md](docs/blinds.md) (the game's rules, from its code),
[performance](docs/performance/README.md) and [porting.md](docs/porting.md) (a draft on supporting macOS and Linux).

If you use a coding agent, [AGENTS.md](AGENTS.md) is its short guide: the commands, the rules that must not break and
which page to read for what. Most agents read it on their own. `CLAUDE.md` and `GEMINI.md` only import it, for the
tools that look for those names, so edit `AGENTS.md` rather than them.

## Setup

You need Windows, Balatro with the [Lovely injector](https://github.com/ethangreen-dev/lovely-injector/releases)
(see the [README](README.md#installation-users)) and [uv](https://docs.astral.sh/uv/getting-started/installation/),
which installs Python 3.15 if you don't have it. The scripts run in Windows PowerShell 5.1 (built into Windows) or
PowerShell 7.

1. Clone the repository and install the app with its dev tools (`pytest`, `pytest-xdist`, `lupa`, `ruff`, `ty`) into `.venv`, at the
   versions `uv.lock` pins:
   ```pwsh
   git clone https://github.com/sleeklymauler/Calculatro.git
   cd Calculatro
   uv sync
   ```
   `uv run` syncs again before each command, so `.venv` follows `uv.lock` as you pull. To change a dependency, edit
   `pyproject.toml`, then run `uv lock` and commit `uv.lock` with it (CI installs with `--locked`, and fails on a
   stale lock). Without uv, `python -m venv .venv` and `.venv\Scripts\pip install -e . --group dev` (pip 25.1+)
   install the same tools, within `pyproject.toml`'s bounds rather than at `uv.lock`'s pins.
2. Install the mod into the game:
   ```pwsh
   powershell -ExecutionPolicy Bypass -File scripts\install_mod.ps1
   ```
   This replaces `%AppData%\Balatro\Mods\Calculatro` (a release install included) with `mod/Calculatro`, and
   writes the venv's `pythonw.exe` to the mod's `launch.txt`, so the game starts the app from your checkout. Pass
   `-NoAutoStart` to start the app yourself instead (until you do, the panel says "App didn't start"), and `-GameDir <folder>` if Balatro isn't in one of Steam's
   libraries (it's only used to check that Lovely is installed).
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
Give it a file to read another state, such as the `state.json` from a bug report. `uv run calculatro --version` prints the app's version.

## Tests and lint

```pwsh
uv run pytest                            # everything but the performance timings and slowest scenarios, one worker per core
uv run pytest -n0 tests\test_engine.py   # a few tests, without starting the workers
uv run pytest -m fuzz                    # random states against brute force (--fuzz-seeds N for more)
uv run pytest -m slow                    # exact results of the slowest performance scenarios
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
game: the exported snapshot, the panel and its animation, playing with a controller, and a lint of the mod's globals. So most mod changes can be tested without the game, but
please also try them in game, and on a 16:9 screen if you can, since the panel's layout and shadows aren't covered,
nor where a controller's focus goes in each direction.

A plain `pytest` also checks the exact results of the performance scenarios, bar the slowest, without timing them
(`pytest -m slow` checks those, and needs no baseline).
The full performance tests are separate:

```pwsh
uv run python tests\perf\benchmark.py                                  # time the engine on a set of game situations
uv run python tests\perf\benchmark.py --save tests\perf\baseline.json  # record your machine's baseline
uv run pytest -m perf                                                  # check exact results, and timings against it
```

Run them before and after changing the engine or the search. See [docs/performance](docs/performance/README.md).

### Type checking

`uv run ty check` checks `calculatro/` and the tests' shared helpers (`fakes`, `poker`, the oracles and drivers,
`conftest.py`, and `tests/perf`'s scenarios and benchmark). It's configured in `pyproject.toml` (`[tool.ty]`):

- **Not the `test_*` modules.** They build states from `**dict`s, which ty reads as one union of every value's
  type, and check results typed `X | None` or `Search | TooSlow`. Satisfying it would take an annotation or an
  `assert` on almost every test, to catch what the test would fail on anyway.
- **As on Windows** (`python-platform = "win32"`), so it gives the same result in a Linux sandbox, where
  `ctypes.WinDLL` and the like would otherwise be missing (`process.py`).
- **The helpers by name** (`extra-paths`), as pytest's `pythonpath` lets the tests import them.

Beyond ty's default rules, three of its optional ones are errors:

| Rule | Why it's on |
|---|---|
| `unused-ignore-comment` | A `# ty: ignore` that's no longer needed goes, with the reason it gave. |
| `redundant-cast` | Likewise a `cast` to the type ty already infers. |
| `missing-override-decorator` | An override is marked `@typing.override`, so renaming the method it overrides (`Runner.submit`, say) is an error instead of leaving the override uncalled. |

The other optional rules stay off. With all of them on (ty 1.4, December 2026), they found:

| Rule | Found | Why it's off |
|---|---|---|
| `missing-type-argument` | 168 | Mostly bare `tuple` and `dict` as memo and cache keys, whose full types would be long and catch little: the keys are built in one place and only compared. Write the type arguments where they help (`Future[T]`, whose `result()` they type). |
| `unsound-return`, `unsound-assignment` | 25 | Values typed `Unknown` or `Any` (from parsed JSON, or past ty's inference) returned or assigned as a precise type. Fixing them is casts, not checks. |
| `truthiness-test-of-none-union` | 11 | Treating `0` or `""` like `None` is deliberate: a "Memory limit" of 0 is none set. |
| `redundant-condition-strict` | 3 | False positives: ty doesn't see a method change an attribute (`pool.py`'s `_fallen`). |
| `possibly-unresolved-reference` | 4 | False positives: `counting.py` sets those variables under the same flags as it uses them. |

`uv run ty check --error all` shows them all, to see whether that's still so after a ty upgrade.

When ty can't see why a value has its type:

- an `assert` that says why (`assert best is not None  # ...`) where the code knows a value is set;
- a `cast` where a value comes back as `object`, as the results of `spread.py`'s tasks do;
- `# ty: ignore[rule]  # why` only in the engine's innermost loops, where an `assert` would cost time.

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

- Only maintainers can push to this repository, so [fork it](https://github.com/sleeklymauler/Calculatro/fork), push
  a branch to your fork and open the pull request from there. If you've already cloned this repository,
  `gh repo fork --remote` creates the fork and points `origin` at it.
- Keep each one to one change, with tests for it, and `pytest`, `ruff check .` and `ty check` passing.
  [CI](.github/workflows/ci.yml) runs them on every pull request, the tests on Python 3.15.
  The tests run in four parts at once; `uv run pytest --shard 2/4` runs the second.
  It also checks that the tests load on Linux (`collect-linux`), without running them: many test Windows
  behaviour and fail there ([AGENTS.md](AGENTS.md)).
- Update AGENTS.md, the README or `docs/` when you change what they describe.

## Releases

For maintainers: set the version with `uv run python scripts/bump_version.py 1.2.3`, which changes it in all four files
that have it (`pyproject.toml`, `calculatro/__init__.py`, and the mod's `lovely.toml` and `Calculatro.json`) and in
`uv.lock`, then commit and merge that. To check the release build first, run the
[Release workflow](.github/workflows/release.yml) by hand (Actions > Release > Run workflow): it lints, type checks, tests and
builds the zip, keeping it as the run's artifact, and releases nothing (but the zip gets a public build record, as below). Then tag the merged commit:

```pwsh
git tag -a v1.2.3 -m "Calculatro 1.2.3"
git push origin v1.2.3
```

The [Release workflow](.github/workflows/release.yml) runs the same checks, builds `Calculatro-1.2.3-windows.zip` with
`scripts/build_release.ps1` (the mod with an embeddable Python and the app inside, so players don't need Python)
and attaches it to a draft release, with the zip's SHA-256 at the top of its notes, to check and publish on GitHub. It also signs a public record that the
workflow built that zip; the notes have the command that checks it, so keep it in them. To build the zip locally:
`powershell -ExecutionPolicy Bypass -File scripts\build_release.ps1`, which writes it to `dist\`.

By contributing, you agree that your contributions are licensed under the [GPL-3.0](LICENSE), like the rest of
Calculatro.
