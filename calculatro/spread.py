"""A best-discard search spread over the worker processes (pool.ProcessRunner), a choice's odds to each.

The search is search.py's, in its steps: one task lays it out (`search.plan`), then each choice's odds are a
task of their own (`search.choice_odds`), as many side by side as there are workers, and the app picks the best
as they come in (`search.settle`). Which odds to work out next, and which aren't needed any more, is up to
`search.Standings`, as in one process. So the answer is the same: the odds are exact, the best choices are all
those whose odds equal the best (or keeping the hand alone), and a choice is only left out once its bounds say
it can't be one of them, which doesn't depend on the order they're found in.
"""

import itertools
import math
import queue
import time
from fractions import Fraction
from typing import cast

from . import search, tasks
from .cards import CardQuery
from .hands import Target, get_target
from .pool import Future, Runner
from .state import GameState
from .worker import LIMITS, MEMORY, TIME, Control, Limits, TooSlow

_numbers = itertools.count(1)


class _GivenUp(Exception):
    """The search has reached a limit (`limit`: worker.TIME or MEMORY)."""

    def __init__(self, limit: str):
        super().__init__(limit)
        self.limit = limit


def best_discards(runner: Runner, state: GameState, row: Target | CardQuery, control: Control,
                  limits: Limits = LIMITS) -> search.Search | TooSlow:
    """The best discards for `row`'s target hand or card query, given up as `tasks.search_within` is: after
    `limits.search`, counted from when a worker starts its first task, sooner once its pace says it can't
    finish by then (`search.Pace`, with its choices side by side), or at the memory limit, and then
    answered from estimates if it can be. With a runner that has no worker processes (its `width` 1), it's
    one task, `tasks.BestDiscard`. Raises engine.Cancelled once `control` is cancelled.

    A task stopped at the memory limit is tried again, with one fewer of the search's tasks side by side
    from then on, since each worker keeps what the engine shares between the choices (engine.Reuse) for
    itself. With one left, the search is given up for memory.
    """
    if runner.width < 2:
        return runner.submit(tasks.BestDiscard(state, row, limits), control, tasks.SEARCH).result()
    return _Spread(runner, state, row, control, limits).run()


