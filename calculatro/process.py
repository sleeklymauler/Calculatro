"""Process helpers: for when the mod starts the app with the game (`watch --game-pid`), exiting with
the game, not running twice and leaving it the CPU; the memory the app may use; and for its worker processes
(pool.ProcessRunner), how many to run, what each uses, and ending them with the app.

The parts that call the OS live in `process_windows.py` and `process_posix.py`, chosen here on
`sys.platform`, so this module imports everywhere (the workers import it too) and only calling a
helper needs the platform it belongs to. macOS is POSIX; Proton reports Windows and uses the Windows
version through Wine.
"""

import hashlib
import os
import sys
from pathlib import Path

WINDOWS = sys.platform == "win32"
MACOS = sys.platform == "darwin"
INSTANCE_MUTEX = "Local\\Calculatro"
LOW_PRIORITY_NICE = 10  # what set_low_priority adds to niceness on POSIX; workers inherit it
_mutexes: list[int] = []  # instance handles or lock descriptors, held until the app exits

GB = 2**30
MEMORY_LIMIT = 2 * GB  # bytes the app may use at most by default (the "Memory limit" setting's default)
WORKER_MEMORY = GB // 2  # of the memory limit, what Auto allows each worker process (`auto_cores`)
AUTO_CORES_MOST = 4
CORES_MOST = 8  # the most the "Cores used" setting offers (settings.lua)


def memory_limit(gb: int | None = None, installed: int | None = None) -> int:
    """The most the app's calculations may make it use: the player's "Memory limit"
    setting (`gb`, or MEMORY_LIMIT without one), or half the computer's memory if
    that's less. `installed` is the computer's (installed_memory() if not given)."""
    limit = gb * GB if gb else MEMORY_LIMIT
    if installed is None:
        installed = installed_memory()
    return limit if installed is None else min(limit, installed // 2)


def auto_cores(usable: int, limit: int) -> int:
    """How many cores the "Cores used" setting's Auto uses, on a computer with `usable` logical cores
    (`usable_cores`) and a memory limit of `limit` bytes (`memory_limit`): a quarter of the cores, so the game
    and the rest of the computer keep most (1, and so no worker processes, with fewer than 8), up to
    AUTO_CORES_MOST, and no more than the limit has WORKER_MEMORY for each."""
    return max(1, min(usable // 4, AUTO_CORES_MOST, limit // WORKER_MEMORY))


def cores_used(setting: int, limit: int, usable: int | None = None) -> int:
    """How many cores the calculations use: the player's "Cores used" setting, or Auto's choice
    (`auto_cores`) for 0, and always leaving a core free of them (but using 1 at least). 1 is the app on its
    own; more are that many worker processes."""
    if usable is None:
        usable = usable_cores()
    if setting <= 0:
        return auto_cores(usable, limit)
    return max(1, min(setting, CORES_MOST, usable - 1))


def instance_name(state_path: Path) -> str:
    """The instance lock for the app watching this state file. Instances only clash over
    the same odds file, which sits beside it. Hashed so it can be used as a Windows mutex
    name or as a POSIX lock file name. Windows and macOS paths compare case-insensitively
    by default, so those are folded here (Linux's aren't)."""
    resolved = str(state_path.resolve())
    if WINDOWS or MACOS:
        resolved = os.path.normcase(resolved)
    return f"{INSTANCE_MUTEX}-{hashlib.sha256(resolved.encode()).hexdigest()[:16]}"


if WINDOWS:
    from .process_windows import BELOW_NORMAL_PRIORITY_CLASS as BELOW_NORMAL_PRIORITY_CLASS
    from .process_windows import _kernel32 as _kernel32
    from .process_windows import _mutexes as _mutexes
    from .process_windows import (
        add_to_job,
        claim_instance,
        exited,
        installed_memory,
        kill_on_close_job,
        memory_used,
        priority_class,
        set_low_priority,
        usable_cores,
    )
else:
    from .process_posix import (
        add_to_job,
        claim_instance,
        exited,
        installed_memory,
        kill_on_close_job,
        memory_used,
        priority_class,
        set_low_priority,
        usable_cores,
    )

__all__ = [
    "AUTO_CORES_MOST", "CORES_MOST", "GB", "INSTANCE_MUTEX", "MACOS", "MEMORY_LIMIT", "WINDOWS",
    "WORKER_MEMORY", "add_to_job", "auto_cores", "claim_instance", "cores_used", "exited", "installed_memory",
    "instance_name", "kill_on_close_job", "memory_limit", "memory_used", "priority_class", "set_low_priority",
    "usable_cores",
]
