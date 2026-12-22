"""Background calculations, so the live view never waits on a slow one, and the
limits that stop a part of one taking too long or using too much memory."""

import threading
import time
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, cast

from .clock import monotonic
from .engine import Cancelled, gc_paused

# What stopped a part of a job besides the job being cancelled (`Attempt.reason`).
TIME = "time"
MEMORY = "memory"
REPLACED = "replaced"  # Job.cancel's reason by default: a new state


@dataclass(frozen=True)
class Limits:
    """How long the parts of the app's calculations may take, in seconds."""
    quick: float = 0.25  # each odds value's first try, just under the mod's patience (0.3 s)
    approx: float = 1.0  # an estimate of each value its first try found slow
    quick_pass: float = 1.0  # first tries that ran out, in all, before each value found slow is estimated at once
    exact: float = 30.0  # each odds value's last try, after every other value's first
    search: float = 30.0  # a best-discard search
    search_estimate: float = 5.0  # a search given up on, answering from estimates
    # More for an estimate that first builds the sampler of deals it draws from (engine.deals_unbuilt), once a
    # session: about 2 s for The House's first hand sorted both ways, which would leave none of `approx` to draw.
    deals: float = 10.0


LIMITS = Limits()


@dataclass(frozen=True)
class TooSlow:
    """A calculation given up on: `limit` (TIME or MEMORY) stopped it. `crowded`, for MEMORY: others were
    running when it was stopped, so the memory may have been theirs (`Watchdog`). Equality ignores it."""
    limit: str
    crowded: bool = field(default=False, compare=False)


class Attempt:
    """A part of a job run with limits (`Control.limited`). Like an Event for the
    engine (`is_set`), set once its job is cancelled or a limit is reached;
    `reason` says which: TIME, MEMORY, or the job's reason (`Job.cancel`)."""

    def __init__(self, seconds: float):
        self.deadline = monotonic() + seconds
        self.reason: str | None = None
        self.crowded = False  # stopped for memory with others running (`Watchdog`)
        self._event = threading.Event()
        self._lock = threading.Lock()

    def is_set(self) -> bool:
        return self._event.is_set()

    def stop(self, reason: str) -> None:
        """Stops it, unless it's stopped already (the first reason stands)."""
        with self._lock:
            if not self._event.is_set():
                self.reason = reason
                self._event.set()


class Watchdog:
    """The thread that stops attempts (`Attempt.stop`): each one at its
    deadline (TIME, by a clock that stops while the computer sleeps, which it
    keeps ticking: clock.Clock), and those running while the app uses more than
    `memory_limit` bytes (MEMORY), `memory` being a reading of what it uses,
    its worker processes included (pool.ProcessRunner).

    Over the limit, it stops the attempts of one process: the one that has
    grown most (`grown`, which a task in a worker process has: see
    pool.ProcessRunner). The attempts running in the app itself are one
    process, so with no workers it stops every one.

    Python gives the memory back as a stopped calculation unwinds, which takes
    a moment (0.4 s for 2 GB). Attempts started meanwhile, as when another job
    starts its next one, would be stopped for the memory of the one before,
    so after stopping some it waits until the memory has fallen below the
    limit, or `grace` seconds have passed, before it stops any for memory
    again. (The second is in case it never sees the memory fall: the next
    attempt may use as much again before it looks.) If the memory hasn't fallen
    by then, a worker process whose task it stopped is ended (`shed`), which
    frees its memory at once, before any more are stopped.

    An attempt stopped for memory while others were running, in the app or
    any worker process, is marked `crowded`: what filled the memory may have
    been theirs, so it's worth trying once more (report._Builder).
    """

    def __init__(self, memory: Callable[[], int] | None = None, memory_limit: int = 0, period: float = 0.02,
                 grace: float = 2.0):
        self.memory, self.memory_limit, self.period, self.grace = memory, memory_limit, period, grace
        self._attempts: set[Attempt] = set()
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None
        self._freeing: float | None = None  # when it last stopped attempts for memory, until the memory falls
        self._stopped: list[Any] = []  # those attempts

    def watch(self, attempt: Attempt) -> None:
        with self._lock:
            self._attempts.add(attempt)
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name="watchdog", daemon=True)
                self._thread.start()
        self._wake.set()

    def unwatch(self, attempt: Attempt) -> None:
        with self._lock:
            self._attempts.discard(attempt)

    def check(self) -> None:
        """Stops the attempts over a limit now (the thread does this every `period`)."""
        with self._lock:
            attempts = list(self._attempts)
        now = monotonic()
        for attempt in attempts:
            if now >= attempt.deadline:
                attempt.stop(TIME)
        if self.memory is None or not self.memory_limit:
            return
        if self.memory() <= self.memory_limit:
            self._freeing, self._stopped = None, []
        elif self._freeing is None or now >= self._freeing + self.grace:
            stopped, self._stopped = self._stopped, []
            if any([shed() for a in stopped if (shed := getattr(a, "shed", None)) is not None]):
                return  # a process was ended: look at the memory again before stopping more
            running = self._running(attempts)
            self._stopped = self._largest(running)
            for attempt in self._stopped:
                attempt.crowded = len(running) > 1
                attempt.stop(MEMORY)
            if self._stopped:
                self._freeing = now

    @staticmethod
    def _running(attempts: list[Any]) -> list[tuple[int | None, Any]]:
        """The attempts running now, each with how much its process has grown: those in the app, which don't
        say (None), and the tasks worker processes are running (`grown`), not those waiting for one."""
        running: list[tuple[int | None, Any]] = []
        for attempt in attempts:
            if not hasattr(attempt, "grown"):
                running.append((None, attempt))
            elif (grown := attempt.grown()) is not None:
                running.append((grown, attempt))
        return running

    @staticmethod
    def _largest(running: list[tuple[int | None, Any]]) -> list[Any]:
        """Of those running (`_running`), the attempts of the process that has grown most: each worker
        process's task is its own, and those in the app are one, the largest only if alone."""
        remote = [(grown, a) for grown, a in running if grown is not None]
        if not remote:
            return [a for _, a in running]
        return [max(remote, key=lambda found: found[0])[1]]

    def _run(self) -> None:
        monotonic.start()
        while True:
            with self._lock:
                idle = not self._attempts
                if idle:
                    self._wake.clear()
            if idle:
                monotonic.stop()
                self._wake.wait()
                monotonic.start()
                continue
            monotonic.tick()
            self.check()
            time.sleep(self.period)


