"""The clock time limits go by, which stops while the computer sleeps (clock.py)."""

import time

from calculatro import clock
from calculatro.clock import GAP, Clock
from calculatro.worker import TIME, Control, Watchdog


class Source:
    now = 100.0

    def __call__(self) -> float:
        return self.now


def test_time_without_a_tick_is_left_out():
    source = Source()
    seen = Clock(source)
    seen.start()
    start = seen()
    source.now += GAP  # only busy
    assert seen.tick() == start + GAP
    source.now += 3600  # asleep: whoever reads it first finds out
    assert seen() == start + GAP
    source.now += 1
    assert seen() == seen.tick() == start + GAP + 1
    source.now += 3600
    assert seen.tick() == start + GAP + 1


def test_all_time_counts_with_nothing_ticking():
    source = Source()
    seen = Clock(source)
    start = seen()
    source.now += 60
    assert seen() == start + 60
    seen.start()  # the time before isn't a gap
    assert seen() == start + 60
    seen.start()  # two watchdogs: ticking until both have stopped
    seen.stop()
    source.now += 60
    assert seen() == start + 60
    seen.stop()
    source.now += 60
    assert seen() == start + 120


def test_a_sleep_uses_up_no_time_limit(monkeypatch):
    slept = [0.0]
    monkeypatch.setattr(clock.monotonic, "_source", lambda: time.monotonic() + slept[0])
    with Control(Watchdog(period=0.005)).limited(1.0) as attempt:
        time.sleep(0.1)  # the watchdog is ticking
        slept[0] = 3600.0
        time.sleep(0.2)
        assert not attempt.is_set()
        end = time.monotonic() + 10
        while not attempt.is_set() and time.monotonic() < end:
            time.sleep(0.005)
        assert attempt.reason == TIME  # the limit still holds afterwards
