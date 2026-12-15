# Code review (2026-11-12)

A read-through of the whole project at `d993a13`: the app (`calculatro/`), the mod (`mod/Calculatro/`),
the tests, the scripts, CI and the docs. `editor.lua`, `widgets.lua` and `anim.lua` were only skimmed,
and the tests were read for structure, not line by line.

Nothing here was reproduced. Each item says how sure it is:

- **seen**: the code is as described; whether it matters is for you to judge.
- **guess**: a suspicion from reading, which may turn out to be nothing.
- **carried**: from the review of 2026-11-02, and still as it was in the code.

Severity is **[high]**, **[med]** or **[low]**. Line numbers are as of this commit.

Each item has a label, a letter for its section and a number: **B** bugs, **R** app robustness, **M** mod,
**P** performance, **A** architecture, **T** tests, **C** tooling and CI, **D** docs, **I** ideas, **G** the
GitHub repo before the public release (added 2026-12-11, with C7 to C10 and I11 to I14).

## Recommended order

Ten steps, each a batch that fits in one or two changes. The order puts what's cheap and certain first, then
what makes the later steps safer, and leaves the large refactors and the performance work until tests cover
them. Within a step, the items are in the order to take them. Every item is in exactly one step.

1. **Docs that are wrong today.** D1, D2, D5, D9, D10, D3, D11.
   - No code changes and no risk, and D1 and D2 mislead anyone reading the code now. D3 takes longest: each
     dead hash has to be matched to a commit by its message.
2. **Tooling.** C2, C3, C4, C1.
   - Small script and workflow edits. C1 comes last so it tests the build script with C2 and C3 already in
     it. All four should be done before the first public release.
3. **Test layout.** T1 (which covers T2), T10, T6, C5, then C6.
   - Every later step adds tests, so the fixtures should be in `conftest.py` first. C6 (`pytest-xdist`) comes
     after T1 and T6: shared helpers and timing-dependent tests are what break under parallel runs. A faster
     suite then pays back on every step after this one.
4. **Small, certain fixes, each with its test.** B1, B2, T7, B9, B10, B11, R1, R2, R3, B8, M2.
   - All are seen in the code, need no design, and touch a few lines. T7 goes with B1 and B2, whose tests it
     lists.
5. **Settle the guesses.** B3, B12, M4, P8, P3, P4, P7, B6.
   - Reproduce or time each before changing anything, and delete the ones that come to nothing. B3 and B12
     could be real bugs, so they go first. P3, P4, P7 and P8 need only a profiler and a benchmark run; fix
     the ones that show up here, while the measurements are fresh. Save a benchmark baseline before starting.
6. **A safety net for the refactors.** T4, T3, T5, T8, T9.
   - T4 is the test A3 asks for, and T3 is what would catch a mistake in step 8. T9's scenarios give the
     performance work in step 9 something to measure.
7. **Small cleanups.** A9 (the decision only), P13, A6, A4 with P6, P5, P9, A8.
   - Decide A9 first: without the terminal output, P13 goes away and A1 gets smaller. A6 bumps the state
     schema, so do it together with anything else that changes the snapshot. A4 and P6 are one change.
8. **Refactors.** A3, A5, A2, A1, A7, then B13.
   - Behaviour shouldn't change, which steps 3 and 6 let the tests show. A3 and A5 first, since they decide
     where A2's lines are cut. B13 (a hung app) is easier to add once A1 has split the loop up.
9. **Performance.** P10, P11, P12, then P1, which settles B4, B5 and P2.
   - Parallelism (P1) is the largest item in the file and changes how jobs, limits and memory are handled,
     so it wants the split-up loop from step 8. Look at B4, B5 and P2 again only after it: a search in its
     own process may remove all three.
10. **What the player sees, and the README.** M1, B7 with I1, then D6, D7, D8.
    - The README goes last so it describes the panel as it ends up. M1 and M3 need trying in game.

The remaining ideas (I2 to I10) come after all of this, in whatever order suits. I10 (`calculatro odds FILE`)
is worth pulling forward if bug reports start arriving, and I2 if step 9 leaves slow reports as they are.

**Before 1.0.0** (a pre-release check of 2026-12-11): G1, G2 with C7, G3, G4, then C8, C9, G5, G6 and C10.
G1 and G2 matter most: the merge rules don't hold today, and the release workflow has never run. G3 removes
this file, so move whatever is still open here into issues first. I11 to I14 are for after the launch.

## Before 1.0.0

Repo settings and public-facing files, checked with `gh api` on 2026-12-11.

- [x] **G1** **[high] (seen)** The `main` ruleset ("Merge Tests") is bypassed on every merge
  - It requires one approving review from a code owner, and `CODEOWNERS` names only the maintainer, who can't
    approve their own pull requests. So every merge goes through the "always" bypass, which also skips the
    required `lint` and `test` checks and allows direct pushes to `main`.
  - Set required approvals to 0 (outside pull requests still need the maintainer to merge them), keep the
    required checks, and remove the bypass or change it to "pull request" mode.
  - Allow one merge method (squash, say; merge, squash and rebase are all on), and turn on "Automatically
    delete head branches".
  - Done (2026-12-11): 0 approvals, no code owner review (it would still have needed the maintainer's own
    approval), `lint` and `test` still required. The maintainer's bypass is in "pull request" mode, so every
    change goes through a pull request, the maintainer's too, and only the maintainer can merge one before its
    checks pass. Squash is the only merge method, in the repo's settings and in the ruleset. Head branches
    are deleted after a merge.
- [ ] **G2** **[high] (seen)** The release workflow has never run
  - No tags or releases yet, so `release.yml` first runs on release day. Bump `0.1.0` to `1.0.0` in
    `pyproject.toml`, `lovely.toml`, `Calculatro.json` and `calculatro/__init__.py` (`test_versions_match`
    checks they agree; the build checks the tag), and dry-run the workflow first: push a throwaway tag to a
    fork, or use C7.
  - Dry run done (2026-12-11): a throwaway `v0.1.0` tag on `204ae93` ran the workflow (8 min, every step
    passed) and made a draft with `Calculatro-0.1.0-windows.zip` (12.3 MB): the mod, the bundled Python, the
    app with `engine/`, `dump_lua = false`, no `__pycache__` or `launch.txt`, and the downloaded copy's
    `python.exe -m calculatro --version` printed `calculatro 0.1.0`. The draft and the tag were then deleted.
    The generated notes list every pull request, Dependabot's included, and a "New Contributors" line for the
    maintainer, so write 1.0.0's by hand (I13). Left for release day: the bump to `1.0.0`, then the real tag.
- [ ] **G3** **[med] (seen)** This file is tracked in a public repo
  - Move what's still open (I2 to I9, I11 to I14, anything else not done) into GitHub issues, labelled
    `enhancement` or `good first issue`, and delete `TODO.md`.
- [x] **G4** **[med] (seen)** No security policy
  - No `SECURITY.md`, and private vulnerability reporting is off. The mod starts a local process and reads files
    from `%AppData%`. Turn on private reporting and add a short `SECURITY.md` saying how to report.
  - Done (2026-12-11): `SECURITY.md` (latest release only, report through a private advisory, what counts) and
    private vulnerability reporting turned on.
- [x] **G5** **[low] (seen)** Release tags and releases can be changed
  - Add a tag ruleset for `refs/tags/v*` and turn on immutable releases, so a published release can't be
    re-tagged or edited.
  - Done (2026-12-11): immutable releases were already on, so a published release's tag and zip can't change.
    The tag ruleset was skipped on purpose: it would only cover a tag before its release is published (the
    workflow makes a draft), which is when a bad tag needs deleting and pushing again.