class _Spread:
    def __init__(self, runner: Runner, state: GameState, row: Target | CardQuery, control: Control,
                 limits: Limits):
        self.runner, self.state, self.row, self.control, self.limits = runner, state, row, control, limits
        self.number = next(_numbers)  # the search's, for what its workers keep between its tasks
        self.most = runner.width  # tasks side by side
        self.done: queue.SimpleQueue[Future] = queue.SimpleQueue()
        self.flying: dict[Future, object] = {}  # each task running or waiting, and what it's for
        self.first: Future | None = None
        self.deadline: float | None = None
        self.laid: search.Plan | None = None
        self.standings: search.Standings | None = None
        self.pace = search.Pace()  # of the choices' tasks
        self.choices: set[Future] = set()  # those tasks, running or waiting

    def run(self) -> search.Search | TooSlow:
        try:
            try:
                return self.find()
            except _GivenUp as stopped:
                self.drop(list(self.flying))
                return self.estimate(TooSlow(stopped.limit))
        finally:
            self.drop(list(self.flying))
            self.runner.release(self.number)

    # --- Tasks ---------------------------------------------------------------------------------------

    def start(self, task: tasks.Task, what: object) -> None:
        future = self.runner.submit(task, self.control, tasks.SEARCH)
        if self.first is None:
            self.first = future
        if isinstance(task, tasks.Choice):
            self.choices.add(future)
        self.flying[future] = what
        future.then(self.done.put)

    def drop(self, futures: list[Future]) -> None:
        for future in futures:
            del self.flying[future]
            self.choices.discard(future)
            future.cancel()

    def next(self) -> tuple[object, object]:
        """The next task to finish: what it was for, and its result, or MEMORY if it was stopped for that with
        others beside it (it's to be started again). Raises _GivenUp at a limit, and what the task raised."""
        while True:
            self.set_deadline()
            wait = 0.05 if self.deadline is None else self.deadline - time.monotonic()
            if wait <= 0 or self.overdue():
                raise _GivenUp(TIME)
            try:
                future = self.done.get(timeout=min(wait, tasks.PACE_EVERY))
            except queue.Empty:
                continue
            if self.deadline is None and self.set_deadline() <= time.monotonic():
                raise _GivenUp(TIME)  # the first task started and the limit passed while waiting for it
            if future not in self.flying:
                continue  # dropped
            found = future.result()
            what = self.flying.pop(future)
            if future in self.choices:
                self.choices.discard(future)
                if not isinstance(found, TooSlow):
                    self.pace.done, self.pace.spent = self.pace.done + 1, self.pace.spent + future.seconds
            if not isinstance(found, TooSlow):
                return what, found
            if found.limit != MEMORY or self.most <= 1:
                raise _GivenUp(found.limit)
            self.most -= 1
            self.runner.release(self.number)  # what the workers kept for it is what filled the memory
            return what, MEMORY

    def overdue(self) -> bool:
        """Whether the search's pace says it can't finish by its deadline (`search.Pace.overdue`)."""
        if self.deadline is None:
            return False
        now = time.monotonic()
        self.pace.running = {f: f.started for f in self.choices if f.started is not None and not f.done()}
        return self.pace.overdue(now - (self.deadline - self.limits.search), self.limits.search, now, self.most)

    def set_deadline(self) -> float:
        """The search's deadline, set once its first task has started (or finished); inf until then."""
        first = self.first
        assert first is not None  # it's asked once a task has started
        if self.deadline is None and (first.started is not None or first.done()):
            self.deadline = (first.started or time.monotonic()) + self.limits.search
        return math.inf if self.deadline is None else self.deadline

    def alone(self, task: tasks.Task) -> object:
        """The result of `task`, with none beside it."""
        while True:
            self.start(task, None)
            _, found = self.next()
            if found is not MEMORY:
                return found

    def choice(self, ask: search.Ask, laid: search.Plan, standings: search.Standings) -> tasks.Choice:
        hand, js = ask
        return tasks.Choice(self.state, self.row if hand is None else get_target(hand), laid.discards[js[0]],
                            self.limits.search, self.number, standings.misses(ask))

    # --- The search ----------------------------------------------------------------------------------

    def find(self) -> search.Search:
        state, row, seconds = self.state, self.row, self.limits.search
        # The tasks' results are as tasks.py's run functions return them.
        laid = self.laid = cast(search.Plan, self.alone(tasks.SearchPlan(state, row, seconds, self.number)))
        standings = self.standings = laid.standings(row)
        self.pace.left = standings.left
        if isinstance(row, CardQuery):
            keys: list[object] | None = list(range(len(laid.choices)))
        elif standings.hands:
            # The choices' keys for all the hands together are worked out beside each one's odds.
            standings.add_hands(laid.keys)
            keys = cast(list[object] | None, self.work_out(
                laid, standings, tasks.RelabelKeys(state, row, laid.discards, seconds, self.number)))
        else:
            keys = laid.keys[row.name]
        if keys is not None:
            standings.add_row(keys)
            self.work_out(laid, standings)
        return search.settle(state, laid, *standings.best(), self.runner.session)

    def work_out(self, laid: search.Plan, standings: search.Standings, beside: tasks.Task | None = None) -> object:
        """Works out all the odds `standings` asks for, `most` side by side, and the task `beside` among them,
        whose result it returns: None if it was dropped, with the search already settled."""
        result: object = None
        while True:
            while len(self.flying) < self.most:
                if beside is not None:
                    self.start(beside, beside)
                    beside = None
                elif (ask := standings.next()) is not None:
                    self.start(self.choice(ask, laid, standings), ask)
                else:
                    break
            if not self.flying:
                return result
            what, found = self.next()
            if isinstance(what, tasks.RelabelKeys):
                if found is MEMORY:
                    beside = what
                else:
                    result = found
            elif found is MEMORY:
                standings.again(cast(search.Ask, what))
            else:
                standings.record(cast(search.Ask, what), cast(Fraction | None, found))
            # What's running may not be needed any more, with what was just found.
            self.drop([future for future, what in self.flying.items()
                       if not (standings.undecided() if isinstance(what, tasks.RelabelKeys)
                               else standings.wanted(cast(search.Ask, what)))])

    def estimate(self, stopped: TooSlow) -> search.Search | TooSlow:
        """What the search given up on answers: from estimates of the choices that could be best, if it
        had got as far as its choices."""
        if self.laid is None or self.standings is None:
            return stopped
        seconds = self.limits.search_estimate
        estimated = self.runner.submit(tasks.EstimatedBest(
            self.state, self.row, self.laid, self.standings, seconds, self.number),
            self.control, tasks.SEARCH).result()
        return tasks.given_up(stopped, estimated)
