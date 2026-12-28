# Porting to macOS and to Linux (Proton)

A draft of what it would take for Calculatro to run on macOS, and on Linux through Steam's Proton. Nothing
here is done yet: Calculatro is Windows only for now (see the README).

> **This list may not be complete.** It was drawn up by reading the code for what's Windows-specific, not
> by trying the mod on either platform. Expect surprises the first time someone runs it there, especially
> under Wine, whose Windows functions don't always behave like Windows' own. Claims marked *(unverified)*
> need checking on a real machine before anyone relies on them. Install steps and paths were checked
> against Lovely's README and other sources on 2026-12-11 (listed under [Sources](#sources)); those change,
> so check them again before writing them into the README.

## The two cases are different

- **Linux, through Proton.** Balatro has no official Linux build (it's Steam Deck Verified, through Proton), so Linux players run the Windows game under
  Proton (Wine). The game, LÖVE and LuaJIT are the Windows ones, `jit.os` is `'Windows'`, and the mod's calls
  into `kernel32` and `shell32` go to Wine's versions of them. The release's bundled `pythonw.exe` would
  also run under Wine, started by the game in the same prefix. So the Windows build might work nearly as is;
  most of the work is checking that it does, fixing where Wine differs, and documenting the install.
- **macOS.** The game is a native macOS LÖVE app. None of the Windows functions exist, the save directory is
  elsewhere, and there's no embeddable Python to bundle. This is a real port: a platform layer in the mod
  and in the app, a different release, and different install scripts.

A Linux Python app beside the game under Proton is possible too, but harder than either: the game's pid is
a Wine pid, the files sit inside the Wine prefix, and the mod would have to start a Linux process from inside
Wine. Running the Windows app under Wine is the recommended route.

There's also a third, unofficial case: running the game's files natively on Linux with the system's LÖVE.
Lovely supports it (`liblovely.so` and `run_lovely_linux.sh`, with `love` installed; mods in
`~/.local/share/love/Mods`), and some players do it. There `jit.os` is `'Linux'` and nothing Windows exists,
so it would need the same POSIX work as macOS (below), with Linux's calls in place of macOS's (`/proc` or
`sysinfo` for memory, `sched_getaffinity` for cores, `pidfd_open` for the game's exit). It's worth doing only
after macOS, since it shares most of that work, and it isn't how most Linux players run the game.

## Linux through Proton

### Installing

- **Lovely.** Players use Lovely's Windows release (`lovely-x86_64-pc-windows-msvc.zip`), put its
  `winmm.dll` next to `Balatro.exe` as on Windows, and set Steam's launch options to
  `WINEDLLOVERRIDES="winmm=n,b" %command%` so Wine loads it instead of its own. (Older Lovely releases
  shipped `version.dll` instead, with `version=n,b`; its README says to delete an old `version.dll` when
  upgrading.) Lovely's README covers this; the README here should point to it rather than copy it.
  Calculatro's README and `install_mod.ps1` already accept either DLL.
- **Where the mod goes.** The save directory is inside the game's Proton prefix, typically
  `~/.steam/steam/steamapps/compatdata/2379780/pfx/drive_c/users/steamuser/AppData/Roaming/Balatro`
  (2379780 is Balatro's Steam app id). With Flatpak Steam it's
  `~/.var/app/com.valvesoftware.Steam/.steam/steam/steamapps/compatdata/2379780/pfx/drive_c/users/steamuser/AppData/Roaming/Balatro`,
  and a Steam library on another drive has its own `steamapps/compatdata`. The release zip is extracted into
  the `Mods` folder there, which Lovely creates the first time the game starts with it.
- **The release zip.** The Windows zip with its bundled Python is what Linux players would use. No separate
  build should be needed, if the checks below pass.
- **Developers.** `install_mod.ps1` and `launch.txt` point the game at a Windows venv's `pythonw.exe`. Under
  Proton that would have to be a Windows Python installed into the prefix. It's simpler to develop on Linux
  with a release build (`build_release.ps1` run under `pwsh`, which would need checking too), or to keep
  developing on Windows and only test under Proton.

### What to check under Wine

Each of these is used today and goes through Wine. Any that misbehave need a fallback, chosen by detecting
Wine (`wine_get_version` in `ntdll`, from LuaJIT's FFI or `ctypes`).

| Where | What | What could go wrong |
|---|---|---|
| `app.lua` (`Calculatro.launch`) | `ShellExecuteW` starts `pythonw.exe` | Should work; check it starts with no console window and that the app sees the right working directory |
| `files.lua`, `worker.lua` | `MoveFileExW(..., MOVEFILE_REPLACE_EXISTING)` replaces `state.json` and `settings.json` in one step | Should map to an atomic `rename` on Linux; check the app never sees a missing or half-written file |
| `files.lua`, `worker.lua` | `MultiByteToWideChar(CP_UTF8, ...)` | Should be fine |
| `memory.lua`, `process.installed_memory` | `GetPhysicallyInstalledSystemMemory`, `GlobalMemoryStatusEx` | Wine's `GetPhysicallyInstalledSystemMemory` is a stub that returns `GlobalMemoryStatusEx`'s total, the usable memory rather than the installed. So a 16 GB machine may read as a little under 16, and lose the 8 GB choice. Round up, or compare with a tolerance, under Wine (both the mod and the app, so they agree) |
| `process.memory_used` | `K32GetProcessMemoryInfo`'s `PrivateUsage` | Wine's figure may not match the Linux process's real use *(unverified)*, which would make the memory watchdog stop too soon or too late |
| `process.usable_cores` | `GetProcessAffinityMask` | Wine may report every core regardless of Linux's affinity *(unverified)* |
| `process.kill_on_close_job`, `add_to_job` | A job object that ends the workers when the app exits | Wine has implemented `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` since 2015, and its own `start.exe` relies on it, so it should work. Still check that killing the app ends its workers |
| `process.set_low_priority` | `SetPriorityClass(BELOW_NORMAL)` | Wine has long accepted priority classes without passing them to Linux (Wine bug 26549). Newer Wine maps them onto Linux nice values, but how far that has landed, and in which Proton, is *(unverified)*. If it doesn't, the game could stutter while the app calculates. Starting the game with `nice` would slow the game too, so there's no easy fallback |
| `process.exited` | `OpenProcess` + `WaitForSingleObject` on the game's pid | Should work within one prefix |
| `process.claim_instance` | A named mutex, `Local\Calculatro-<hash>` | Should work within one prefix; two prefixes wouldn't see each other's, but they'd have different state files anyway |
| `pool.py` | `multiprocessing`'s `spawn` start method and Windows pipes | Python doesn't support Wine officially; check the worker processes start, answer and stop, and that cancelling works |
| `log.py`, `log.lua` | Writing the home folder as `~` | The home folder is `C:\users\steamuser`, so nothing personal leaks, but tracebacks may also show the Linux path (`Z:\home\<name>\...`) if anything is reached through Wine's `Z:` drive. Consider hiding that too |
| `release.fetch_latest` | An HTTPS request to GitHub's API | Python needs trusted root certificates from Wine's Windows store *(unverified)*. A failure is harmless: it's logged, and no newer release shows |

Also check playing with a controller, which is how most Steam Deck players will use the panel: that the focus reaches
it, that both stick clicks arrive, and that the buttons' icons are right
([panel.md](panel.md#controllers)). The mod only goes through the game's own controller code, so nothing there is
specific to Windows.

Also worth measuring: how fast the engine runs under Wine (`benchmark.py` with the bundled Python), and how
Steam Deck's 4 cores and 16 GB, shared with the GPU, fit Auto's choices in `process.auto_cores`.

### Code and docs to change

- Detect Wine where a check above fails, and fall back. If job objects don't work, the workers should still
  end with the app: they already exit when their pipe to it closes (`pool._work`, `orphan_exit`).
- `README.md`: Linux install steps, Lovely's launch option, where the prefix's `Mods` folder is.
- `docs/architecture.md`: the Wine fallbacks, under "Worker processes" and "Starting and stopping the app".
- The bug report template: ask whether the player is on Proton, and which Proton version.

## macOS

### The mod (Lua)

The mod runs on the game's LuaJIT, so the FFI is still there, but the functions behind it change. Put each
platform's version behind the functions the mod already calls, chosen by `jit.os` (`'Windows'`, `'OSX'`;
Proton reports `'Windows'`), and keep `require('ffi')` failing gracefully for the tests' newer Lua.

- **Replacing the state and settings files** (`files.lua`'s `Calculatro.replace_file`, the copy in `worker.lua`'s thread
  code). `MoveFileExW` → libc's `rename`, which is atomic and replaces the target on macOS. No
  `MultiByteToWideChar`: macOS paths are UTF-8, which is what `love.filesystem.getSaveDirectory` returns.
  The rule against `io.open`/`os.rename` exists for non-ASCII Windows usernames; on macOS `os.rename` would
  work, but calling `rename` through the FFI keeps both platforms on the same footing. Update the rule in
  `AGENTS.md` either way.
- **Starting the app** (`app.lua`'s `Calculatro.launch`). `ShellExecuteW` → `posix_spawn` through the FFI,
  with stdin, stdout and stderr on `/dev/null` and the app in its own process group, so it doesn't share the
  game's terminal or signals. `os.execute('... &')` would also work, since there's no console window to
  flash, but quoting a path with spaces in it through `/bin/sh` is easy to get wrong. `launch_command` must
  stop turning `/` into `\` and look for `python/bin/python3` (or whatever the release ships), not
  `python/pythonw.exe`. `Calculatro.launch` passes it the
  game's pid: `GetCurrentProcessId` → `getpid`.
- **Installed memory** (`memory.lua`). `GetPhysicallyInstalledSystemMemory`/`GlobalMemoryStatusEx` →
  `sysctlbyname("hw.memsize", ...)`. It must agree with the app's `process.installed_memory`.
- **Hiding the home folder in the log** (`log.lua`'s `hide_home`). It folds `/` into `\` and lowercases to
  match Windows paths; on macOS paths use `/` and the home folder is `/Users/<name>`. Matching is
  case-insensitive on macOS's default file system too, so the lowercasing can stay; check the folding
  doesn't break the match.
- **Lovely on macOS.** Players download Lovely's build for their CPU (`lovely-aarch64-apple-darwin.tar.gz`
  or `lovely-x86_64-apple-darwin.tar.gz`), copy `liblovely.dylib` and `run_lovely_macos.sh` into the game's
  folder, and start the game with that script from Terminal. Lovely's README says the game can't be started
  through Steam on Mac with Lovely, because of a Steam bug. Mods go in
  `~/Library/Application Support/Balatro/Mods`. `Calculatro.mod_folder` looks in the save directory's
  `Mods`, so it should find it unchanged.
- **Started from Terminal.** Since the game runs as a child of a Terminal shell, the app the mod starts
  would inherit that terminal unless it's detached (its own session with `setsid`, its output on
  `/dev/null`). Closing the Terminal window may also end the game, and with it the app; that's expected.
- **Tests.** The `luajit` fixture's FFI tests are written for
  Windows; the macOS versions of the FFI calls need their own cases, run on a Mac in CI.

### The app (Python)

- **The state file's path** (`paths.default_state_path`). `%APPDATA%\Balatro` →
  `~/Library/Application Support/Balatro` on macOS (the game's save folder there, as SteamDB and Lovely's
  README give it). `__main__.py`'s `--file` help text names `%APPDATA%` too.
- **`process.py`**: nearly every function calls `kernel32`. Split it into a Windows and a POSIX implementation
  behind the same functions, chosen on `sys.platform`, keeping the module importable everywhere (the
  workers import it, and the rule is that importing does nothing).

  | Function | Windows today | macOS |
  |---|---|---|
  | `memory_used(handle)` | `K32GetProcessMemoryInfo` on a process handle | `proc_pid_rusage` (`ri_phys_footprint`, what Activity Monitor shows) by pid, through `ctypes` on `libproc`. Takes a pid, not the `multiprocessing` sentinel, which on POSIX is a file descriptor, so `pool.py`'s `Worker.handle` needs to become a pid there |
  | `installed_memory` | `GetPhysicallyInstalledSystemMemory` | `sysctlbyname("hw.memsize")`, or `os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")` |
  | `usable_cores` | `GetProcessAffinityMask` | `os.process_cpu_count()` (macOS has no affinity masks). Apple Silicon's efficiency cores count as cores; whether Auto should count only performance cores (`hw.perflevel0.logicalcpu`) is worth measuring |
  | `kill_on_close_job`, `add_to_job` | A job object that ends the workers when the app's last handle closes | No equivalent, but each worker already exits when its pipe to the app closes (`pool._work`, `orphan_exit`), which only needs checking there. If that's not enough, watch the app's pid with `kqueue` (`EVFILT_PROC`, `NOTE_EXIT`) in a thread |
  | `set_low_priority`, `priority_class` | `SetPriorityClass(BELOW_NORMAL)` | `os.nice(10)` (inherited by the workers), or `setpriority`/`taskpolicy`'s background QoS, which on Apple Silicon also keeps it off the performance cores; measure which hurts the game least |
  | `exited(pid)` | `OpenProcess` + `WaitForSingleObject`, safe from pid reuse | `kqueue` with `EVFILT_PROC`/`NOTE_EXIT` on the game's pid, registered at once so a reused pid can't fool it. `os.kill(pid, 0)` alone can be fooled |
  | `claim_instance(name)` | A named mutex | `fcntl.flock` on a lock file beside the state file, held for the app's life; the OS lets go of it if the app dies. `instance_name`'s hashing can stay |

- **`pool.py`**. `PipeConnection` is Windows-only, and already imported for the type checker alone. The `spawn` start method is already used, which is macOS's
  default, so the workers' re-import works the same. The memory and kill-on-exit code above changes what
  `Worker.handle` holds.
- **`log.py`**. The home folder pattern already accepts `/`, so `/Users/<name>` should be hidden; check with
  a test. The docstrings and messages saying "Windows" need a look.
- **No `pythonw`**. The app is started with no terminal on macOS anyway, so `python3` does; `log.py`'s
  "no console" path (`--game-pid`) works the same.
- **`release.py`**. The update check makes an HTTPS request, so the bundled Python needs trusted root
  certificates, which a relocatable build may not find on macOS *(unverified)*. A failure is harmless: it's
  logged, and no newer release shows.
- **Type checking**. `pyproject.toml` sets ty's `python-platform = "win32"`. Either check both platforms (two
  ty runs in CI) or mark each platform's module so ty checks the right one.

### Releases

- **No embeddable Python on macOS.** python.org's macOS installer isn't relocatable. Options:
  [python-build-standalone](https://github.com/astral-sh/python-build-standalone)'s builds (what `uv`
  installs; relocatable, with `install_only` archives), or asking players to have Python and writing its path
  to `launch.txt`. The bundled one is friendlier but needs its own pin and hash check
  (`check_python_release.py` only knows python.org's Windows package).
- **Architectures.** Apple Silicon (arm64) and Intel (x86_64) need separate Pythons, so either two zips or one
  with both and a choice made in `launch_command` (`jit.arch`).
- **Gatekeeper.** An unsigned Python downloaded in a zip is quarantined, and macOS refuses to run it
  started from the game. Either sign and notarize the release (an Apple developer account), or document
  `xattr -dr com.apple.quarantine` on the mod folder. The mod should log a clear error when the start fails
  because of this.
- **Scripts.** `build_release.ps1` and `install_mod.ps1` are PowerShell and Windows-shaped (`$env:APPDATA`,
  `Scripts\pythonw.exe`, `Balatro.exe`, and Steam's folder read from the registry). Either make them work under `pwsh` on macOS, or add shell versions.
  The macOS install writes the venv's `bin/python` to `launch.txt`.
- **The release workflow** builds on `windows-latest` only; add a `macos-latest` job for the macOS zip, and
  name the zips by platform (`-windows.zip`, `-macos-arm64.zip`, ...). Its `attest` and `release` jobs take only
  `Calculatro-*-windows.zip`, so they need the new zips too.

## For both

- **CI.** `ci.yml` runs the tests on `windows-latest` only (on Linux it just collects them). Add `macos-latest`; a Proton job isn't practical, so Proton
  stays tested by hand. Today's Linux note in `AGENTS.md` (about 160 Windows tests failing on Linux) should
  become skip markers by platform, so a non-Windows run is green and a real failure stands out.
- **Tests of Windows behaviour** (`test_process`, the `[luajit]` file access cases, `test_log`'s Windows
  paths) need macOS counterparts.
- **Docs.** README (requirements, install per platform, known limitations), `AGENTS.md` (the "Windows-only
  project" line, the file access rule, commands), `docs/architecture.md` (file access, worker processes,
  starting and stopping, releases), and the bug
  report template (platform field).
- **What doesn't change.** The engine, the odds, the JSON contract and its schemas, information hiding, and
  the panel's layout (already placed in game units, so Retina and Steam Deck screens are fine). The panel's
  real look still needs trying in game on each platform, which only someone with that setup can do.

## Suggested order

1. Proton: try the Windows release as it is on a Linux machine or Steam Deck, going down the table above.
   Fix what breaks, and document the install. This is likely the smaller job.
2. macOS app side: split `process.py`, fix `paths.py` and what `pool.py`'s `Worker.handle` holds, add macOS CI. All testable without the
   game.
3. macOS mod side: the FFI functions by `jit.os`, then trying it in game.
4. macOS release: bundled Python, signing or quarantine instructions, build script.

## Sources

Checked on 2026-12-11.

- [Lovely's README](https://github.com/ethangreen-dev/lovely-injector): install steps for Windows, Proton,
  macOS and native Linux, and each platform's `Mods` folder.
- [SteamDB, Balatro's cloud save paths](https://steamdb.info/app/2379780/ufs): `%USERPROFILE%/AppData/Roaming/Balatro`,
  and `~/Library/Application Support/Balatro` on macOS.
- [GamingOnLinux, where Steam keeps Proton games' files](https://www.gamingonlinux.com/guides/view/how-to-find-where-steam-stores-proton-game-files/):
  `steamapps/compatdata/<app id>/pfx/`.
- [Wine commit: implement `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`](https://list.winehq.org/mailman3/hyperkitty/list/wine-commits@winehq.org/thread/FOKRQX3NGJYJMEEDQAI5AISTJTCTHQDY) (2015),
  and [`start` using it](https://list.winehq.org/archives/list/wine-commits@list.winehq.org/thread/Z7N3OKYUFZCGVOC2HAZYPWBULUJDETKR) (2022).
- [Wine commit: `GetPhysicallyInstalledSystemMemory`](https://www.winehq.org/pipermail/wine-cvs/2015-October/109306.html),
  a stub over `GlobalMemoryStatusEx`.
- [Wine bug 26549](https://www.winehq.org/pipermail/wine-bugs/2012-January/307219.html), priority classes
  not reaching Linux, and [MR 4551](https://list.winehq.org/archives/list/wine-gitlab@list.winehq.org/thread/RRGXCRXUSHCN7GUEGXECTRGGBHS44V22),
  server-side priorities.
- [Balatro-OSAgnostic](https://awesome.ecosyste.ms/projects/github.com%2Fkorewachino%2Fbalatro-osagnostic)
  and ProtonDB reports: running the game natively on Linux with LÖVE.