- [x] **G6** **[low] (seen)** The repo page and issue templates
  - No topics or homepage: add `balatro`, `balatro-mod`, `lovely`, `probability`, and a social preview image.
  - `blank_issues_enabled: true` in `.github/ISSUE_TEMPLATE/config.yml`: set it to `false`, so every report
    goes through the bug template and arrives with the state and odds files.
  - Done (2026-12-11): the four topics added, and blank issues turned off (#10). The social preview image was
    already set. The homepage is left empty, since there's no site apart from the repo (revisit with I12).

## Bugs and correctness

- [x] **B1** **[low-med] (carried)** A search reply with an out-of-range index breaks the panel until the hand changes (`search.lua:35-42`)
  - `is_selected` does `chosen[cards[i + 1]] = true`, which raises "table index is nil" for an index past the hand. `Calculatro.select` already guards with `if card`.
  - The app never sends one today. Drop options with indices outside `0..#hand-1` in `receive_search`.
  - Done: `valid_options` drops any option with an index that isn't a whole number in the hand, both on
    arrival and when comparing later payloads. A reply left with none is ignored, not taken as given up on.
    Tested in `test_search_options_outside_the_hand_dropped`.
- [x] **B2** **[low] (seen)** The mod ignores an odds file of another schema without saying so (`files.lua:163`)
  - After a partial update (new mod, old app, or the reverse) the panel says "Waiting for app" then "App didn't start", and nothing is logged on the mod's side. `report()` it once, as the app does for a state schema it can't read.
  - Done: `receive_odds` reports it once when the file answers one of this session's snapshots. Another
    session's file is still ignored silently, since it's usually the last session's, left until the app
    answers. Tested in `test_odds_of_another_schema_are_reported_once`.
- [x] **B3** **[low] (guess)** `probability` and `count_probability` clamp the draws differently under The Mark (`engine.py:109`, `engine.py:2183`)
  - `probability` clamps to `len(pool)`, `count_probability` to `len(pool) - marked + marked_kept`. In `_mark_split`, `comb(n - marked, d)` is 0 when `d > n - marked`, which would be a division by zero.
  - `_discard` seems to keep the draws within range for real states, so this may be unreachable. DNA's `added_hidden` with The Mark is the case to check.
  - Unreachable (2026-11-13): a fuzz of about 39k random Mark states (marked and unmarked face-down cards in
    hand and discarded, Pareidolia, DNA with 0 to 3 copies, every discard of up to 3 cards) gave no error. Only
    DNA's 2+ copies of a face-down card overflow in `_discard`, and the exact path branches on that card first.
    Nor would it divide by zero: past the bound `_mark_split`'s range of `k` is empty, so the odds came out 0.
  - Done: both clamp with `_drawable` (also bounded by `len(pool)`, as `marked_kept` exceeds `marked` for
    DNA's unresolved copies). Tested in `test_mark_draws_past_the_pool_are_clamped_alike`.
- [x] **B4** **[low] (guess)** A value can be given up on for memory another job used (`worker.py:111-114`, `report.py:273`)
  - The watchdog stops every running attempt when the process is over the limit. An odds value in its exact pass that was stopped because a best-discard search filled the memory is stored as `TooSlow(MEMORY)` until `odds_basis` changes.
  - Possible fix: retry a value stopped for memory once, after the other job has ended.
  - Settled with worker processes (2026-11-16, P1): the watchdog stops only the largest worker's task, and an exact try stopped for memory beside others is made once more on its own (`_Builder.spread`). With "Cores used" at 1 (Auto on fewer than 8 cores) it's as before.
  - Done (2026-12-11): the watchdog marks an attempt it stops for memory while others are running, in the app or any worker, `crowded` (`TooSlow.crowded`, which equality ignores; a worker's task gets it from its `_Entry`). A value's exact try stopped so is made once more, on one core (`_Builder.attempt`) and with workers (`spread`), where before only the report's own tasks counted as beside it, not a search's. At most once per value. Tested in `test_a_value_stopped_for_memory_beside_another_jobs_task_is_tried_once_more` and `test_watchdog_marks_an_attempt_stopped_for_memory_with_others_running_as_crowded`.
- [x] **B5** **[low] (guess)** Time limits are wall-clock, but the odds job and a search share one interpreter lock (`worker.py`, `__main__.py:366`)
  - With a search running, a value's quick try (0.25 s) gets about half the work done, so which values show as slow depends on what else is running. The same goes for the 30 s limits.
  - See P1: a search in its own process would fix both.
  - Settled with worker processes (2026-11-16, P1): each task has a process to itself, and its limit starts when a worker starts it. With "Cores used" at 1 it's as before.
  - Accepted on one core (2026-12-11): the fix there would be deadlines in each thread's CPU time (Windows' `GetThreadTimes`), too much for a low-severity effect, or one worker process for 1 core, which would make a search and the odds wait for each other. Documented in [architecture.md](docs/architecture.md#the-app) ("Deadlines are wall-clock"); goes in the README's known limitations (D8).
- [x] **B6** **[low] (guess)** With many slow rows, the first approximation may be late (`report.py:281-290`)
  - Every value gets its quick try (0.25 s each) before any estimate is made. A full panel has up to 36 values, so in the worst case that's about 9 s of "Calculating..." before the first asterisked value.
  - `unchecked` only shortens this for the hand's sorts. Consider estimating a value straight after its quick try fails, or a budget for the whole quick pass.
  - Real (2026-11-13): The House after its first discard, sorted by rank before and after (`HOUSE_EARLIER`), with
    one card selected, 8 hands, "Any target" and 6 card queries: 30 values, 21 of them slow. The first
    approximation came after 8.1 s. Quick tries keep to their 0.25 s, so it was only the pass's order.
  - Done: a budget, `Limits.quick_pass` (1 s), on the quick tries that ran out. Once it's spent, the quick pass
    estimates the values it has found slow, and then each one straight after its try. First approximation
    there: 1.8 s. The others are unchanged: no slow values, or `unchecked` skipping the tries. Tested in
    `test_slow_values_estimated_during_the_quick_pass_once_it_has_taken_long_enough`. Tried in game (2026-11-13):
    the approximations fill in much sooner.
  - Still slow: the last approximation. Estimates run one at a time, 0.4 to 0.8 s each, so that panel has all of
    them after 18 s, and The House's first hand sorted both ways (30 values) after 15 s. See I2.
- [x] **B7** **[low] (seen)** When every choice ties, a best-discard search returns every discard (`search.py:187`, `search.py:236`)
  - For a target that can't be made (0% whatever is thrown away), the options are every distinct discard: over 200 for 8 cards, about 1000 for 11. The panel then shows "1/219".
  - "Keep hand" is first, since options are ordered by size. Consider returning only that when the best odds equal Keep's, or capping the list.
  - Done (2026-12-11): keeping the hand wins every tie (`search._keep_if_tied`, in the exact searches and the
    spread one's `settle`), so a target nothing can make, or one the hand already holds, answers "Keep hand"
    alone. From estimates, a discard has to be clearly better: its likely lower bound above keeping's likely
    upper bound, and keeping is never dropped while it overlaps (`estimated_best`). 21 benchmark scenarios
    went from dozens of options to "Keep hand", each at the same odds. Tested in
    `test_a_target_no_discard_can_make_only_keeps_the_hand`, `test_discards_tied_with_keeping_the_hand_only_keep_it`,
    `test_a_search_given_up_keeps_the_hand_unless_a_discard_is_clearly_better` and
    `test_a_search_given_up_compares_every_discard_with_keeping_the_hand`; the brute-force oracle has the same rule.
- [x] **B8** **[low] (seen)** The hint over a face-down card isn't refreshed when the rules change (`hint.lua:271`)
  - Its key is the observations and the piles' sizes. Selling Pareidolia, or Chicot or Luchador disabling The Mark, changes `only_face_cards()` but not the key, so the box stays as it was until another card is hovered.
  - Not a bug as written: disabling The Mark turns the hand's face-down cards up, and selling Pareidolia
    doesn't change what the cards already drawn can be. Trying it in game found the real one: the hint and
    the odds both took every face-down card under The Mark to be a face card by the rules *now*, so after
    selling Pareidolia every hint was empty, and the odds were wrong (gaining it via Judgement too).
  - Done: the mod notes whether The Mark drew each face-down card as a face card when it was drawn, and
    exports it (`marked`, schema 16). The engine counts only those as face cards, and the posterior weighs
    each deal by how many ways the marked cards in no sort can still be face cards. Tested in `test_hint`,
    `test_state`, `test_observations`, `test_engine`, `test_search`, and against the oracle in
    `test_posterior` (`test_pareidolia_sold_under_the_mark*`).
- [x] **B9** **[low] (seen)** Snapshot numbers aren't coerced (`state.py:312-328`)
  - `select_limit` of `null` becomes `None` and fails in `min()` in the search. A float `hand_size` would fail in `comb`. The mod writes neither today, and `run_watch` logs and carries on, but every state would fail the same way.
  - `int()` the numeric fields in `_parse`, falling back to the default.
  - Done: `_number` truncates a float and takes the default for anything but a finite number (`null`, `true`,
    text, NaN). Tested in `test_snapshot_numbers_made_whole`.
- [x] **B10** **[low] (seen)** `tracked()` compares a query's raw text with the stripped text of those already parsed (`__main__.py:132`)
  - `"queen"` and `"queen "` both get rows. The builder never sends padded text.
  - Done: compares the parsed query's text. Covered in `test_tracked_skips_unknown_repeated_and_overflowing`.
- [x] **B11** **[low] (seen)** A payload can carry `"id": null` (`overlay.py:74`, `overlay.py:142`)
  - Only for a hand-written state file without an `id`, but it breaks the "no `null` in the odds file" rule. Leave the key out.
  - Done: `overlay._header` leaves it out. Tested in `test_payload_of_a_snapshot_without_an_id_has_no_id`.
- [x] **B12** **[low] (guess)** The file thread may outlive a restart of the game's Lua state (`worker.lua`)
  - If Balatro restarts through `love.event.quit('restart')`, the old thread may keep running on the same named channels, beside the new one: two writers of the same `.tmp` file, and results read by either. Check what LÖVE does with threads on restart.
  - Real (2026-11-13): vanilla Balatro never restarts, but Steamodded does (`SMODS.restart_game` after its mods
    are changed, its crash handler, its preflight). Before restarting, it sends "kill" to the game's own
    threads, so LÖVE evidently leaves them running. Not reproduced in game.
  - Done: each start numbers its thread in the `calculatro_file_thread` channel and names the thread's channels
    by that number. An older thread ends once it sees the number change. Tested in
    `test_thread_from_before_a_restart_ends`.
- [x] **B13** **[low] (guess)** Nothing recovers from an app that hangs without exiting
  - The mod starts it again, but the new one finds the mutex held and exits. A heartbeat in the odds file, or the mod ending a silent app's process, would cover it. No hang is known.
  - Deferred (2026-11-16) until a hang is seen: a heartbeat means a schema bump and the app writing to disk all
    the time for every player, against a failure nobody has had since the cancel tests (T5) and A1's split.

## App robustness (Python)

- [x] **R1** **[low] (carried)** Every `OSError` from `overlay.write` is reported as "something else has it open; retrying" and retried every 0.5 s for good (`overlay.py:183-197`, `__main__.py:329`)
  - Tell `PermissionError` from the rest, and stop retrying what won't go away (a missing folder, a full disk).
  - Done: `write` returns False only for a `PermissionError` and raises any other `OSError`. `run_watch`
    logs the error itself, and retries it every `RETRY_ERROR` (10 s) rather than never, since a full disk
    can be cleared. A newer payload is still tried at once. Each new problem is logged once. Tested in
    `test_write_fails_softly_only_for_a_lock` and `test_watch_reports_other_write_errors_and_retries_them_slowly`.
- [x] **R2** **[low] (carried)** `FileStateSource.poll` stats the file before reading it (`source.py:71-93`)
  - A file replaced in between is delivered under the older key, then again on the next poll. The cost is one restarted job. Stat again after reading, or deduplicate on the snapshot's `id`.
  - Done: the path's stat is still the cheap check for "unchanged", but the key recorded is the open handle's
    (`os.fstat`), so it's always that of the bytes read. Tested in
    `test_poll_keys_a_file_replaced_after_its_stat_by_what_was_read`.
- [x] **R3** **[low] (seen)** `engine._ignored` grows without limit (`engine.py:1208`)
  - One entry per set of observations no deal fits. Small, but the other caches beside it are bounded.
  - Done: an LRU of the latest 16 (`_IGNORED_KEPT`), like `_usable`. One forgotten is only logged a second
    time. Tested in `test_evidence_set_aside_is_remembered_only_for_the_latest`.

## Mod (Lua)

- [x] **M1** **[low] (carried)** The editor and the settings page close whenever the panel is hidden for a moment (`panel.lua:202`)
  - The pause menu, Run Info and View Deck all set `G.OVERLAY_MENU`. Looking at the deck while building a card query loses the query. Keep the state until the blind ends.
  - It also closed while a played hand was scored (`HAND_PLAYED`).
  - Done (2026-11-17): they close when `G.GAME.round` or `G.GAME` changes (the next blind, a new run), not when
    the panel is hidden. Hiding it with the hotkey still closes them, as `test_settings_close_with_the_panel`
    expects. Tested in `test_editor_stays_open_while_the_panel_is_hidden_in_the_blind`,
    `test_editor_closes_once_its_blind_is_over` and `test_hotkey_closes_the_editor`. Tried in game (2026-11-17).
- [x] **M2** **[low] (seen)** The builder's counts stop at 8 (`builder.lua:45-50`)
  - Hands of 10 or 11 cards are reachable (Juggler, Troubadour, Turtle Bean). Take the largest count from the hand size, or raise it.
  - Done: counts go up to `largest_count`, the hand size or the cards held if more (DNA), and never below 8 so
    a smaller hand for a while (The Manacle) doesn't stop the player building for the next. A count out of
    range after the hand shrinks comes back into it on the next step. The count cells are as wide as the rank
    chips, to fit "10". Tested in `test_builder_counts_go_up_to_the_hand_size`.
- [x] **M4** **[low] (seen)** The hint's search runs on the game's thread, up to 20000 steps in one frame (`hint.lua:23`)
  - Worth timing in LuaJIT for the worst hand (eight face-down cards sorted both ways). If it's more than a few milliseconds, spread it over frames.
  - Measured (2026-11-13), in `lupa`'s LuaJIT: at most about 6 ms, so the frame was fine. The search wasn't: it
    reached its limit on most hovers of eight face-down cards sorted both ways, and on The House's hands then
    listed more than twice the cards possible (every one unseen for some). With no limit it took up to 6 s.
  - Done: the search deals the card with the fewest values left next, narrowing the others' values as it goes,
    and checks the cards left can still each get a different pool card. The limit is now 10000 steps: on The
    House's hands 3% of hovers reach it (3% of the values listed couldn't be), the median takes 4 ms and the
    slowest about 30 ms; with twelve face-down cards, up to about 60 ms. Spreading it over frames was left out.
    Tested in `test_a_whole_hand_face_down_sorted_both_ways_is_exact`.

## Performance

- [x] **P1** **[med] (carried)** Consider parallelism
  - Rows, "Any target", `_union_by_suit`'s terms and a search's choices are independent, but everything runs on one thread. A persistent process pool, or at least the search in its own process, would also make the time limits mean the same thing whatever else is running.
  - Planned (2026-11-16) in [docs/plans/parallelism.md](docs/plans/parallelism.md).
  - Done (2026-11-16), phases 0 to 3: the "Cores used" setting, worker processes (`pool.py`), a report's values and a search's choices side by side. See [architecture.md](docs/architecture.md#worker-processes) and the plan's "Results". Phase 4 (inside one value) is deferred. Checked in game: no stutter under `start /affinity 3`.
- [x] **P2** **[med] (carried)** "Any target" best-discard on 10 or 11 cards when the best odds are below 1 (`search.py`)
  - See "What's still slow" in `docs/performance/best-discard.md`. It now ends in estimates after 30 s rather than never, but it's still the slowest common case.
  - With 4 cores used (2026-11-16, P1): 11 cards holding no target takes 1.9 s against 4.6 s. Not a quarter, and nothing on a PC where Auto picks 1 core, so this stays open.
  - Closed (2026-12-11): 4.7 s on one core, 1.8 s on 4, 1.1 s on 8, against a 30 s limit, so it's speed, not a bug; Four Fingers + Shortcut on 8 cards, once the same at 2 s, now takes 0.18 s. Still listed in `docs/performance/best-discard.md`'s "What's still slow", now with these numbers.
- [x] **P3** **[low-med] (guess)** Large pattern tuples are hashed again and again as cache keys
  - Measured (2026-11-13): nothing. Profiled the slowest Four Fingers + Shortcut scenarios (wild deck under The
    House, The Mark sorted): `Requirement.__hash__` runs a few hundred times per scenario, 0.0% of the time.
  - `_split_by_suit(patterns)` and `_interchangeable(patterns)` are `@cache`d on the tuple (`engine.py:277`, `291`), and `probability` calls the first every time. `_layout`'s key and `reuse.necessary`'s include it too (`engine.py:355`, `498`), and so does `_merged`'s (`engine.py:2013`).
  - A tuple's hash isn't stored, and `Requirement` is a dataclass, so each lookup hashes every requirement. With Four Fingers and Shortcut a flush-type target has thousands of patterns, and a search or a posterior calls `probability` hundreds of times.
  - Time it first. If it shows, key these by the tuple's identity (the tuples come from `_patterns`' cache, so they're already unique), or wrap them in an object with a stored hash.
- [x] **P4** **[low-med] (guess)** `_evidence_key` builds and hashes `tuple(state.unseen)` on every call (`engine.py:1215`)
  - Measured (2026-11-13): nothing. One or two calls per value in the slowest sorted scenarios.
  - The profile found the cost elsewhere: `_resolver`'s `resolve` made a new `Card` with `dataclasses.replace`
    for every face-down card of every branch (1.25M calls, a fifth of the profile, in The House sorted both
    ways). It now makes each once per resolver: that scenario 16.7 s to 14.2 s, its Pair 5.7 s to 5.1 s, the
    rest unchanged. What's left there is `posterior.summed` and `_holds` (see A4).
  - `usable` is called two or three times for each value (`_windows_for`, `posterior`, `evidence_unchecked`), and `_windows_for` builds its own key the same way. `Card`'s hash isn't stored either. This only runs with face-down cards in the sorts, which are the slow states anyway.
  - Work the key out once per state (a field set in `GameState._parse`, or a small cache by `id(state)`).
- [x] **P5** **[low] (seen)** `GameState.rules` is worked out on every access (`state.py:366`)
  - Measured (2026-11-13): at most 0.5% of a profile (The House sorted both ways, 138k calls). Not worth a change.
  - It's read in `_allowed`, `_evidence_key`, `_rule_classes`, `_final_hands` and elsewhere. `functools.cached_property` doesn't work on a frozen dataclass with these fields as is, so set it in `_parse` or cache `Rules.from_jokers` by the jokers' tuple.
- [x] **P6** **[low] (seen)** `_can_miss` tests each draw with a slow loop over every pattern (`engine.py:2076-2087`)
  - `_holds_test` (`engine.py:1918`) does the same much faster and is already cached by `_target_test`.
  - Done with A4 (2026-11-14): best-discard searches up to 3× faster with Four Fingers + Shortcut (10 cards,
    Straight: 0.27 s to 0.12 s; 11 cards holding a Full House, "Any target": 0.59 s to 0.27 s), and The House
    sorted both ways, Straight Flush, 14.4 s to 10.4 s. Every result unchanged; nothing slower when old and new
    are timed back to back.
- [x] **P7** **[low] (seen)** Caches that are never emptied count towards the memory limit
  - `hands._patterns`, `_bell_parts`, `_forced_patterns` (one entry per forced class), `engine._memberships`, `_forced_group`, `_split_by_suit`, `_interchangeable` and `posterior.orders` are plain `@cache`. Each set of tracked hands and each set of joker rules adds entries, and "Any target"'s can be large.
  - The watchdog reads the process's private bytes, so what these hold comes out of every calculation's allowance. Measure a long session with the targets changed often, then use `lru_cache` with a size where it matters.
  - Measured (2026-11-13): after every benchmark scenario once (6 sets of rules, every target), the idle process
    holds 367 MB, and 68 MB once the caches are emptied. `_hand_patterns` (6 entries) frees 202 MB, though the
    patterns themselves are about 20 MB: built in the middle of a calculation, they keep the memory its
    temporary objects used from going back to Windows. `_split_by_suit` frees 44 MB, `_memberships` 24 MB.
  - So a size limit on the caches wouldn't help much.
  - Done: `run_watch` empties them (`engine.clear_caches`) when the rule jokers held change, debuffed or not
    (`rule_jokers`), so Crimson Heart moving its debuff doesn't rebuild them every hand. Rebuilding costs up to
    about 0.2 s (Four Fingers + Shortcut). Tested in `test_caches_emptied_when_the_rule_jokers_change`.
- [x] **P8** **[low] (guess)** Building patterns can't be cancelled or timed out (`hands.py:59-65`)
  - `Target.patterns` holds a lock while `_minimal` runs, and neither checks `cancel`. A value's quick try can overrun its 0.25 s, and a cancelled job keeps the lock from the next.
  - Time the worst build (Four Fingers with Shortcut, "Any target" over the flush-type hands). If it's well under 0.25 s, leave it.
  - Measured (2026-11-13), every combination of hands under every set of rules, nothing cached: at most about
    90 ms (Four Fingers + Shortcut: 10 ms for the hands' patterns, 80 ms to combine 7 or 8 of them). Left as is.
  - Cerulean Bell's forced patterns (`hands.forced_patterns`), measured 2026-11-14: at most 7 ms a forced card,
    but `engine._bell_after_draw` built them for every pool card in a row, 120 ms in all with Four Fingers +
    Shortcut on Full House + Straight Flush. It now checks `cancel` between cards; each build is left as is.
- [x] **P9** **[low] (carried)** `_relabelled` turns relabelling off whenever `state.bell` is set, even when `bell_matters(target, rules)` is false (`search.py:387`)
  - Done (2026-11-14): it checks `bell_matters` as `_groups` and the engine do. That only helps targets the
    forced card can't change (Pair to Four of a Kind, and "Any target"'s bounds from those hands), which were
    already quick, so no benchmark scenario moved; every result unchanged. Tested in
    `test_cerulean_bell_relabels_only_where_its_card_can_matter`.
- [x] **P10** **[low] (carried)** `engine.gc_paused` turns the collector off for the whole process while any search or job runs (`engine.py:270`)
  - Measured (2026-11-16), every benchmark scenario with the collector paused and on: on, they took 17% longer
    in all (a median of 10%, up to 30%, for those over 0.5 s), and 19 had a single collection over 50 ms, the
    longest 0.77 s, against `cancel`'s 0.1 s. Paused, nothing piles up: a run leaves at most 457 objects in
    cycles, and 14 slow cases cancelled at three points each left none. Left as is; the docs' figures updated.
  - It was never about the game: the app is its own process. It was added for speed (2026-10-06), then for
    whole jobs so collections don't land between checks of `cancel` (2026-11-14).
- [x] **P11** **[low] (carried)** The panel does avoidable work every frame (`panel.lua:199-220`, `odds.lua:192`)
  - `refresh_panel` builds the model and encodes it twice (`encode(model)`, `layout_key(model)`) before the early return, and `panel_model` calls `builder_for` for every card query.
  - Measured (2026-11-16) in `lupa`'s LuaJIT, 7 target rows and 6 card queries: 100 µs a frame (encode 50,
    `layout_key` 35, `panel_model` 15, of it `builder_for` 10).
  - Done: `layout_key` only after the early return, and `panel_model` keeps whether each query is editable (at
    most 64, by query; `builder_for` depends only on it). Now 51 µs, nearly all the one `encode(model)` that
    tells whether anything changed. Removing that would mean tracking every input of the model, the clock's
    messages included; not worth it.
- [x] **P12** **[low] (carried)** Each changed snapshot is encoded twice, without and with its `id` (`files.lua:89-96`)
  - `sorted_cards` also encodes every unseen card for each snapshot, changed or not (`snapshot.lua:102-109`).
  - Measured (2026-11-16) in `lupa`'s LuaJIT, 8 cards in hand, 44 undrawn, 5 jokers: `snapshot()` 134 µs (113 of
    it `unseen_pool`'s sort), encoding it as much again, 268 µs a snapshot; a changed one encodes once more, about
    130 µs. At 5 a second, about 1.3 ms of CPU a second, less than the panel's 51 µs a frame (P11). Left as is:
    `encode` as the sort key covers every field, where a hand-written key missing one would let ties keep the
    deck's order.
  - Done anyway, for clarity rather than speed: `write_snapshot` encodes the snapshot once and puts the `id` in
    as the first key of that text, so what's written is exactly what was compared.
- [x] **P13** **[low] (seen)** The game-started app formats console text nobody reads (`__main__.py:380`, `143-145`)
  - With `--game-pid`, stdout is the null device, but `summarize`, `format_report` and `format_search` still run for every state. It's cheap. It's also one more reason to decide what the console half is for.
  - Done with A9: `run_watch` formats no text.

## Architecture and cleanup

- [x] **A1** **[med] (seen)** `run_watch` is one 215-line function with about 18 variables shared by its closures (`__main__.py:239-453`)
  - The odds job, the search job, resending and failure logging are each a small state machine. A class for the odds side and one for the search side would make each testable on its own, and the loop a dozen lines.
  - Done (2026-11-15): four classes in `__main__`, each holding its own state: `OddsJobs` (the job, `known`,
    partial payloads), `SearchJobs` (the search asked for, what was given up on, `found`), `Outbox` (the latest
    odds with the search's result on them, resending what the panel didn't get) and `Failures` (each logged
    once). `run_watch`'s loop is now about 20 lines, the rule jokers and the memory limit beside them. They stay
    in `__main__` so the tests' patches (`cli.calculate`, `cli.best_discards`, `cli.RETRY`) still apply, and
    every existing test passed unchanged. New tests drive each class without the loop.
- [x] **A2** **[med] (seen)** `engine.py` is 2276 lines doing four jobs
  - The counting search (`probability` to `_bound`, about 1000 lines), the discard model (`_discard`, `rules_after`, The Hook, Cerulean Bell, card queries), what the hand's sorts say (`usable` to `_split`), and the estimates (`_sampled` to `_holds_test`). They'd split along those lines with few imports between them.
  - Done (2026-11-15): `engine.py` (2427 lines by then) is the package `calculatro/engine/`, each module importing
    only those before it: `counting` (the counting search, with `_holds_test` and `count_probability`, 1230 lines),
    `discarding` (`_discard`, `_finals`, The Hook, Cerulean Bell, the rule classes and the exact odds with every
    face-down card unknown, 430), `evidence` (`Session`, the posterior, windows, and the public `evaluate_discard`
    and `evaluate_cards`, 560) and `sampling` (estimates and `can_miss`, 370). Each definition moved unchanged, by
    a script over the syntax tree. `engine/__init__.py` re-exports what the app uses and holds `clear_caches`
    (it empties the same caches as before), so no app module's imports changed. Not `discard` or `estimate` as
    names: they're local variables everywhere.
  - Tests reaching into internals import the module (`evidence._windows_for`), and monkeypatches go where the name
    is used (`sampling.monotonic`, `evidence.summed`, `discarding.probability`). `pyproject.toml` lists the
    subpackage, and `build_release.ps1` copies subfolders. Every test, 1000 fuzz seeds and `-m perf` pass.
- [x] **A3** **[med] (seen)** The game's rules for a final hand are written twice (`engine.py:1832-1905` and `2019-2035`)
  - `_final_hands` "mirrors `_discard_odds` and what it calls": The Hook, The Mark, DNA, Cerulean Bell and Crimson Heart each have an exact version and a sampled one. A rule added to one and not the other gives estimates that disagree with the exact odds, without failing anything.
  - At least add a test that, for a small state under each boss and with DNA, `_final_hands`' share over many draws agrees with `_evaluate_discard` (T4).
  - Done (2026-11-14), since the game's coming update is likely to add bosses and jokers: `engine._finals` lists the
    ways the final hand can be made, weighted (Crimson Heart's rules, the kept cards The Hook leaves via
    `_hook_taken`, DNA's copies, the marked cards held, Cerulean Bell's forced card kept or random). The exact odds
    (`_discard_odds`, `_card_odds`) and the sampler (`_FinalHands`) both read from it, so a rule about what the
    final hand holds is written once. `_after_hook` and `_card_odds`' own Hook loop are gone. Only how the unseen
    cards are drawn has two versions, counted and sampled (`_drawer`); `test_sampled_model` still catches each of 4
    mutations of the sampler tried.
  - `can_miss` now draws with the same sampler, so it no longer gives up under The Mark or The Hook (only Cerulean
    Bell, for the cost of each forced card's patterns). To keep it as quick, the pool's class keys are kept for the
    last pool seen (`_pool_keys`), since a search draws from one pool for every discard.
  - Every benchmark result unchanged, 2% faster in all; the slowest searches with Four Fingers + Shortcut 13 to 15%
    faster, nothing reliably slower when old and new are timed back to back. 15,000 fuzz seeds pass.
- [x] **A4** **[low] (seen)** Three functions answer "do these cards make one of these patterns" (`_holds` at `engine.py:141`, `holds` inside `_can_miss` at `2076`, `_holds_test` at `1918`)
  - Keep `_holds_test` and build the others on it.
  - Done (2026-11-14): `_holds` and `_can_miss`'s copy are gone; `probability`'s path with nothing to draw and
    `_can_miss` both use `_target_test`'s cached `_holds_test`. Its test, which compared it with `_holds`, now
    checks it against the brute-force port of the game's evaluation (`test_holds_test_matches_brute_force`).
- [x] **A5** **[low] (seen)** The engine keeps state in module globals (`_usable`, `_deals`, `_windows`, `_ignored`, `_gc_searches`; `engine.py:246-248`, `1205-1212`, `1545`)
  - Tests share them between cases, and nothing ties them to a session. An object passed down (as `Reuse` is) would hold them.
  - Done (2026-11-15): an `engine.Session` holds them, with A3's `_last_pool` (now `Session.pool`), each still
    only its latest few, under its own lock. The entry points (`evaluate_*`, `estimate_*`, `can_miss`,
    `posterior`, `usable`, `with_usable_evidence`; `evidence_unchecked` needs one) take it as `session`, and so do
    `build_report`, the searches and `__main__`'s helpers. `run_watch` makes one for its jobs and searches, and
    `calculatro odds` one for its report and search. A call without one keeps what it works out only for itself,
    so tests no longer share it; those that checked the caches now hold their own session. The benchmark shares
    one across runs (`scenarios.SESSION`), as it shared the globals.
  - Kept global: `gc_paused`'s count, since the collector is the whole process's.
- [x] **A6** **[low] (seen)** Dead or unused
  - `cards._has_rank` (`cards.py:57`) is never called.
  - `GameState.played` and `discards_used` are exported, parsed and never read. Drop them from the contract (a schema bump), or note in `docs/architecture.md` what they're kept for.
  - `json.lua:93`: `list(open, close, item)` never uses `open`. (carried)
  - Done (2026-11-14): all three removed, `played` and `discards_used` from the snapshot (state schema 17).
    `snapshot.lua`'s `area_cards` lost its `hide_face_down`, true for every area left. A sweep of both halves
    (every definition's uses, ruff's unused-argument rules, each Lua module's exports and parameters) found
    more: `engine._nothing` was `posterior._none` again (now one `posterior.no_label`); `memory.lua` exported
    `CHOICES` to nobody; and six functions were still copied onto the `Calculatro` table from before the
    modules were split (`OPTIONS`, `layout_key`, `strike_through`, `steady_buttons`, `register_once`,
    `hover_popups`), read only by tests, which now `require` the module.
  - Code only the tests used moved out of the app: `posterior.reference` and `engine._over_branches` are now
    `reference` and `over_branches` in `tests/state_oracle.py`.
  - Kept: `Estimate.samples` is read by the tests and the benchmark; `paths.SETTINGS_FILE` is the mod's
    file, checked against `core.lua`.
- [x] **A7** **[low] (seen)** `report.build_report`'s closures call each other in a loop (`value` → `bounds` → `value`) and rebuild the whole report after each value (`report.py:205-254`)
  - It works, and the sizes are small. It's the hardest part of the file to follow; a small class holding `known` with `value()` and `bounds()` as methods would read better.
  - Done (2026-11-16): `build_report` checks its arguments and runs a `report._Builder`, which holds them, the
    values to do (`todo`) and the last report sent, with each closure now a method (`value`, `bounds`, `report`,
    `found_more`, `estimate_slow`, `attempt`, the passes in `run`). Moved unchanged otherwise; the signature
    is the same, so no caller or test changed. The rebuild after each value is left as is: a few dozen values.
    Every test, 1000 fuzz seeds and `-m perf` pass.
- [x] **A8** **[low] (seen)** Lua and Python each have their own copy of a few rules
  - The rank labels (`builder.lua` `ranks_label`, `cards._ranks_label`), the panel's capacity (`tracked.lua`, `overlay.columns_needed`), the sort order (`observe.lua` `sort_key`, `posterior.sort_value`), The Mark's face cards (`hint.lua`, `engine.flipped_by_mark`) and the memory limit (`memory.lua`, `process.memory_limit`).
  - Some have a test that they agree (`test_builder_queries_parse_as_labelled`). Check each pair has one.
  - Done (2026-11-14): the capacity already had one (`test_mod_and_app_agree_on_columns_needed`). The rank
    labels' test had no set named by the ranks left out ("not 5"), now added. New:
    `test_the_hint_sorts_cards_as_the_engine_does` (every printed card and Stone, both modes, ties included),
    `test_the_mark_leaves_the_face_cards_the_engine_does` (every rank and a Stone King), and
    `test_mod_and_app_agree_on_the_memory_limit` and `..._on_the_default_memory_limit`. The sort and Mark tests
    each failed against a mutated Lua copy.
- [x] **A9** **[low] (carried)** Decide whether to keep the terminal output at all
  - Done (2026-11-14): `watch` no longer prints the state or odds, only its errors; nobody sees its console. The
    text moved to `calculatro/text.py`, for a new `calculatro odds [FILE] [--search ROW]` (I10) that prints one
    state file's odds and best discard with the game's limits, to reproduce a bug report's `state.json`. A second
    `watch` started by hand beside the game's now says so and exits, rather than only printing.

## Tests

- [x] **T1** **[med] (seen)** The test modules import from each other, and there's no `tests/conftest.py`
  - `test_state.py` holds the `lua` fixture, `MOCK_G`, `load_mod` and `new_lua`, which six other files import (with `F401` and `F811` silenced). `test_hint` imports from `test_overlay`, `test_observations` from `test_hint`, `test_posterior` from `test_engine` and `test_search`, `test_watch` from `test_report`, `test_settings` from three files.
  - Importing a test module to get a helper also makes its autouse fixtures apply (`no_estimates`). Move the fixtures to `conftest.py` and the helpers (`card`, `Game`, `FakeSource`, `TEXTS`, the mocked game) to plain modules beside `game_order.py`.
- [x] **T2** **[low] (carried)** `test_state.py`'s module-level `importorskip("lupa")` also skips its pure-Python tests of `GameState` and `FileStateSource`
  - T1's split fixes this too.
- [x] **T3** **[med] (carried)** Seeded fuzz tests against brute force, as a `-m fuzz` tier
  - `random_card` only deals ranks 9 to 14, into decks of 8 to 12 cards (`test_engine.py:191-219`). Small hands, `select_limit` of 0 or 1, empty decks, and modifiers under The Mark or The Hook aren't reached.
  - Done (2026-11-13): `tests/test_fuzz.py` makes one random state per seed (every boss the engine models, The
    Wheel and The Psychic, disabled bosses, rule jokers, Wild, Stone, Lucky and debuffed cards, DNA, face-down
    cards with and without the sorts, hands of 1 to 7, decks of 0 to 9, `select_limit` 0 to 5) and checks
    `evaluate_discard`, `evaluate_cards` and both searches against brute force. The oracle moved out of
    `test_posterior.py` into `tests/state_oracle.py`, and learnt Crimson Heart, The Psychic and its own copy of
    The Mark's face cards. `-m fuzz` runs 1000 seeds in about 13 s (`--fuzz-seeds`, `--fuzz-base`); 3 run with
    every `pytest`, with a check that the generator still makes every kind of state.
  - 25,000 seeds found nothing in the engine. It catches all 8 mutations of the engine tried (The Hook,
    The Psychic, The Serpent, DNA's room, Crimson Heart's picks and Perishables, The Mark, Cerulean Bell).
  - Not covered: the oracle reads the game's rules from the same docs as the engine, so a misreading of the
    game is in both; The Mark with Pareidolia sold mid-round (left to `test_posterior`); hands of 8 (too slow
    to deal every way).
- [x] **T4** **[med] (seen)** A test that the sampled model agrees with the exact one
  - See A3. `test_posterior.py` checks `estimate_discard` on a few states; nothing goes through every boss and DNA with `_estimate_draws` against `_evaluate_discard`.
  - Mostly there already (2026-11-13): the review missed `test_estimates_from_draws_*` in `test_report.py`, which
    catch each of the rules taken out of `_final_hands` (The Hook, The Mark's split, DNA's copies, Cerulean Bell,
    Crimson Heart). They missed a DNA copy of a marked card, and the fallback when fewer face cards are unseen
    than marked ones.
  - Done: `tests/test_sampled_model.py`, eleven cases of each rule alone and together, comparing
    `_final_hands`' share of 4000 hands with `evaluate_discard` within 4 standard errors, and checking that
    each case's rule changes the odds by more than that. It catches all 13 mutations of `_final_hands` tried,
    including those two. About 25 s of CPU, a few seconds in parallel.
- [x] **T5** **[low] (seen)** Cancelling is only tested with the event already set (`test_search.py:249`, `364`)
  - Add one that sets it partway through a heavy scenario and checks how long the job takes to end. (carried)
  - Done (2026-11-14): `tests/test_cancel.py` runs 15 slow cases (odds rows under each boss and the sorts,
    estimates, best-discard and card-query searches, a search given up on) and checks the longest stretch of the
    thread's CPU time between two checks of `cancel` is at most 0.1 s, then cancels one through `worker.Job`.
    Runs stop after a number of checks, not of seconds, so a busy machine does the same work.
  - It found three stretches, now checked: `search._relabelled`'s symmetry test (0.16 to 0.36 s each search with
    Four Fingers + Shortcut), `posterior.Deals` building its tables (0.25 s, The House sorted both ways, once per
    set of evidence) and `engine._union_by_suit`'s `necessary` (up to 0.08 s). Each case is now 0.03 s at most.
  - Not covered: the caches built once per set of rules and target, which the test fills first. Cold, they go
    up to 0.35 s (Cerulean Bell's forced patterns and `_split_by_suit` with Four Fingers + Shortcut), more
    than P8 measured for the patterns alone. That's after the rule jokers change (P7) or a new target.
- [x] **T6** **[low] (carried)** `test_watch.py` depends on fake jobs finishing within `patience=0.05` s (`:105`, `:121`, `:186`)
  - Likely to flake on a busy CI runner. Raise it, or drive the loop with a fake clock.
  - Done: long patience except where a test needs it to run out, states queued one at a time, and partial payloads
    not counted as answers. The failure seen under load was another one: `run_watch` left its jobs running when it
    stopped, and one called the next test's patched `evaluate_discard`. It now cancels them, and an autouse fixture
    waits for each test's jobs.
- [x] **T7** **[low] (carried)** Lua tests still missing
  - The encoder's edge cases (NaN and infinity as `null`, control characters, `2^60`).
  - The decoder rejecting trailing commas, `null` and truncated input.
  - A search reply with bad indices (B1).
  - ~~An odds file of another schema (B2).~~ Done with B2.
  - Done: `test_encode_numbers` and `test_encode_control_characters` in `test_state.py`, `test_decode_rejects`
    in `test_overlay.py` (each rejection checked for its reason). B1's was done with B1.
- [x] **T8** **[low] (carried)** The normal `main(--game-pid)` path: the log opened, stdout to the null device, the loop ending when the game exits
  - Done (2026-11-14): `test_log.py` already covered the log and the streams, with `run_watch` stubbed out.
    `test_game_start_watches_until_the_game_exits` runs the real loop on a state file: the game exits once the
    odds file has one row's odds and another's are still being worked out. The app has to end within the time
    limit, print nothing to stdout, log only its header, and leave no job running. It catches a loop that ignores
    the game's exit and one that leaves its jobs running.
- [x] **T9** **[low] (carried)** Perf scenarios to add: The Serpent (none today), and a single odds row under The Hook without the sorts
  - Done: odds rows under The Serpent (keep 3 or 7, draw 3) and The Hook (played, keep 3 or 6, 2 of them taken),
    each with 6 targets, with no jokers and with Four Fingers + Shortcut; and a best-discard search under The
    Serpent. The Serpent's rows and Hook Keep 6's Pair and Straight agree with brute force. All take under 0.2 s
    except four of The Hook's with Four Fingers + Shortcut (0.65 to 1.4 s, in `SLOW`).
- [x] **T10** **[low] (seen)** `tests/perf/*.py` put their folder on `sys.path` by hand (`benchmark.py:50`, `test_expected.py:15`, `test_perf.py:20`)
  - A `pythonpath` entry in `pyproject.toml`'s pytest options would do it for the tests.

## Tooling, CI and releases

- [x] **C1** **[med] (carried)** CI doesn't build the release until a tag is pushed
  - A broken `build_release.ps1` is found on release day. Run it on pull requests that touch `scripts/`, `mod/` or `calculatro/`.
  - Settled (2026-11-13), no change: releases come every week or two, so instead run `build_release.ps1` by
    hand before pushing a tag. Add a build-only CI job if the script ever breaks on a release day.
- [x] **C2** **[low] (carried)** `install_mod.ps1:30` uses `-Encoding utf8NoBOM`, which Windows PowerShell 5.1 doesn't have
  - The mod is copied, then the script fails before `launch.txt` is written. Add `#Requires -Version 7`, or write the file as `build_release.ps1` does.
- [x] **C3** **[low] (carried)** `dump_lua = true` ships in releases (`lovely.toml:3`)
  - Lovely then writes its dumps of the patched game files on every player's launch. Strip it in `build_release.ps1`.
- [x] **C4** **[low] (carried)** The dev dependencies are unpinned, and Dependabot only watches the Actions
  - A new ruff rule, or a `lupa` release without a Windows `luajit21` wheel, breaks CI with no change in the repo. Add upper bounds, a `pip` entry in `dependabot.yml`, and `cache: pip` to the workflows.
  - `release.yml` runs the tests but not ruff.
- [x] **C5** **[low] (seen)** `calculatro/process.py` loads `kernel32` on import, so 7 test files can't be collected on Linux
  - `AGENTS.md` documents it as a limit for cloud agents. Loading the DLL on first use (or `sys.platform` checks around the definitions) would let the engine-independent ones run there: `test_log`, `test_state`'s parsing tests, most of `test_watch`.
- [x] **C6** **[low] (carried)** The suite takes about 3.5 minutes; try `pytest-xdist`
  - Done: `-n auto` in `addopts`. 300 s serial, 25 s on 32 cores, with no failures in repeated runs or at 64
    workers. `-m perf` runs serially (`tests/conftest.py`), and `-n0` skips the workers' few seconds of startup.
- [x] **C7** **[med] (seen)** No way to run the release workflow without publishing
  - Add a `workflow_dispatch` trigger to `release.yml` that lints, tests and builds, but skips
    `gh release create` (and the tag check in `build_release.ps1`). This is the dry run for G2.
  - Done (2026-12-14): run by hand, `release.yml` lints, tests and builds without `-Tag`, and keeps the zip as
    the run's artifact. The release is a second job, run only for a pushed tag and the only one with
    `contents: write`; it takes the zip the build uploaded.
- [x] **C8** **[med] (seen)** `release.yml` pins its actions by tag
  - It has `contents: write`, so a moved tag on `actions/checkout` or `setup-uv` could change a release. Pin
    by commit SHA (with the version in a comment); Dependabot updates SHA pins too. Do `ci.yml` as well.
  - Done (2026-12-14): every action in the three workflows, by the SHA of its latest release.
- [x] **C9** **[low] (seen)** Players can't check the release zip
  - Put the zip's SHA-256 in the release notes, or add `actions/attest-build-provenance` (needs
    `id-token: write` and `attestations: write`).
  - Done (2026-12-14): the draft's notes start with the zip's SHA-256 and a `Get-FileHash` line to check it,
    before the generated notes. Keep them when writing 1.0.0's by hand (I13).
- [x] **C10** **[low] (seen)** The fuzz tests never run in CI
  - A weekly scheduled workflow running `pytest -m fuzz` with a random `--fuzz-base` (printed, so a failure
    can be reproduced) would cover new states each week without slowing pull requests.
  - Done (2026-12-14): `fuzz.yml`, Wednesdays, 10000 seeds from a random base of a million or more (printed as
    a notice). A failure opens or comments on a "Fuzz tests failed" issue listing each failing seed's command.
    Run by hand to choose the base and count. Not yet run on GitHub.
- [x] **C11** **[med] (seen)** Nothing says when the bundled Python has a new release
  - Dependabot can't read `$PythonVersion` in `build_release.ps1`, and the release ships that Python to every
    player. It was 3.14.8 with 3.14.11 out.
  - Done (2026-12-11): `scripts/check_python_release.py` and a weekly workflow (`python-release.yml`) that
    opens or updates a "Bundle Python <version>" issue with the lines to paste. Its first run opened #7, and
    the release now bundles 3.14.11.

## Docs

- [x] **D1** **[med] (seen)** Fourteen references to `docs/plans/face-down-windows.md` and `docs/plans/progressive-odds.md`, which are deleted in the working tree
  - `engine.py:1203`, `1675`; `posterior.py:3`; `search.py:23`; `state.py:140`; `observe.lua:15`, `360`; `tests/game_order.py:3`; `tests/perf/scenarios.py:56`; `test_observations.py:4`; `test_posterior.py:2`, `915`; `test_search.py:404`; `docs/jokers.md:112`.
  - If the plans are done, point these at `docs/probability-model.md` (and check it has what the code comments lean on: the snapshot's shape for observations, the tie rules, the tests' reference).
- [x] **D2** **[med] (seen)** `docs/jokers.md:112` still calls several DNA copies of a face-down card a known limitation
  - The engine branches on what the card is now (`engine._dna_branch`), and `docs/probability-model.md:156` says so. The two pages disagree.
- [x] **D3** **[med] (carried)** The perf docs cite commits that no longer exist
  - `7d2af71`, `e239e4d`, `62eb51c`, `0c93930`, `80cb7d7`, `6b93aac` aren't in the history. They're in `docs/performance/README.md` ("Comparing with an older version"). The "Comparing with an older version" recipe fails as written.
- [x] **D4** **[med] (carried)** `docs/performance/benchmarks.md` was measured on 2026-10-07 to 10-11
  - Removed: the perf docs no longer keep tables of timings (current ones are in `tests/perf/baseline.json`).
- [x] **D5** **[med] (carried)** Broken anchor: `CONTRIBUTING.md:29` and `.github/ISSUE_TEMPLATE/config.yml:4` link `#installation`; the heading is "Installation (Users)", so `#installation-users`
- [x] **D6** **[med] (carried)** The README's Usage section says everything twice (`README.md:61-95`)
  - A bullet list with screenshots, then prose that repeats it, with stray blank lines. Merge them.
- [x] **D7** **[low] (guess)** Check the README covers what's been added since it was written
  - The settings page (the gear, face-down hints, the memory limit), approximate values (`*`), values given up on (`?`, "Too slow"), and what an estimated best discard means. The Usage section mentions none of them.
  - Done (2026-12-11) with D6 and D8: Usage is now one pass in subsections (tracking, reading the odds,
    approximate values, best discard, face-down cards, settings, Cores used included), and Features mentions card
    counts' best discard and the asterisk. GIFs still to add.
- [x] **D8** **[low] (carried)** Add "Known limitations" to the README
  - Best discard looks one discard ahead. Windows only. Other mods (custom ranks, suits, enhancements, bosses) are untested. The slowest odds end as estimates. On one core (Auto on fewer than 8), a best-discard search slows the odds beside it, so more of them may end as estimates (B5).
- [x] **D9** **[low] (carried)** `docs/jokers.md:130`, `224`: Splash is tagged `rule`, but `rules.RULE_JOKERS` doesn't have it and its own section says it changes no hand
- [x] **D10** **[low] (seen)** Small ones
  - `search.lua:4`: "each target hand's search button"; card rows have one too. (carried)
  - `posterior.py:434`: `Deals` says it draws "exactly, not approximately", but `_table` turns the weights into floats for `bisect`. True to about 1e-16; say so or drop "exactly".
  - `report.py:174`: "Share it only between states with the same `__main__.odds_basis`" has the lower module naming the upper one. `odds_basis` could live in `report.py`.
  - `core.lua:8-9` and `worker.py:26`: the mod's patience (0.3 s) and the app's quick limit (0.25 s) depend on each other by a comment on one side only.
- [x] **D11** **[low] (carried)** The bug report template could also ask for `calculatro_odds.json`, to tell the app's bugs from the panel's

## Ideas

Not findings, and none of them new since the last review except the first two.

- [x] **I1** Say when a best-discard option doesn't beat keeping the hand (B7)
  - Done (2026-12-11) with B7: the search reply carries the best's `odds` (odds schema 10), and "Keep hand" has a
    popup: "No discard can make this on the next draw." at 0%, else "No discard beats keeping the hand: odds
    62.5%."; "Keep hand*" says no discard is likely to beat it. `calculatro odds` says the same. Tried in game (2026-12-11).
- [ ] **I2** A budget for a whole report's exact pass, so 36 slow values don't mean 18 minutes of a busy core for odds the player has stopped looking at
- [ ] **I3** Look ahead across the remaining discards
- [ ] **I4** Show a best "discard" as a play when no discards are left, with its side effects (The Ox, The Arm, The Tooth, The Psychic)
- [ ] **I5** Presets for jokers' per-round targets (The Idol, Mail-In Rebate, Castle, Ancient Joker, To Do List)
- [ ] **I6** Show Keep for card queries when the hand has face-down cards (`overlay.py:155-162` drops it)
- [ ] **I7** Search options tied to cards, not positions, so sorting the hand keeps the "i/n" cycle
- [ ] **I8** Send the panel's visibility with the snapshot, so the app can idle while it's hidden
- [ ] **I9** A configurable hotkey, and controller support for the panel's buttons
- [x] **I10** `calculatro odds FILE` to print one report and exit, for reproducing a bug report's state file; `--version`
  - `calculatro odds` done with A9, `--version` on 2026-12-11 (`test_version`).
- [x] **I11** Tell players when a new release is out
  - Updating is by hand (README, "Updating"). An opt-in check of GitHub's latest-release API, with a small
    "update available" note on the panel. Off by default, or the README says what it sends.
  - Done (2026-12-14): "Check for updates", on by default, with the README and its popup saying what it sends.
    The app asks GitHub (`release.py`) when the game starts and daily, and sends a newer version with the odds
    (state schema 19, odds schema 11). The gear gets a gold dot and a popup until the player updates, and the
    settings an Open button for the releases page. Needs trying in game: the dot's place and the popup.
- [ ] **I12** List the mod where Balatro players find mods, such as the community mod index the mod managers
  read; `Calculatro.json` already has the Steamodded metadata
- [ ] **I13** Write the 1.0.0 release notes by hand: a short "what it does" with a GIF (`--generate-notes` only
  lists pull request titles; it's fine for later releases)
- [ ] **I14** Turn on GitHub Discussions, if questions start arriving as issues