class Control:
    """What a job's function is given: like an Event for the engine (`is_set`, once
    the job is cancelled), parts with limits (`limited`), and a way to say how
    far it has got (`progress`)."""

    def __init__(self, watchdog: Watchdog | None = None):
        self.reason: str | None = None
        self.latest: Any = None  # the last progress reported
        self.updates = 0  # how many times it has been
        self._event = threading.Event()
        self._attempts: set[Attempt] = set()
        self._lock = threading.Lock()
        self._watchdog = watchdog

    def is_set(self) -> bool:
        return self._event.is_set()

    def wait(self, timeout: float | None = None) -> bool:
        return self._event.wait(timeout)

    def cancel(self, reason: str = REPLACED) -> None:
        with self._lock:
            if self._event.is_set():
                return
            self.reason = reason
            self._event.set()
            attempts = list(self._attempts)
        for attempt in attempts:
            attempt.stop(reason)

    def stop_attempts(self, reason: str) -> None:
        """Stop the attempts running now for a limit (`reason`: TIME or MEMORY), as the watchdog does: the job
        itself isn't cancelled. A worker process does this when the app finds the memory limit reached."""
        with self._lock:
            attempts = list(self._attempts)
        for attempt in attempts:
            attempt.stop(reason)

    def attach(self, attempt: Any) -> None:
        """Have `attempt` stopped (its `stop(reason)`) with the job, or by the watchdog over the memory limit,
        until it's detached: a task running in a worker process (pool.ProcessRunner), which has no deadline
        here (its `deadline` is never). One attached to a cancelled job is stopped at once."""
        with self._lock:
            reason = (self.reason or REPLACED) if self._event.is_set() else None
            self._attempts.add(attempt)
        if self._watchdog is not None:
            self._watchdog.watch(attempt)
        if reason is not None:
            attempt.stop(reason)

    def detach(self, attempt: Any) -> None:
        if self._watchdog is not None:
            self._watchdog.unwatch(attempt)
        with self._lock:
            self._attempts.discard(attempt)

    @contextmanager
    def limited(self, seconds: float) -> Generator[Attempt]:
        """An attempt at a part of the job, stopped after `seconds`, or when the
        app uses too much memory (with a watchdog), or the job is cancelled."""
        attempt = Attempt(seconds)
        with self._lock:
            if self._event.is_set():
                attempt.stop(self.reason or REPLACED)
            self._attempts.add(attempt)
        if self._watchdog is not None:
            self._watchdog.watch(attempt)
        try:
            yield attempt
        finally:
            if self._watchdog is not None:
                self._watchdog.unwatch(attempt)
            with self._lock:
                self._attempts.discard(attempt)

    def progress(self, value: Any) -> None:
        self.latest, self.updates = value, self.updates + 1


def limited[T](cancel: Control | threading.Event | None, seconds: float, fn: Callable[[Any], T]) -> T | TooSlow:
    """`fn(cancel)` stopped after `seconds` or at the memory limit, when `cancel` is
    a job's Control: its result, or TooSlow if a limit stopped it. Raises
    Cancelled if the job was cancelled. Anything else as `cancel` sets no limits."""
    if not isinstance(cancel, Control):
        return fn(cancel)
    with cancel.limited(seconds) as attempt:
        try:
            return fn(attempt)
        except Cancelled:
            if attempt.reason in (TIME, MEMORY) and not cancel.is_set():
                return TooSlow(attempt.reason, crowded=attempt.reason == MEMORY and attempt.crowded)
            raise


class Job[T]:
    """Runs `fn(control)` on a daemon thread (see Control).

    `fn` should raise engine.Cancelled once `control` is set (the engine does).
    A cancelled job finishes without a result; its thread exits on its own soon after.
    """

    def __init__(self, fn: Callable[[Control], T], watchdog: Watchdog | None = None):
        self.control = Control(watchdog)
        self._done = threading.Event()
        self._result: T | None = None
        self._error: BaseException | None = None
        threading.Thread(target=self._run, args=(fn,), name="job", daemon=True).start()

    def _run(self, fn: Callable[[Control], T]) -> None:
        try:
            with gc_paused():  # its passes would land between two checks of `control` (engine.gc_paused)
                self._result = fn(self.control)
        except Cancelled:
            pass
        except BaseException as e:  # re-raised to the caller by result()
            self._error = e
        finally:
            self._done.set()

    def cancel(self, reason: str = REPLACED) -> None:
        self.control.cancel(reason)

    @property
    def cancelled(self) -> bool:
        return self.control.is_set()

    def wait(self, timeout: float | None = None) -> bool:
        """Whether the job finished (or was cancelled) within `timeout` seconds."""
        return self._done.wait(timeout)

    def result(self) -> T:
        """The finished job's result; raises its error if it failed."""
        if not self._done.is_set():
            raise RuntimeError("job still running")
        if self._error is not None:
            raise self._error
        if self.cancelled:
            raise Cancelled
        return cast(T, self._result)  # None only for a job that returns None
