# Architecture

How the two halves of Calculatro are built, how they start and fail, and the contract between
them. The panel has its own page, [panel.md](panel.md), and the odds theirs,
[probability-model.md](probability-model.md).

Two halves are connected by two JSON files in `%AppData%\Balatro\calculatro_data`:

```
Lovely mod (Lua)  -- state.json -->  Python app
                  <-- odds.json ---
```

That folder also holds the settings (`settings.json`) and the log (`calculatro.log`). Its name and the
files' are declared once on each side, `data_dir` and `data_files` in `core.lua` and `calculatro/paths.py`
in the app, which must match (`test_paths_match_the_mod`). The app's `--file` changes the state file,
and the odds and log go beside it. It's not the mod's own folder, `Mods\Calculatro`, which is deleted
to update the mod and would lose the settings with it. `Calculatro.create_data_dir` creates it as the
mod starts, before starting the app, which opens its log there at once. Writes that fail create it
again first (`worker.write_file`, `log_error`), in case the player deleted it while playing.

## The mod

`mod/Calculatro/lovely.toml` registers each Lua file as a module, `calculatro.<file>` (`calculatro`
for `calculatro.lua`). Lovely's names are keys in `package.preload`, which every mod shares, so a
bare `json` would clash with other mods'. A new file must be registered there. It also patches
`Game:update` to call `calculatro.lua` every frame, and `Controller:key_press_update` for the
panel's hotkey (`C`). A gamepad's hotkeys need no patch ([panel.md](panel.md#controllers)).

`Calculatro.json` and `steamodded.lua` are only for Steamodded, which the mod doesn't need: with
Steamodded installed, they give the mod's entry in its mod list a version, author, description and
icon (`assets/1x/icon.png`, 34×34, and `assets/2x`, 68×68), instead of "(Lovely Mod)".
`steamodded.lua` isn't a Lovely module, so it's left out of `lovely.toml` and the modules' tests.

The modules share one table, `Calculatro` (`core.lua`; it's what `require('calculatro')` returns).
Each adds its functions to it and calls the others' through it, requires the modules it uses (they
have no cycles, and each loads on its own), and returns only what other modules need besides
(helpers and constants, imported into locals).

| Module | What it holds |
|---|---|
| `core` | settings and state |
| `json` | the encoder and decoder |
| `tracked` | what's tracked |
| `builder` | the card query builder |
| `snapshot` | what's exported |
| `search` | best discard's mod side |
| `worker` | the thread that uses the state, odds and settings files |
| `files` | the state and odds files, saving the settings, the Windows FFI |
| `log` | `guard`, `report` |
| `app` | starting the app |
| `widgets` | the definition nodes and sizes the views share |
| `uibox` | what's done to a built box, `remove_box` |
| `anim` | the panel's animation |
| `controller` | a gamepad's focus, on the panel and between it and the cards |
| `memory` | the "Memory limit" setting's choices, from the computer's memory (through the FFI) |
| `cores` | the "Cores used" setting's choices, from the computer's cores |
| `odds`, `editor`, `settings` | the panel's three views: model, definition (`settings` also reads the settings file) |
| `panel` | placing and refreshing it, its hotkeys and a gamepad's buttons |
| `observe` | what the hand's order has shown about its face-down cards |
| `hint` | the box over a hovered face-down card |
| `calculatro.lua` | only the hooks |

### Snapshots

`Calculatro.update` throttles itself to ~5 snapshots/sec, serializes Balatro's global `G` with its
own JSON encoder, and writes `%AppData%\Balatro\calculatro_data\state.json` only when the output changes:
it writes to `.tmp`, then does `MoveFileExW` over it. A write that fails, as when the app has the file
open, is tried again with the next snapshot, and reported after 10 in a row. Each written snapshot
gets an `id` (`<session>:<seq>`).

The files are used on a thread of its own (`worker.lua`), since creating the `.tmp` now and then takes
Windows hundreds of milliseconds, which froze the game on the main thread. Reading the odds file has
to be there too: `love.filesystem` takes a lock (PhysFS's) that a stalled write in another thread holds,
so a read on the main thread froze the game just as long. It skips to the newest snapshot it was given,
and `Calculatro.check_worker` hears each frame what was written (`state_id` is the last one written, not
the last one handed over) and gets any new odds file. The thread is its own Lua state, so it has its
own copy of the FFI calls. Nothing may escape it, since an error in a thread stops the game
(`love.threaderror`). LÖVE doesn't stop a thread when the game restarts (`love.event.quit('restart')`,
as Steamodded does after its mods are changed), and named channels outlive the restart too. So each
start numbers its thread in the `calculatro_file_thread` channel and names the thread's channels by that
number. A thread from before the restart sees the number change and ends, and it can't take the new
thread's requests in the meantime. Without `love.thread`, or once the thread has stopped, the mod uses the files
itself (`Calculatro.replace_file`, `read_odds`).

The player's settings ([panel.md](panel.md#settings)) are kept in `settings.json`, which only
the mod uses. It's read once as the mod starts, before the thread does, and written on the thread
(its newest settings, in the same pass as the newest snapshot), or by the mod itself without one: to a
`.tmp` moved over it, like the state. The mod keeps what it handed over until the thread says it's written
(`Calculatro.saving`), and writes it itself if the thread stops first. The
app learns the three it needs, "Memory limit", "Cores used" and "Check for updates", from the snapshot
(`memory_gb`, `cores`, `update_check`).

### File access

All the mod's file access goes through `love.filesystem` with names relative to the save directory,
or Windows' wide functions through the FFI, never `io.open`/`os.rename`/`os.remove`: the save
directory's path is UTF-8, which those read in the ANSI code page, so they fail if the Windows
username isn't plain ASCII (`test_mod_never_uses_a_function_taking_an_ansi_path`).

## The app

`source.py` polls the file's mtime/size → `state.py` parses it into frozen `GameState`/`Card`
dataclasses → `engine/` computes exact odds → `report.py` collects them into a `Report` →
`overlay.py` turns it into the mod's payload, and `__main__.run_watch` writes that to the odds file.
`text.py` formats the state, a `Report` and a search as text, for `calculatro odds` only.

The engine is a package of four modules, each importing only those before it. The rest of the app
imports from `engine` itself, which re-exports what it uses (`engine/__init__.py`):

- `counting`: the counting search, how many draws from the unseen pool make a target or meet a card
  query (`probability`, `count_probability`; [performance/engine.md](performance/engine.md)).
- `discarding`: what a discard does, and every way the final hand can then be made under the bosses
  and jokers that change it (`_finals`), with its exact odds when every face-down card is unknown.
- `evidence`: what the hand's sorts say about face-down cards, the exact odds averaged over what
  they are (`evaluate_discard`, `evaluate_cards`), and the `Session` that keeps what's worked out
  from the evidence ([probability-model.md](probability-model.md#face-down-cards-in-the-hands-sorts)).
- `sampling`: estimates while the exact odds are slow, and `can_miss`
  ([probability-model.md](probability-model.md#approximations)).

- **Jobs.** `__main__.run_watch` runs the odds in a `worker.Job` (daemon thread). Each new state
  cancels the running job (the engine checks the `cancel` Event and raises `engine.Cancelled`).
  Keep new slow code paths cancellable. Best-discard searches run in a second job, cancelled only
  when `search_basis` or the row's target changes, or another search is asked for
  ([panel.md](panel.md#the-apps-side)). The loop itself is short:
  each side is a class of its own in `__main__`, `OddsJobs` for the odds and `SearchJobs` for the
  searches, with `Outbox` delivering their payloads to the panel (and resending them) and `Failures`
  logging what failed.
- **Values as they're found.** `build_report` works out each value (a row's Keep or Discard) in three
  passes, so a quick one is never held up by a slow one: each first with `Limits.quick` (0.25 s), unless
  a try before it ran out of time still checking the hand's sorts, which it would check first too
  (`engine.evidence_unchecked`); then
  an estimate of each that didn't finish, if it has one, in about `Limits.approx` (1 s; stopped at
  twice that, or with `Limits.deals`, 10 s, more if it first builds the sampler of deals its session
  hasn't kept yet, `engine.deals_unbuilt`: about 2 s for The House's first hand sorted both ways, and
  each worker process builds its own); then those,
  from the start, with `Limits.exact` (30 s) each. The order in each pass is
  the panel's, Keep then Discard, but with "Any target" after the hands. Once the quick tries that
  ran out have taken `Limits.quick_pass` (1 s) in all, the quick pass estimates the values it has
  found slow, and then each one straight after its quick try, so a panel of many slow values shows
  its first approximation in about 2 s rather than after every value's quick try (8 s for 30 values). The job reports each partial
  `Report` that shows something new (`Control.progress`), and `run_watch` sends it to the panel as a
  `partial` payload, at most every `PARTIAL_INTERVAL` (0.1 s), none if every value is found sooner.
- **Approximations.** A value that doesn't finish its quick try shows an approximation
  (`report.Approx`: its range `low` to `high`, `how` it was found, an `estimate` if it's one, and the
  `limit` once the exact odds are given up on) until its exact odds arrive, and keeps it if they're
  given up on ([probability-model.md](probability-model.md#approximations)). "Any target"'s bounds
  come from its hands' values, so they need no pass of their own: `build_report` derives them whenever
  it makes a report. A target's estimate (`engine.estimate_discard`), from a sample of the face-down
  cards' deals or else of final hands, is made once, in the pass between, and kept in `known`.
- **Limits.** A job's function gets a `worker.Control`, which is the engine's `cancel` (an Event's
  `is_set` and `wait`) and runs parts with limits (`Control.limited`, `worker.limited`): each part is an
  `Attempt`, a cancel event of its own that the job's cancellation, its deadline or the memory limit
  sets, saying which (`reason`: `TIME`, `MEMORY`, or the job's). One `worker.Watchdog` thread checks
  them every 20 ms: a deadline passed, or the app's committed memory (`process.memory_used`) over
  `process.memory_limit`, which stops every running attempt, of both jobs (with
  [worker processes](#worker-processes), only the largest one's). One stopped for memory while others were
  running, of either job, is marked `crowded` (`TooSlow.crowded`): the memory may have been theirs, so a
  report makes a value's exact try stopped so once more (`report._Builder`). The limit is the player's
  "Memory limit" setting (1, 2, 4 or 8 GB; 2 by default), or half the computer's memory as installed
  (`process.installed_memory`) if that's less. Each state sets it (`run_watch`'s `memory_limit`), and
  it's part of `odds_basis` and `search_basis`, so changing it tries again what was given up on. Deadlines are
  wall-clock: on one core, a search and the odds job share the interpreter lock, so with both running each
  gets about half its time's work done, and a value may be given up on that would finish alone (with worker
  processes, each task has a process to itself). Time the computer sleeps doesn't count: the limits go by
  `clock.monotonic`, which the watchdog ticks, and which leaves out any gap of over 2 s between ticks. A part stopped by a limit is `worker.TooSlow`; one stopped by a new state still
  raises `Cancelled`. Python gives a stopped calculation's memory back to Windows as it unwinds (2 GB in
  about 0.4 s), so the limit is on the app's memory, not its growth; the watchdog stops nothing for
  memory again until it falls below the limit or 2 s pass (`grace`), so another job's next part isn't
  stopped for the memory of the one before. A search is one part, with `Limits.search` (30 s), given up
  sooner once its pace says it can't finish by then (`search.Pace`, `tasks.Paced`), and if
  it's given up on, a second answers from estimates of what it had found, in about
  `Limits.search_estimate` (5 s; `tasks.search_within`, `search.estimated_best`). The engine needs
  nothing for any of this: it raises `Cancelled` as before.
- **The garbage collector.** `engine.gc_paused` turns it off while any job runs (`worker.Job`): a pass
  of the collector runs on the thread that triggers it, without checking `cancel`: over the benchmark's
  scenarios (2026-11-16), 19 had one over 50 ms, and the longest took 0.77 s (a best-discard search with
  Four Fingers and Shortcut), against `cancel`'s 0.1 s. It also costs up to 30% of a search's time
  ([performance](performance/engine.md#garbage-collection)). `tests/test_cancel.py` doesn't catch it with the
  collector on: its runs stop before the full passes over big tables. Each of a job's parts stops at
  its limits. The worst case measured (the 9 GB face-down case, stopped at 2 GB after 18 s) left 6 MB of
  cycles for the collector once it was back on, and `tests/test_cancel.py`'s cases leave a few hundred
  objects each, so pausing it doesn't let memory grow.
- **Odds already worked out.** `build_report` stores each value in `known` as soon as it's
  done, given up on (`TooSlow`), or found slow by the quick pass (`SLOW`: a repeat goes straight to the
  exact pass, showing its approximation at once), and its estimate (under `report.ESTIMATE`, or None if
  it has none), by the row and the cards selected, so going back to an earlier
  selection calculates nothing, and values finished before a job was cancelled aren't lost. A value
  given up on isn't tried again until `known` starts afresh, nor a search given up on (answered from
  estimates or not) until its `search_basis` changes: asked for again, it's answered at once. `run_watch` starts a new `known` whenever
  `odds_basis` changes (`search_basis` without the hand's order, since sorting the hand doesn't change
  the odds, `test_odds_do_not_depend_on_the_hands_order`). A row's key uses the cards, not their
  positions, and `row_key`: a query's text, not the query, since two parses of one may not be equal. There's no size limit:
  one hand has only so many selections, and everything goes at the next discard.
- **The engine's caches.** The hands' patterns, and what the engine works out from them, are kept in
  functools caches, with no size limit but for one (`counting._target_test`, the latest 256), and suit and rank
  relabellings in a plain dict (`hands.relabelling`). What they hold is small, but it's built in the middle of a calculation,
  and keeps the memory of that calculation's temporary objects from going back to Windows (about 200 MB after
  every benchmark scenario once), which the memory limit counts. So `run_watch` empties them
  (`engine.clear_caches`) whenever the rule jokers held change (`rule_jokers`: Four Fingers, Shortcut, Smeared,
  Pareidolia, debuffed or not, since Crimson Heart moves its debuff every hand). Building them again costs up to
  about 0.2 s, with Four Fingers and Shortcut.
- **The engine's session.** What the engine works out from a state's evidence rather than its target (whether
  the hand's sorts fit any deal, the samplers of deals, the windows, the pool's class keys) is kept in an
  `engine.Session`: each cache only its latest few entries. `run_watch` makes one and passes it to every odds
  job and search, and `calculatro odds` one for its report and search, so it's shared between threads (it has
  its own lock). The engine's entry points take it as `session`; a call without one keeps what it works out only
  for itself, which keeps tests apart. Only `engine.gc_paused`'s count stays global, since the collector it
  pauses is the whole process's.
- **Failures in a job.** A job that fails (anything but `Cancelled`) doesn't stop the app: `run_watch`
  logs the traceback on stderr (once per run for each exception type and stack; a failure to log is
  ignored) and answers as if there were nothing to show, odds without values
  (`overlay.odds(state, None)`) or a search with no options, so the panel isn't left "Calculating..."
  or "Searching...".
- **Failures on the main loop.** Any other error on `run_watch`'s main loop (a bad state that got past
  the parser) is logged the same way and the loop carries on, so the next state
  is still answered.
- **Settled hands only.** Odds are only calculated while the hand is `settled` (`SELECTING_HAND`, or
  no state given). While cards are dealt, a played hand scores or a pack is open, the hand changes
  card by card, so the app only answers `pending` and the panel keeps the last odds greyed.

### Checking for a new release

The app's only network access is the "Check for updates" setting ([panel.md](panel.md#settings), on by
default). While the latest snapshot has it on (`update_check`), `release.UpdateCheck` asks GitHub's API for
the repo's latest release (`release.fetch_latest`: one GET of `/repos/<repo>/releases/latest`, which leaves
out drafts and prereleases, with `User-Agent: Calculatro/<version>` and nothing about the player or their game), in a thread of its own
with a 10 s timeout, so the odds never wait on it. It asks when it first sees the setting on, then every 24 h
while the app runs, or an hour after a check that failed (logged once for each kind of error: it's usually
being offline). Nothing is kept on disk, so each launch of the game asks once.

A release whose tag (`v1.2.3`) is a later version than the app's own (`__version__`, which
`test_versions_match` keeps equal to the mod's) goes on every payload as `update` (`Outbox`), until a state
has the setting off; then it's off that state's first payload. So the gear's dot stays until the player runs
the updated app, which has nothing newer. The tests never reach GitHub: `conftest.py`'s `no_release_check`
makes `fetch_latest` fail, and the check's tests give it a `fetch` of their own.

### Worker processes

The release's Python has the global interpreter lock, so threads can't use a second core. With the
"Cores used" setting ([panel.md](panel.md#settings)) above 1, the calculations run in that many worker
processes instead (`pool.ProcessRunner`), and the app only reads states, gives out tasks and writes the
odds file. With 1, there are no workers and the app is as described above (`pool.InProcessRunner`).

- **Tasks.** Each calculation is a task (`tasks.py`): a value's exact try (`Odds`), its estimate
  (`Approximate`), a whole search (`BestDiscard`) or one of a search's steps, with the limits it's given
  up at. A job's thread
  gives its tasks to the runner (`Runner.submit`) and waits for their results. A task and its result
  cross to a worker pickled, so they hold only what pickles. A card query goes by its text
  (`CardQuery.__reduce__`). A state is sent to a worker once, under a number.
- **How many.** `process.cores_used` turns the setting into a number: Auto is `process.auto_cores`, and
  a number is held to one fewer than the cores in the app's affinity mask (`process.usable_cores`), and to 8.
  Each state resizes the pool (`ProcessRunner.resize`). Workers are started at the first state, which
  the mod writes at the main menu, and take about 0.3 s between them. When the pool shrinks, a busy
  worker ends after its task. With the setting at 1, a new task runs in the app, and the workers still busy
  run the tasks already waiting before they end. The setting is part of neither
  `odds_basis` nor `search_basis`, so changing it keeps what's worked out.
- **A worker** (`pool._serve`) runs one task at a time on its main thread, with its own
  `engine.Session`, caches and `Watchdog` (time limits only). A listener thread reads the app's
  messages, so a cancel reaches a running task. A worker has no log: a failed task sends back its
  traceback (`pool.TaskFailed`, which `Failures` logs once), and what's printed to stderr goes to the
  app, which logs each line once whichever worker says it.
- **Order.** A free worker takes the waiting task that comes first by priority, then by age
  (`tasks.QUICK` and the rest): quick tries, estimates, searches, exact tries. Once the
  quick tries that ran out have taken `Limits.quick_pass` for each worker, estimates go before the quick tries
  still waiting (`tasks.OVERDUE`). A task goes to the worker that
  last ran a task for the same row if that one is free, since its patterns are cached there.
- **A report's values side by side.** With workers, `build_report` gives out every quick try at once,
  estimates each value found slow as workers come free, and starts the exact tries when those are done
  (`_Builder.spread`). A panel of 30 values, 21 of them slow, showed its last approximation after 17.5 s
  on one core, 9.0 s on 2 and 4.9 s on 4 (2026-11-16).
- **A search's choices side by side.** With workers, a search is run in steps by its job's thread
  (`spread.best_discards`). One task lays it out (`search.plan`: the groups, the choices, a discard for
  each and its relabel key). Then each choice's odds are a task (`search.choice_odds`), as many at once
  as there are workers. Keeping the hand goes first, then the others in order of their upper bounds, and
  each is dropped once it can't be the answer any more (`search.Standings`, which the search in one process
  goes by too). The app picks the best as they come in (`search.settle`). The answer is the same as from one
  process, whatever order the choices finish in (`tests/test_spread.py`). `Limits.search` is for the
  whole search, counted from when a worker starts its first task; at the limit, or sooner once the
  choices' pace says it can't finish by then (`search.Pace`, with the workers side by side), the app
  cancels what's left and one task answers from estimates. Each worker keeps an `engine.Reuse` for the search until
  it's over (`Runner.release`), so memory grows with the workers: a choice stopped for memory is tried
  again with one fewer of the search's tasks side by side, and with one left the search is given up for
  memory. On 4 cores the searches that take over 0.1 s take about half as long or less (2026-11-16);
  the quickest gain nothing.
- **Quick work takes a worker from a search.** A new selection doesn't cancel a search. So a quick try
  or an estimate that has waited 50 ms (`pool.PATIENCE`) with every worker on a search's tasks has the
  one that started last stopped. That task waits its turn again: it's pure, so only its time is lost.
- **The hand's sorts are checked once.** Each result says what its worker has found of them
  (`engine.evidence_checked`), and the app tells the others with their next task (`note_evidence`). It's
  also how the app answers `evidence_unchecked` itself.
- **Memory.** The limit is for the app and its workers together (`ProcessRunner.memory_used`, read
  through each worker's process handle). Over it, the watchdog stops only the task of the worker that
  has grown most. A worker that doesn't give the memory back within the grace is ended and replaced,
  which frees it at once. So is one left holding more than a quarter of the limit after a task. An
  exact try stopped for memory beside another of the report's tasks is made once more on its own, and one
  stopped beside another job's task (`crowded`) once more too.
- **Cancelling.** A cancelled task is over for its job at once. Its worker has 2 s to answer
  (`CANCEL_GRACE`) before it's ended and replaced, which also covers a hang inside a calculation. A
  late result is dropped: every task has a number.
- **Failing safe.** A worker that dies fails its task (`pool.WorkerDied`, answered as a failed job is)
  and is replaced. After 3 deaths in a session, or if a worker can't be started, the app logs it once
  and runs everything itself until the game is restarted. Workers the app ends itself don't count.
- **Ending with the app.** A worker exits when its pipe to the app closes, whatever it's doing. The
  workers are also in a Windows job object that ends them when the app's handle to it closes
  (`process.kill_on_close_job`). Either is enough alone (`test_workers_end_when_the_app_is_killed`).
- **Priority.** With `--game-pid` the app puts itself below normal priority (`process.set_low_priority`),
  and its workers inherit that, so the game gets the CPU first.
- **`__main__` does nothing on import.** A spawned worker imports the app's main module again. It must
  never claim the mutex or open the log there.

## Starting and stopping the app

`powershell -ExecutionPolicy Bypass -File scripts\install_mod.ps1` (5.1 or 7) copies `mod/Calculatro` to `%AppData%\Balatro\Mods` (it requires the
Lovely injector DLL next to `Balatro.exe`). It also writes the venv's `pythonw.exe` path to the
installed mod's `launch.txt` (skip with `-NoAutoStart`).

- **Starting.** On its first frame the mod starts `pythonw -m calculatro watch --game-pid <pid>`
  through LuaJIT's FFI (`ShellExecuteW`; `os.execute` would flash a console). Lovely loads a mod from
  a folder of any name without saying which, so `Calculatro.mod_folder` looks in `Mods` for the folder
  whose `lovely.toml` registers `calculatro.core`, skipping any with a `.lovelyignore`. With several
  copies it prefers `Calculatro` and logs a warning. A custom `--mod-dir` isn't supported, since
  `love.filesystem` can't reach it.
- **Restarting.** It starts it again after 5, 15 and 45 seconds with no answer to the latest snapshot,
  counted afresh once it has answered in full (`Calculatro.check_app`). It may also die after answering
  `pending`, or some of the odds, or while searching: then it's started again after 90 seconds with nothing
  new from it, longer than any one value or search takes. That's only while selecting, since until then
  `pending` is its whole answer. A start Windows refuses isn't retried.
- **Stopping.** With `--game-pid` the app exits when the game does (`process.exited`).
- **One instance per state file.** With `--game-pid` the app exits at once if another instance is
  watching the same state file: a `Local\Calculatro-<hash of the path>` mutex
  (`process.instance_name`, `process.claim_instance`). Every `watch` claims its own, so a `--file`
  elsewhere doesn't get in the game's way. One started by hand beside another on the same file says so
  and exits, leaving the odds file to the first, since two writers would clash over it.
- **App log.** With `--game-pid` errors go to `%AppData%\Balatro\calculatro_data\calculatro.log` (`log.open_log`). It's
  kept across restarts, each session starting with a `log.header` line, and over 256 KB at startup
  it moves to `calculatro.log.1`. The home folder is written as `~`, since players post the log
  publicly. A log that can't be opened doesn't stop the app, which runs without it.
- **Mod errors.** Mod errors (`guard`, once each) also go to `calculatro.log`, with the home folder as
  `~` (`Calculatro.log_error`).
- **The pool check.** For each new snapshot while selecting, `Calculatro.check_unseen` compares `unseen`
  with View Deck's rule (of `G.playing_cards`, those in the deck or marked `wheel_flipped`), and a hand card that's face down without
  the mark, as a Tarot can leave one. A mismatch is
  logged once a session, as counts only, since players post the log. It's there because the tests only know
  the game through its mock. Look for `the unseen pool doesn't match` after trying a change in game.

By hand, `uv run calculatro watch` does the same, printing its errors rather than
logging them (`--file` overrides the state file path). What to calculate is set in game, with the
panel's target editor.

## Debugging a state

`uv run calculatro odds [FILE]` reads a state file once (the game's by default) and
prints the state, the odds of what it tracks and, with `--search ROW` or if the state asks for one, the
best discard, worked out with the same limits as in game (`__main__.print_odds`, formatted by `text.py`).
It works in one process, whatever the state's "Cores used" setting, or in N worker processes with `--cores N`.
It writes no odds file, so it runs beside the game's app. A player's `state.json` from a bug report
(the template asks for it) reproduces their panel this way.

## Releases

`powershell -ExecutionPolicy Bypass -File scripts\build_release.ps1` (5.1 or 7) builds
`dist\Calculatro-<version>-windows.zip` for players (not `Calculatro-<version>.zip`, the name of the
"Source code" zip GitHub adds to every release): the mod plus a pinned, hash-checked embeddable
Python (`$PythonVersion`/`$PythonSha256`) with the `calculatro` package in the mod's `python` folder,
which the mod runs when there's no `launch.txt` (`Calculatro.launch_command`). The zip's `lovely.toml`
has `dump_lua = false`; the repository's keeps `true`, for development.

Dependabot can't see the bundled Python's version in the build script, so `.github/workflows/python-release.yml`
runs `scripts/check_python_release.py` every Monday: if python.org has a newer release of the same minor version
(3.15.x), it opens an issue, "Bundle Python <version>", with the lines to paste, or updates the one already open.
It also fails if the pinned SHA-256 isn't python.org's. A new minor version isn't reported. Run the script by
hand to check before a release.

`.github/workflows/fuzz.yml` runs `tests/test_fuzz.py` every Wednesday on 10000 seeds from a random
`--fuzz-base` (a million or more, printed at the top of the run), so the fuzz tests cover new states without
slowing pull requests. If a seed fails, it opens a "Fuzz tests failed" issue with the command to run each failing
seed again, or comments on the one already open; so does a run that takes too long. Run it by hand to choose the base or the number of seeds.
A second job there checks the exact results of the slowest performance scenarios (`pytest -m slow`), which CI leaves
out, and opens a "Slow scenarios failed" issue if one is wrong or they take too long. The time limits are on the
test steps, below the jobs' own, since a step that times out fails and can be reported.

The versions in `pyproject.toml`, `lovely.toml`, `Calculatro.json` and `calculatro/__init__.py` must
match (and `-Tag`, if given). Each is read by a different program (packaging, Lovely, Steamodded's mod list,
the app), so there's no one file for them; `uv run python scripts/bump_version.py <version>` sets all four
and runs `uv lock` (`tests/test_bump_version.py`). Pushing a `v*` tag runs `.github/workflows/release.yml`: lint, type check, tests, build, and a draft
GitHub release with the zip, its notes starting with the zip's SHA-256. The release is made in a job of its own, the
only one that can write to the repository. Before it, the `attest` job signs a public record of the zip's build provenance
(its hash, the workflow and the commit), which `gh attestation verify` checks a download against
([SECURITY.md](../SECURITY.md#checking-a-download)). Running the workflow by hand (`workflow_dispatch`) is a dry run: the same checks and
build without the tag check, the zip kept as the run's artifact and nothing released, though it gets a record too, naming the branch. CI doesn't run the build
script otherwise, so run it by hand, or the dry run, before pushing the tag. The workflows pin their actions by
commit SHA, with the version in a comment, and Dependabot updates both.

## The contract between the halves

### Schemas

`SCHEMA` in `state.py` must match `schema` in `core.lua`, and `overlay.SCHEMA` must match
`odds_schema`; bump both sides when changing either JSON shape.

A snapshot of another schema (the previous version's file at startup, or a mod not reinstalled after
an update) raises `state.SchemaMismatch`, which `FileStateSource.poll` skips with one message on
stderr until the file changes, rather than stopping the app. So does one of the right schema that
can't be decoded (invalid UTF-8, not JSON, a number of thousands of digits) or whose fields have the wrong shapes
(`state.MalformedState`, from `FileStateSource.read` or `GameState.from_json`). Only shapes are
checked, not ranges, and of the scalars only those that must be text and the cards' ranks (whole numbers, or
none), since the encoder can write the game's numbers as floats or `null`. The message isn't repeated while the same error recurs.

The mod ignores an odds file of another schema. If it answers one of this session's snapshots (an app of
another version), the mod reports it once to the Lovely console and `calculatro.log`. One that doesn't
may be the last session's file, which the app replaces once it answers, so it's ignored silently.

### Shapes

- The odds file never contains `null` (the Lua decoder doesn't support it).
- The odds file (`odds_schema` 11) answers a snapshot with `{id, pending: true}`, then with its odds as
  they're found: `partial: true` until the last (an approximation still being refined counts as to
  come). Each row is `{key, keep, discard, trend}`, card rows without `keep`. A value that isn't exact
  odds has a mark beside it, `keep_mark` or `discard_mark` (`overlay.mark`): `{state: "pending"}` with
  no value for one still to come; for an approximation, `{state: "refining", how, low, high}` (the
  range, as percents), or `state: "final"` with its `limit` once the exact odds are given up on, with
  the value in whole percents (`overlay.approximate`). From `how: "bounds"` they're certain ("80%+", or
  "<6%" below 1%); from `how: "sample"` (deals of the face-down cards) or `"draws"` (final hands), an
  estimate whose range is only likely, they're rounded ("84%",
  never "0%" or "100%": "<1%", ">99%"). Or `{state: "final", limit: "time"}` (or `"memory"`) with the value `"?"` for one given
  up on with no approximation. A row has no such value (nothing selected) when it has neither.
  `trend` is there only when the comparison is certain: both values exact, or their ranges certain
  and not overlapping (never from an estimate). A search's answer (`search`) has its `options` and the
  best one's `odds` (`overlay.percent`, so `"0%"` only when nothing can make it). One given up on that answered from estimates has
  its options and a `mark` like an approximation's, `{state: "final", how, low, high, limit}`, the
  range being the best option's likely odds (`overlay.search`); one that couldn't is answered with
  `options: []` and a `mark` without a `how`.
- Any payload may carry `update`, a newer release's version (`"1.2.3"`), while the snapshot it answers has
  "Check for updates" on ([Checking for a new release](#checking-for-a-new-release)). The mod keeps the last
  payload's (`Calculatro.newer_release`), and shows only a version of three numbers, and only while the
  setting is on (`Calculatro.release_update`).
- The snapshot also sends `select_limit`, the most cards a discard may have
  (`G.hand.config.highlighted_limit`, or if lower Steamodded's `discard_limit`, or its `play_limit` with no
  discards left, from `G.GAME.starting_params`) and the latest `search`
  request; the odds file's `search` answers it ([panel.md](panel.md#best-discard-button)).
- Every snapshot, in a run or not, sends `memory_gb`, the "Memory limit" setting as the panel shows it
  (`Calculatro.memory_gb`: already no more than half the computer's memory). Anything but a whole
  number above 0 parses as `None`, the default. And `cores`, the "Cores used" setting the same way
  (`Calculatro.cores`): 0 for Auto, which is also what anything but a whole number above 0 parses as.
  And `update_check`, the "Check for updates" setting: only `true` turns it on. Neither `cores` nor
  `update_check` changes the odds, so neither is part of `search_basis` or `odds_basis`.
- Empty Lua tables can arrive as `{}` rather than `[]`; the encoder tags arrays with an `ARRAY`
  metatable, and `state._cards` also handles it.
- Card fields mirror Balatro internals: `rank_id` 2..14 (Ace=14), `enhancement` is the center key
  (`m_stone`, `m_wild`, `c_base`, ...). A card that hides its rank or suit is sent without it (`observe.hides`): a
  Stone, or with Steamodded another mod's enhancement, edition or seal with `no_rank` or `no_suit`, or a
  card whose front isn't drawn (`front_hidden`).
- `observations` (whatever the "Face-down hints" setting, which is only the hint's; `[]` under The
  Mark with the `flipped_cards` modifier, or while an unseen card is another mod's whose place in a sort
  isn't known) is every sort of the hand
  seen this round, in the order recorded, where a mode may repeat (a draw re-sorts the hand, but an
  earlier sort is still true of the cards in it), less those `observe.lua`'s `prune` drops as saying
  nothing more, from `Calculatro.export_observations`: each card an `id` and one of
  a face-up card's printed `rank_id` and `suit`, `"stone": true`, `"hand": i` for a card face down
  at that hand index, or `"discarded": true` for one since discarded face down (still in the discard
  pile with `wheel_flipped`), with `"marked": true` if The Mark drew it as a face card (as on the
  pile's `{hidden: true}` cards). A card in several sorts has the same id. `GameState.from_json` checks them
  more than other fields (`state._observations`: ids, kinds, ranks, suits and hand indices must agree,
  and there can't be more discarded ones, marked or not, than the discard pile's `{hidden: true}` cards
  marked alike; but a rank or suit the game doesn't have, from another mod, only drops all the
  observations, since where the sort puts it isn't known) and
  renumbers the ids by first appearance into `GameState.observations` and `observed`, and gives each
  face-down hand card in them its id (`Card.latent`). The odds use them
  ([probability-model.md](probability-model.md#face-down-cards-in-the-hands-sorts)), so they're part of
  `search_basis`; `odds_basis` takes them by id, so a drag keeps the finished rows. None are sent
  under The Mark (not disabled) with the challenges' `flipped_cards` modifier, which the odds' Mark
  model doesn't allow for.

### Information hiding

Information hiding is deliberate. Don't add anything to the export that reveals information a player
couldn't see.

- The undrawn deck and the face-down cards, in hand or discarded (the game doesn't reveal a discarded
  face-down card up; View Deck still counts it as unplayed), go out together as one **sorted
  multiset**, `unseen` (`unseen_pool`). So neither draw order nor which cards are face down or were
  discarded face down leaks, not even by comparing snapshots as a card is drawn face down.
- The jokers are sorted too (Amber Acorn shuffles them face down).
- The face-down hint ([panel.md](panel.md#face-down-hint)) isn't exported, but keeps to the same rule. It
  works from `unseen_pool` and the observations (`observe.lua`), never a face-down card's own values, and
  trusts the hand's order because of public events (draws, Sort presses, drags, consumables), never by
  checking it against the true order.
- The observations are exported as the player saw them: face-up cards' printed values, Stones, and where
  the face-down cards were, which are referred to by hand index only, or once discarded face down as
  `discarded`, without saying which of the discard pile's face-down cards it is. Their ids are numbered by first
  appearance, so they say only which card in one sort is which in another, as the player saw them
  move, and each sort is one the player saw, at a time that's public. `test_which_cards_are_face_down_changes_nothing_sent` (`tests/test_observations.py`) swaps which
  unseen cards are face down and compares every snapshot, frame by frame.
- Face-down cards in hand and in the discard pile are exported as `{hidden: true}`, with `marked: true`
  if The Mark drew it face down as a face card (Pareidolia not held then) and it hasn't been turned up since, as a
  Tarot that changes it does ([blinds.md](blinds.md#face-down-cards-blindstay_flipped)):
  that goes by when it was drawn and turned up, which the player saw, never by what it is. The game turns every
  card in the discard pile over, so `facing` says nothing there: a card discarded face down is one with
  `ability.wheel_flipped`, as in View Deck, and the rest count as seen and are exported as they are.
  The deck's size is
  `len(unseen)` less their number (`GameState.deck_size`, `hidden`, `discarded_hidden`), and the marked
  ones, discarded or not, count as face cards (`GameState.marked`).
- The engine draws kept face-down cards from `unseen` like the new cards, except that the marked ones are
  known to be face cards, so they're drawn from the unseen face cards (`engine.counting._mark_split`).
