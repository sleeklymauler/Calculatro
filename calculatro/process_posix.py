"""POSIX process helpers, used through `process` on macOS (and other Unix systems). Where macOS has no
equivalent of a Windows API, these use what it does: libc's `sysctlbyname`, `proc_pid_rusage`, `flock`,
`kqueue` and `nice`. Linux fallbacks keep the module testable off a Mac.
"""

import ctypes
import functools
import hashlib
import os
import tempfile
from collections.abc import Callable
from pathlib import Path

from .process import LOW_PRIORITY_NICE, _mutexes

LOCK_EX = 2
LOCK_NB = 4
EVFILT_PROC = -5
NOTE_EXIT = 0x80000000
EV_ADD = 0x0001

class _Kevent(ctypes.Structure):  # struct kevent (64-bit)
    _fields_ = [("ident", ctypes.c_uint64), ("filter", ctypes.c_int16), ("flags", ctypes.c_uint16),
                ("fflags", ctypes.c_uint32), ("data", ctypes.c_int64), ("udata", ctypes.c_void_p)]


class _Rusage(ctypes.Structure):  # rusage_info_v0: ri_phys_footprint is what Activity Monitor shows
    _fields_ = [(name, ctypes.c_uint64) for name in (
        "ri_user_time", "ri_system_time", "ri_pkg_idle_wkups", "ri_interrupt_wkups", "ri_pageins",
        "ri_wired_size", "ri_resident_size", "ri_phys_footprint")]


@functools.cache
def _libc() -> ctypes.CDLL:
    """The process's own C library, loaded on first use, not on import."""
    return ctypes.CDLL(None, use_errno=True)


def _proc_pid_rusage() -> Callable[..., int] | None:
    """macOS's resident-memory function, or None off macOS. libproc is part of libSystem on macOS; a few
    systems need it by name."""
    for library in (_libc, lambda: ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)):
        try:
            function = library().proc_pid_rusage
        except (AttributeError, OSError):
            continue
        function.restype = ctypes.c_int
        function.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
        return function
    return None


def _linux_memory_used(pid: int) -> int:
    """Resident bytes from /proc, where macOS's proc_pid_rusage doesn't exist."""
    try:
        fields = Path(f"/proc/{pid}/statm").read_text().split()
        pagesize = getattr(os, "sysconf", lambda name: 4096)("SC_PAGE_SIZE")
        return int(fields[1]) * pagesize
    except (OSError, ValueError, IndexError):
        return 0


def memory_used(pid: int | None = None) -> int:
    """The bytes this process is using physically (its footprint), or process `pid`'s (a worker's pid, whereas
    a Windows handle is a `multiprocessing.Process.sentinel`); 0 if the OS won't say."""
    if pid is None:
        pid = os.getpid()
    function = _proc_pid_rusage()
    if function is not None:
        info = _Rusage()
        if function(pid, 0, ctypes.byref(info)) == 0:
            return info.ri_phys_footprint
        return 0
    return _linux_memory_used(pid)


def installed_memory() -> int | None:
    """The computer's physical memory in bytes: macOS's `hw.memsize`, or the page count where that can't be
    read. The mod reads the same value with `sysctlbyname("hw.memsize")`. None if nothing says."""
    sysctlbyname = getattr(_libc(), "sysctlbyname", None)
    if sysctlbyname is not None:
        sysctlbyname.restype = ctypes.c_int
        sysctlbyname.argtypes = [ctypes.c_char_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t]
        memory, size = ctypes.c_ulonglong(), ctypes.c_size_t(ctypes.sizeof(ctypes.c_ulonglong))
        if sysctlbyname(b"hw.memsize", ctypes.byref(memory), ctypes.byref(size), None, 0) == 0 and memory.value:
            return memory.value
    sysconf = getattr(os, "sysconf", None)
    if sysconf is not None:
        try:
            return sysconf("SC_PAGE_SIZE") * sysconf("SC_PHYS_PAGES") or None
        except (OSError, ValueError):
            pass
    return None


def usable_cores() -> int:
    """The logical cores the process may use. macOS has no affinity masks, so the OS's count (which includes
    efficiency cores on Apple Silicon) is what there is."""
    count = getattr(os, "process_cpu_count", None) or os.cpu_count
    return count() or 1


def kill_on_close_job() -> None:
    """macOS has no job object that ends its processes when the app's last handle closes. Workers end with the
    app by their pipe to it (`pool._serve`'s orphan check) instead."""
    return None


def add_to_job(job: int, handle: int) -> bool:
    """No job objects on macOS; workers end with the app by their pipe instead."""
    return False


def set_low_priority() -> bool:
    """Put this process below normal priority, so the game gets the CPU before the app's calculations do.
    Workers inherit the niceness. Whether the OS did. Unlike Windows this adds to the current niceness."""
    nice = getattr(os, "nice", None)
    if nice is None:
        return False
    try:
        nice(LOW_PRIORITY_NICE)
    except OSError:
        return False
    return True


def priority_class() -> int:
    """This process's niceness, which `set_low_priority` raises, or 0 if the OS won't say."""
    getpriority = getattr(os, "getpriority", None)
    if getpriority is None:
        return 0
    return getpriority(getattr(os, "PRIO_PROCESS", 0), 0)


def _process_start(pid: int) -> str | None:
    """A process's start time from /proc, to tell a reused pid apart from the one watched. None off Linux or
    once it's gone."""
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19]
    except (OSError, IndexError):
        return None


def exited(pid: int) -> Callable[[], bool]:
    """A check that's True once process `pid` has exited. On macOS the kqueue event is registered now, so a
    reused pid can't fool it; where kqueue isn't available the process's start time is checked too."""
    libc = _libc()
    kqueue, kevent = getattr(libc, "kqueue", None), getattr(libc, "kevent", None)
    queue = -1
    if kqueue is not None and kevent is not None:
        kqueue.restype, kqueue.argtypes = ctypes.c_int, []
        kevent.restype, kevent.argtypes = ctypes.c_int, [
            ctypes.c_int, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p]
        queue = kqueue()
        if queue >= 0:
            event = _Kevent(ident=pid, filter=EVFILT_PROC, flags=EV_ADD, fflags=NOTE_EXIT)
            if kevent(queue, ctypes.byref(event), 1, None, 0, None) < 0:
                os.close(queue)
                queue = -1
    if queue >= 0:
        assert kevent is not None
        def done() -> bool:
            event = _Kevent()
            return kevent(queue, None, 0, ctypes.byref(event), 1, None) > 0 and bool(event.fflags & NOTE_EXIT)
        return done
    start = _process_start(pid)
    def checked() -> bool:
        try:
            os.kill(pid, 0)
        except (ProcessLookupError, OverflowError):
            return True
        except PermissionError:
            return False
        return start is not None and _process_start(pid) != start
    return checked


def claim_instance(name: str) -> bool:
    """Whether this is the only app holding `name`; if so, an flock is held on a lock file beside the state
    file's hash until the app exits (the OS drops it however the app ends). Otherwise it's let go at once."""
    path = Path(tempfile.gettempdir()) / f"calculatro-{hashlib.sha256(name.encode()).hexdigest()[:16]}.lock"
    try:
        descriptor = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
    except OSError:
        return True  # can't tell; better to run twice than not at all
    flock = getattr(_libc(), "flock", None)
    if flock is None:
        os.close(descriptor)
        return True
    flock.restype, flock.argtypes = ctypes.c_int, [ctypes.c_int, ctypes.c_int]
    if flock(descriptor, LOCK_EX | LOCK_NB) != 0:
        os.close(descriptor)
        return False
    _mutexes.append(descriptor)
    return True
