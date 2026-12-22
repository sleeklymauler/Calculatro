"""The clock the app's time limits go by: `monotonic`, which stops while the computer sleeps."""

import threading
import time
from collections.abc import Callable

GAP = 2.0  # seconds between ticks that mean the process was stopped, not just busy (a tick comes every 20 ms)


class Clock:
    """`time.monotonic`, not counting the time this process was stopped: the computer asleep, or the process
    suspended. Otherwise a calculation running then would be out of time as soon as it carried on.

    It's told by ticks. While calculations with limits are running, their watchdog (worker.Watchdog) calls `tick`
    every few milliseconds, between `start` and `stop`; more than GAP seconds without one is time stopped, and
    left out. Whoever reads the clock first afterwards finds that, so no deadline is seen as passed before the
    next tick. With nothing ticking it can't tell, and counts all the time, as `time.monotonic` does.

    Each process has its own, so its times mean nothing in another (lengths of time do)."""

    def __init__(self, source: Callable[[], float] = time.monotonic):
        self._source = source
        self._lock = threading.Lock()
        self._ticking = 0  # how many watchdogs are
        self._last = 0.0  # the last tick, by `source`
        self._stopped = 0.0  # the seconds left out so far

    def __call__(self) -> float:
        now = self._source()
        if self._ticking and now - self._last > GAP:
            return self.tick()
        return now - self._stopped

    def tick(self) -> float:
        with self._lock:
            now = self._source()
            if self._ticking and now - self._last > GAP:
                self._stopped += now - self._last  # before `_last`, which `__call__` reads first, without the lock
            self._last = now
            return now - self._stopped

    def start(self) -> None:
        with self._lock:
            if not self._ticking:
                self._last = self._source()
            self._ticking += 1

    def stop(self) -> None:
        with self._lock:
            self._ticking -= 1


monotonic = Clock()
