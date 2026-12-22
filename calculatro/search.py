"""The discards that give the best odds of reaching a target after one draw.

Every discard the game allows is compared with keeping the hand, for this
discard and draw only (no looking ahead to later discards or hands). Hand
cards that the target can't tell apart give the same odds wherever they are,
so the search only enumerates how many to discard of each group of them
(_groups), evaluating one discard per choice. Choices that are the same up to
relabelling ranks or suits share their odds (_relabelled), and for several
hands the odds of each bound those of any of them, which rules out most
choices (Standings). Once odds of 1 are found, one draw that misses rules
a choice out (engine.can_miss). The engine's work is shared between the discards
(engine.Reuse), since they all draw from the same unseen cards. The best
choices are then expanded into concrete discards, one for each distinct set
of cards the player could throw away (identical cards are one), ordered by
Search.options. Keeping the hand wins every tie: a discard is only worth
spending if it does better (_keep_if_tied). So keeping is worked out first,
and a hand certain to hold the target already needs nothing else.

Card queries (best_card_discards) only look at whether each kept card
matches, so their groups are matching, non-matching and face-down cards,
and every choice of counts is simply evaluated.

A face-down card the hand's sorts tell about (`Card.latent`) has a place of
its own in them, so it's a group of its own, and discards aren't relabelled:
which face-down card is thrown away matters (docs/probability-model.md).

A search records what it has found as it goes (Progress), so that one given
up on can still answer from estimates of the choices that could be best
(estimated_best).
"""

from collections import deque
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, replace
from fractions import Fraction
from functools import partial
from itertools import product
from random import Random

from .cards import CardQuery
from .clock import monotonic
from .engine import (
    CancelFlag,
    Cancelled,
    Estimate,
    Reuse,
    Session,
    SharedDeals,
    can_miss,
    estimate_cards,
    estimate_discard,
    evaluate_cards,
    evaluate_discard,
    rules_after,
    shared_cards,
    shared_discards,
    with_usable_evidence,
)
from .hands import ClassKey, Target, bell_matters, card_key, get_target, relabelling
from .rules import Rules
from .state import Card, GameState


@dataclass(frozen=True)
class Estimated:
    """How a search given up on answered from estimates (estimated_best):
    the best option's odds are likely `low` to `high` (certainly, if they're
    equal), from estimates of final hands drawn at random if `draws`, else of
    deals of the face-down cards. `limit` is what stopped the exact search
    (worker.TIME or MEMORY), once the caller says."""
    low: Fraction
    high: Fraction
    draws: bool
    limit: str | None = None


@dataclass(frozen=True)
class Search:
    # Hand indices to discard, one list per option, best first: fewest cards,
    # then keeping the higher ranks, then the leftmost cards. [] keeps the hand.
    options: list[list[int]]
    probability: Fraction  # an estimate's, if `estimated`
    estimated: Estimated | None = None  # the options are the best by estimates, not certainly the best


def _keep_if_tied(winners: list[tuple[int, ...] | None]) -> list[tuple[int, ...] | None]:
    """The choices to answer with, of those tied for the best odds: keeping the
    hand alone if it's one of them (None), since a discard that does no better
    is wasted. Without this a target that can't be made (0% whatever is thrown
    away) answered with every distinct discard, hundreds of them."""
    return [None] if None in winners else winners


type Estimator = Callable[[list[int], CancelFlag | None, float], Estimate | Fraction]


KEEP = 0  # the index of keeping the hand in a search's `choices`

# Odds for a search to work out: of one of its several hands, by name, or of its whole row (None), for choices
# (indices) that have the same odds of it.
type Ask = tuple[str | None, list[int]]


class Standings:
    """What a search has found of its choices' odds, which odds to work out next, and which choices can still
    be the answer. Both ways to run a search go by it: in one process (_find), and spread over several
    (spread.py), which works out several at a time, so odds can be recorded in any order.

    Each choice has bounds on its odds that are certain (`lows`, `highs`), and its exact odds once they're known
    (`exact`); `out` are those found to be below 1 with 1 found for another. A choice can't be the answer once
    its upper bound is below the highest lower bound of any (`bar`), or no higher than keeping the hand's lower
    bound, since keeping wins a tie.

    Keeping the hand is asked for first. For several hands (`hands`, their names) each one's odds come next
    (`add_hands`): the odds of any of them are at least each one's and at most their sum (or 1), and each hand
    alone is much quicker to work out than all together. Then the row's own (`add_row`), by upper bound, highest
    first, of only the choices that can still be the answer, and not even of those whose bounds meet."""

    def __init__(self, count: int, hands: Sequence[str] = ()) -> None:
        self.hands = tuple(hands) if len(hands) > 1 else ()
        self.lows, self.highs = [Fraction(0)] * count, [Fraction(1)] * count
        self.exact: dict[int, Fraction] = {}
        self.out: set[int] = set()
        self.bar = Fraction(0)
        self._alone: list[dict[str, Fraction]] = [{} for _ in range(count)]  # each choice's odds of each hand
        self._waiting: deque[Ask] = deque((hand, [KEEP]) for hand in self.hands or (None,))

    def add_hands(self, keys: dict[str, list[object]]) -> None:
        """Ask for every choice's odds of each hand, once for those with the same key (Plan.keys)."""
        asks: list[Ask] = [(hand, js) for hand in self.hands for js in self._alike(keys[hand], range(len(self.lows)))]
        self._waiting.extend(sorted(asks, key=lambda ask: ask[1][0]))  # choice by choice

    def add_row(self, keys: list[object]) -> None:
        """Ask for the row's odds of the choices that can still be the answer, once for those with the same key.
        For several hands, once each one's odds are recorded."""
        if self.hands:
            self._waiting.append((None, [KEEP]))
        js = sorted(filter(self.open, range(len(self.lows))), key=lambda j: -self.highs[j])
        self._waiting.extend((None, alike) for alike in self._alike(keys, js))

    @staticmethod
    def _alike(keys: list[object], js: Iterable[int]) -> list[list[int]]:
        """`js` but for keeping the hand, which is asked for by itself, in groups with the same key."""
        groups: dict[object, list[int]] = {}
        for j in js:
            if j != KEEP:
                groups.setdefault(keys[j], []).append(j)
        return list(groups.values())

    def next(self) -> Ask | None:
        """The next odds to work out; None if there are none for now."""
        while self._waiting:
            ask = self._waiting.popleft()
            if self.wanted(ask):
                return ask
        return None

    def again(self, ask: Ask) -> None:
        """Ask for these odds again, next: working them out was stopped."""
        self._waiting.appendleft(ask)

    def misses(self, ask: Ask) -> bool:
        """Whether finding that the odds are below 1 is enough (choice_odds' `miss`)."""
        return ask[0] is None and self.bar == 1

    def record(self, ask: Ask, p: Fraction | None) -> None:
        """The odds asked for are `p`, or below 1, if that was enough (None)."""
        hand, js = ask
        for j in js:
            if p is None:
                self.out.add(j)
            elif hand is None:
                self._settle(j, p)
            elif j not in self.exact:
                self._bound(j, hand, p)

    def _settle(self, j: int, p: Fraction) -> None:
        self.exact[j] = self.lows[j] = self.highs[j] = p
        self.bar = max(self.bar, p)

    def _bound(self, j: int, hand: str, p: Fraction) -> None:
        alone = self._alone[j]
        alone[hand] = p
        self.lows[j] = max(self.lows[j], p)
        self.bar = max(self.bar, p)
        if len(alone) == len(self.hands):
            self.highs[j] = min(Fraction(1), sum(alone.values(), Fraction(0)))
        if self.lows[j] == self.highs[j]:
            self._settle(j, self.lows[j])
        elif j == KEEP and len(alone) == len(self.hands) and self.highs[j] == 1:
            # Keeping the hand may be certain, which would be the answer, and no bound can rule it out.
            self._waiting.appendleft((None, [KEEP]))

    def possible(self, j: int) -> bool:
        """Whether choice j can still be the answer."""
        return (j not in self.out and self.highs[j] >= self.bar
                and (j == KEEP or self.highs[j] > self.lows[KEEP]))

    def open(self, j: int) -> bool:
        """Whether choice j can still be the answer, and its exact odds aren't known."""
        return j not in self.exact and self.possible(j)

    def undecided(self) -> bool:
        """Whether any choice's odds are still needed."""
        return any(map(self.open, range(len(self.lows))))

    def wanted(self, ask: Ask) -> bool:
        """Whether the odds asked for are still needed."""
        return any(map(self.open, ask[1]))

    def left(self) -> int:
        """How many odds are still to be started in the step it's on (Pace.left)."""
        # With 1 found, a miss rules a choice out, and is usually quick to find.
        return sum(self.wanted(ask) and not self.misses(ask) for ask in self._waiting)

    def best(self) -> tuple[list[int], Fraction]:
        """The choices with the best odds, and those odds, once nothing is left to work out."""
        best = max(self.exact.values())
        return [j for j, p in self.exact.items() if p == best], best


class Progress:
    """What a search has found so far, filled in as it goes, for
    estimated_best: how it's laid out (`laid`), what's known of its choices'
    odds (`standings`), how to estimate a choice's odds in about so many
    seconds (`estimate`; exact where they're quick), and how to estimate many
    from the same deals of the face-down cards the hand's sorts tell about
    (`shared`, engine.SharedDeals)."""

    def __init__(self) -> None:
        self.state: GameState | None = None
        self.laid: Plan | None = None
        self.standings: Standings | None = None
        self.estimate: Estimator | None = None
        self.shared: Callable[[list[list[int]]], SharedDeals] | None = None
        self.pace = Pace()

    def start(self, state: GameState, laid: Plan, standings: Standings, estimate: Estimator,
              shared: Callable[[list[list[int]]], SharedDeals] | None = None) -> None:
        self.state, self.laid, self.standings = state, laid, standings
        self.estimate, self.shared = estimate, shared


PACE_FROM = 3.0  # seconds into a search before its pace is judged (Pace.overdue)
PACE_SLACK = 1.5  # a search is given up early once it would take this many times its time limit


class Pace:
    """How fast a search's odds are being worked out, so that one that clearly can't finish within its time
    limit is given up early (`overdue`), and answers from estimates at once instead of after the limit.

    The search fills it in as it goes: how many of its engine calls have finished (`done`) and the seconds
    they took (`spent`), when each one running now started (`running`, by monotonic time), and how many are
    still to come in the step it's on (`left`). That count can be too high, by choices a bound found later
    would rule out, and too low, by the steps after (for several hands, their union's odds). Over every
    benchmark search that finishes, assuming three times as many left still gives none up."""

    def __init__(self) -> None:
        self.done = 0
        self.spent = 0.0
        self.running: dict[object, float] = {}
        self.left: Callable[[], int] = lambda: 0

    def overdue(self, elapsed: float, limit: float, now: float, width: int = 1) -> bool:
        """Whether the search, `elapsed` seconds in, would take more than PACE_SLACK times its time limit
        (`limit`) at its pace so far, with `width` of its calls side by side. Each call running counts as
        if it finished now, so one that never finishes is enough. Not before PACE_FROM seconds, so that a
        few calls can't decide it."""
        if elapsed < PACE_FROM:
            return False
        running = [now - started for started in self.running.values()]
        calls = self.done + len(running)
        if not calls:
            return False
        each = (self.spent + sum(running)) / calls
        return elapsed + self.left() * each / max(1, width) > PACE_SLACK * limit

    def timing[T](self, call: Callable[[], T]) -> T:
        """`call()`, counted as one of the search's calls."""
        token = object()
        self.running[token] = started = monotonic()
        try:
            found = call()
        finally:
            del self.running[token]
        self.done, self.spent = self.done + 1, self.spent + monotonic() - started
        return found


def best_discards(state: GameState, target: Target, cancel: CancelFlag | None = None,
                  progress: Progress | None = None, session: Session | None = None) -> Search:
    """The discards (or keeping the hand) with the best odds of reaching `target`.

    Discards hold at most `state.select_limit` cards, and with Cerulean Bell
    always the forced card. Without discards left, a hand played to throw cards
    away does the same, as long as another hand is left to play after it
    (`can_redraw`); otherwise only keeping is an option.
    Keeping the hand wins a tie (_keep_if_tied).
    Raises engine.Cancelled soon after `cancel` is set, with what it has
    found by then in `progress`. `session`: see engine.Session.
    """
    return _find(state, target, cancel, progress, session)


def best_card_discards(state: GameState, query: CardQuery, cancel: CancelFlag | None = None,
                       progress: Progress | None = None, session: Session | None = None) -> Search:
    """The discards (or keeping the hand) with the best odds of a final hand
    satisfying `query`, under the same rules as best_discards (keeping the hand
    winning a tie).

    The odds only look at whether a kept card matches the query (under each
    set of rules it may be judged under, `_rule_sets`), or that it's face
    down, so those are the groups whose counts are enumerated.
    Raises engine.Cancelled soon after `cancel` is set, with what it has found
    by then in `progress`. `session`: see engine.Session.
    """
    return _find(state, query, cancel, progress, session)


def _find(state: GameState, row: Target | CardQuery, cancel: CancelFlag | None, progress: Progress | None,
          session: Session | None) -> Search:
    """best_discards or best_card_discards, by what `row` is: the search in one process, one choice at a time."""
    session, progress = session or Session(), progress or Progress()
    state = with_usable_evidence(state, cancel, session)
    laid = _lay_out(state, row)
    standings = laid.standings(row)
    progress.start(state, laid, standings, _estimator(state, row, session), _sharer(state, row, session))
    pace, reuse = progress.pace, Reuse(state.hand)  # every discard draws from the same pool
    pace.left = standings.left

    def work_out() -> None:
        while (ask := standings.next()) is not None:
            if cancel is not None and cancel.is_set():
                raise Cancelled
            hand, js = ask
            goal, discard, miss = row if hand is None else get_target(hand), laid.discards[js[0]], standings.misses(ask)
            call = partial(choice_odds, state, goal, discard, cancel, reuse, session, miss)
            standings.record(ask, pace.timing(call))

    # Each step's keys are only worked out if the ones before haven't settled it. But with face-down cards, keeping
    # the hand can take seconds, and the pace has to know what's left after it: then it's the next step's first.
    if not any(c.hidden for c in state.hand):
        work_out()  # keeping the hand
    if standings.hands and standings.undecided():
        standings.add_hands({hand: relabel_keys(state, get_target(hand), laid.discards, cancel, session)
                             for hand in standings.hands})
        work_out()
    if standings.undecided():
        standings.add_row(relabel_keys(state, row, laid.discards, cancel, session) if isinstance(row, Target)
                          else list(range(len(laid.choices))))
        work_out()
    return settle(state, laid, *standings.best(), session)


def _query_groups(state: GameState, query: CardQuery, forced: int | None) -> list[list[int]]:
    """Hand indices (bar the forced card) in groups whose cards a query's odds can't tell apart: by whether
    each matches, under each set of rules (`_rule_sets`), the face-down ones as in `_groups`."""
    rule_sets = _rule_sets(state)
    groups: dict[object, list[int]] = {}
    for i, c in enumerate(state.hand):
        if i != forced:
            group = _hidden_group(c) if c.hidden else tuple(query.filter.test(c, rules) for rules in rule_sets)
            groups.setdefault(group, []).append(i)
    return list(groups.values())


def _estimator(state: GameState, row: Target | CardQuery, session: Session) -> Estimator:
    """`Progress.estimate` for a search of `row`'s best discards."""
    if isinstance(row, Target):
        return lambda discard, cancel, seconds: estimate_discard(state, row, discard, cancel, seconds, session=session)

    def estimate(discard: list[int], cancel: CancelFlag | None, seconds: float) -> Estimate | Fraction:
        # Without the hand's sorts telling about face-down cards, a query's odds are quick.
        found = estimate_cards(state, row, discard, cancel, seconds, session)
        return found if found is not None else evaluate_cards(state, row, discard, cancel, session).probability
    return estimate


def _sharer(state: GameState, row: Target | CardQuery, session: Session) -> Callable[[list[list[int]]], SharedDeals]:
    """`Progress.shared` for a search of `row`'s best discards."""
    if isinstance(row, Target):
        return lambda discards: shared_discards(state, row, discards, session)
    return lambda discards: shared_cards(state, row, discards, session)


# --- A search's steps ------------------------------------------------------------------------------------
#
# `plan` lays the search out, `choice_odds` works out one choice's odds (any number of them side by side),
# Standings says which to work out, and `settle` turns the best choices into the search's result. _find runs
# them in one process, and spread.py over several, with the same answer, whatever order the choices are worked
# out in.

@dataclass(frozen=True)
class Plan:
    """How a search is laid out: its groups of hand cards, the forced card, each choice of how many to discard
    from each group (None keeps the hand) and a discard standing for it. For a target, `keys` has each
    choice's relabel key for the target, or for each of its hands if it has several, by name: choices with the
    same key have the same odds of that one (`_relabelled`)."""
    groups: list[list[int]]
    forced: int | None
    choices: list[tuple[int, ...] | None]
    discards: list[list[int]]
    keys: dict[str, list[object]]

    def standings(self, row: Target | CardQuery) -> Standings:
        """Its choices with nothing found of their odds of `row`, the search's."""
        return Standings(len(self.choices), row.hands if isinstance(row, Target) else ())


def _lay_out(state: GameState, row: Target | CardQuery) -> Plan:
    """The layout of the search for `row`'s best discards, without its keys. `state` is one with usable
    evidence (`with_usable_evidence`)."""
    forced = state.forced if state.bell else None
    limit = min(state.select_limit, len(state.hand)) if can_redraw(state) else 0
    budget = limit - (forced is not None)
    groups = _groups(state, row, forced) if isinstance(row, Target) else _query_groups(state, row, forced)
    choices: list[tuple[int, ...] | None] = [None]  # keeping the hand (KEEP)
    if budget >= 0:
        choices += [c for c in _counts([len(g) for g in groups], budget) if forced is not None or any(c)]
    return Plan(groups, forced, choices, [_representative(groups, counts, forced) for counts in choices], {})


def plan(state: GameState, row: Target | CardQuery, cancel: CancelFlag | None = None,
         session: Session | None = None) -> Plan:
    """The layout of the search for `row`'s best discards."""
    state = with_usable_evidence(state, cancel, session or Session())
    laid = _lay_out(state, row)
    if not isinstance(row, Target):
        return laid
    goals = [get_target(h) for h in row.hands] if len(row.hands) > 1 else [row]
    return replace(laid, keys={goal.name: relabel_keys(state, goal, laid.discards, cancel, session) for goal in goals})


def relabel_keys(state: GameState, target: Target, discards: list[list[int]], cancel: CancelFlag | None = None,
                 session: Session | None = None) -> list[object]:
    """Each discard's relabel key for `target`: two with the same key have the same odds of it."""
    state = with_usable_evidence(state, cancel, session or Session())
    relabelled = [_relabelled(state, target, rules, cancel) for rules in _rule_sets(state)]
    return [tuple(k(discard) for k in relabelled) for discard in discards]


def choice_odds(state: GameState, row: Target | CardQuery, discard: list[int], cancel: CancelFlag | None = None,
                reuse: Reuse | None = None, session: Session | None = None, miss: bool = False) -> Fraction | None:
    """The odds of `row` after discarding `discard`. With `miss`, odds of 1 have been found for another
    choice: None if this one's are below 1 (a draw that misses was found, `engine.can_miss`). `state` is one
    with usable evidence (`with_usable_evidence`), and `reuse` one for its hand, the same for all of a search's."""
    session = session or Session()
    if isinstance(row, CardQuery):
        return evaluate_cards(state, row, discard, cancel, session).probability
    if miss and can_miss(state, row, discard, Random(0), cancel=cancel, session=session):
        return None
    return evaluate_discard(state, row, discard, cancel, reuse, session).probability


def settle(state: GameState, laid: Plan, winners: list[int], best: Fraction, session: Session | None = None) -> Search:
    """The search's result: the choices `winners` (indices into the plan's), whose odds are `best`,
    keeping the hand alone if it's one of them (_keep_if_tied)."""
    hand = with_usable_evidence(state, None, session or Session()).hand
    return Search(_options(hand, laid, winners), best)


def _options(hand: list[Card], laid: Plan, winners: list[int]) -> list[list[int]]:
    """Search.options, for the choices `winners`."""
    chosen = _keep_if_tied([laid.choices[j] for j in winners])
    options = {tuple(sorted(o)) for counts in chosen for o in _expand(hand, laid.groups, counts, laid.forced)}
    return sorted((list(o) for o in options), key=lambda o: _order(hand, o))


def estimated_from(state: GameState, row: Target | CardQuery, laid: Plan, standings: Standings,
                   cancel: CancelFlag | None = None, seconds: float = 5.0, session: Session | None = None,
                   ) -> Search | None:
    """estimated_best, for a search spread over processes given up on, from what it had found of its choices."""
    session = session or Session()
    state = with_usable_evidence(state, cancel, session)
    progress = Progress()
    progress.start(state, laid, standings, _estimator(state, row, session), _sharer(state, row, session))
    return estimated_best(progress, cancel, seconds)


FIRST_SHARE = 0.02  # the most seconds each choice's first estimate gets (estimated_best)


def estimated_best(progress: Progress, cancel: CancelFlag | None = None, seconds: float = 5.0) -> Search | None:
    """The best discards by estimates, for a search given up on, from what it
    had found (`progress`); None if it hadn't got as far as the choices.

    Only the choices that can still be the answer count (Standings.possible):
    if keeping the hand is certain, that's the answer, and exact. Each is estimated
    (`Progress.estimate`, within its bounds) in rounds, each giving every
    choice twice the time the round before did. After each, those whose
    likely range falls below another's are dropped, and then all but the
    half of those estimated with the highest upper bounds (those known
    exactly cost nothing to keep, and keeping the hand stays to be compared),
    so each round takes about as long, until one is left or the next round
    wouldn't fit in about `seconds`.
    Those `Progress.shared` covers (where the hand's sorts tell about
    face-down cards) are estimated together in each round, from the same
    deals, in the time they'd have had between them.
    The best is the one with the highest likely lower bound (or exact odds),
    so that one estimated from a few lucky samples can't win. But keeping the
    hand, while it's still in the running, is the answer unless that lower
    bound is above keeping's likely upper bound: a discard has to be clearly
    better to be worth spending, as it has to be strictly better for the
    exact search (_keep_if_tied). Then, with every
    option alike in the cards it throws away (and those of choices tied with
    it exactly), and its range, which is only likely, so the answer is marked
    (`Search.estimated`). Unless every choice it looked at turned out quick to
    work out exactly (as card queries are): the answer is then exact.
    Raises engine.Cancelled soon after `cancel` is set.
    """
    state, laid, standings, estimate = progress.state, progress.laid, progress.standings, progress.estimate
    if state is None or laid is None or standings is None or estimate is None:
        return None
    deadline = monotonic() + seconds
    lows, highs, exact = standings.lows, standings.highs, dict(standings.exact)
    ranges = {j: (p, p) for j, p in exact.items()}  # likely ranges
    means: dict[int, Fraction] = dict(exact)
    open_ = [j for j in range(len(laid.choices)) if standings.possible(j)]
    draws, guessed = False, False
    per = min(FIRST_SHARE, seconds / 8 / max(1, len(open_)))
    guessing = any(j not in exact for j in open_)
    shared = progress.shared(laid.discards) if progress.shared is not None and guessing else None
    while True:
        todo = [j for j in open_ if j not in exact]
        covered = [j for j in todo if j in shared.covers] if shared is not None else []
        both = shared.run(covered, cancel, per * len(covered)) if shared is not None and covered else {}
        for j in todo:
            found = both.get(j) or estimate(laid.discards[j], cancel, per)
            if isinstance(found, Fraction):
                exact[j] = means[j] = found
                ranges[j] = found, found
                continue
            draws, guessed = draws or found.draws, True

            def within(x: float, j: int = j) -> Fraction:
                return min(max(Fraction(x).limit_denominator(10 ** 6), lows[j]), highs[j])
            ranges[j], means[j] = (within(found.low), within(found.high)), within(found.mean)
        best_low = max(ranges[j][0] for j in open_)
        open_ = [j for j in open_ if ranges[j][1] >= best_low]
        # Those known exactly cost nothing to keep; keeping the hand is what any discard must beat.
        guesses = [j for j in open_ if j not in exact and j != KEEP]
        if len(guesses) > 1:
            kept = sorted(guesses, key=lambda j: (ranges[j][1], means[j]), reverse=True)[:(len(guesses) + 1) // 2]
            open_ = [j for j in open_ if j in exact or j in kept or j == KEEP]
        left = sum(j not in exact for j in open_)
        per *= 2
        if len(open_) <= 1 or not left or monotonic() + per * left > deadline:
            break
    first = max(open_, key=lambda j: (ranges[j][0], means[j]))
    if KEEP in open_ and ranges[first][0] <= ranges[KEEP][1]:
        first = KEEP  # no discard is clearly better
    top = means[first]
    winners = [j for j in open_ if j in exact and exact[j] == top] if first in exact else [first]
    return Search(_options(state.hand, laid, winners), top, Estimated(*ranges[first], draws) if guessed else None)


def can_redraw(state: GameState) -> bool:
    """Whether the player can still throw cards away and draw before their last hand:
    with a discard, or by playing a hand when there's another to play after it."""
    return state.discards_left > 0 or state.hands_left > 1


def _rule_sets(state: GameState) -> list[Rules]:
    """Every set of rules a final hand may be judged under: the current ones,
    and those Crimson Heart may leave after a play (`engine.rules_after`, the
    same for any play). Hand cards are only interchangeable if they are under
    each of them."""
    rule_sets = [state.rules]
    if state.hand:
        rule_sets += [rules for rules, _ in rules_after(state, [0]) if rules not in rule_sets]
    return rule_sets


def _groups(state: GameState, target: Target, forced: int | None) -> list[list[int]]:
    """Hand indices (bar the forced card) in groups whose cards the odds can't tell apart.

    Face-down cards are one group, bar those the hand's sorts tell about, which
    are one each (_hidden_group). A known card is grouped by which of the
    target's requirements it counts towards, under each set of rules the
    final hand may be judged under (`_rule_sets`): the search only looks at
    kept cards through those. With Cerulean Bell the card that ends up forced
    matters by its class too (`_bell_after_draw`), so there it's by class.
    """
    rules = state.rules
    exact = state.bell and bell_matters(target, rules)
    tables = [(r, target.patterns(r)) for r in _rule_sets(state)]
    groups: dict[object, list[int]] = {}
    for i, c in enumerate(state.hand):
        if i == forced:
            continue
        if c.hidden:
            group: object = _hidden_group(c)
        elif exact:
            group = ("key", card_key(c, rules))
        else:
            group = tuple(frozenset((p, q) for p, pattern in enumerate(patterns)
                                    for q, req in enumerate(pattern) if key is not None and key in req.keys)
                          for r, patterns in tables for key in (card_key(c, r),))
        groups.setdefault(group, []).append(i)
    return list(groups.values())


def _hidden_group(card: Card) -> object:
    """The group of a face-down card: all together, the marked ones apart (they're
    face cards), but one the hand's sorts tell about is on its own, since its
    place in them says what it can be. Two such could be merged only if the
    posterior were the same with them swapped."""
    return ("hidden", card.marked) if card.latent is None else ("latent", card.latent)


def _relabelled(state: GameState, target: Target, rules: Rules,
                cancel: CancelFlag | None = None) -> Callable[[list[int]], object]:
    """A key on discards, the same for two of them only if their odds of `target`
    with the final hand judged under `rules` are.

    The odds depend on the classes of the kept known cards and of the unseen
    ones, and on how many cards are discarded and kept face down. They don't
    change when a rank or suit the target can't tell apart is dropped from
    the classes, or when ranks or suits are relabelled in a way that maps the
    target's patterns onto themselves. Full House doesn't look at suits, and
    swapping any two ranks keeps its patterns, so throwing away a 7 is as good
    as throwing away an 8 if as many of each are unseen. Ranks are relabelled
    if the patterns allow it, else suits (hands.relabelling), and the key is
    then what's kept and unseen of each rank (or suit), in sorted order.

    The Mark's marked cards are drawn from the face cards apart, so with any
    of them a face card's rank is only swapped for another face card's. With Cerulean Bell the forced card's
    class matters too if it can change whether the target is played (`bell_matters`, see _groups); if it
    can't, the engine leaves it out, as it does the force. With face-down cards the hand's sorts
    tell about which of them is discarded does, so discards aren't relabelled.
    Nor are they when the sorts tell about cards discarded face down before:
    what's left to draw then isn't the same for a rank and the one it'd be
    swapped with. (Relabelling would only be right if it mapped the
    observations onto themselves.)
    """
    hand = state.hand

    def counts(discard: list[int]) -> tuple[int, int, int]:
        return len(discard), sum(hand[i].hidden for i in discard), sum(hand[i].marked for i in discard)

    if (state.bell and bell_matters(target, rules)) or any(o.latent for o in state.observed):
        return lambda discard: (counts(discard), tuple(sorted(discard)))

    def check() -> None:
        if cancel is not None and cancel.is_set():
            raise Cancelled
    how = relabelling(target, rules, bool(state.marked), check)
    label, axis, block_of = how.label, how.axis, how.block_of

    def labels(cards: list[Card]) -> list[ClassKey]:
        return [label(k) for c in cards if (k := card_key(c, rules)) is not None]

    def by_label(keys: list[ClassKey]) -> tuple[dict[object, list], list[ClassKey]]:
        """The keys' other parts by their rank (or suit) in a block, and the keys of none."""
        out: dict[object, list] = {x: [] for x in block_of}
        rest = []
        for k in keys:
            if axis is not None and k[axis] in out:
                out[k[axis]].append(k[1 - axis])
            else:
                rest.append(k)
        return out, rest

    unseen, _ = by_label(labels(state.unseen))  # the same for every discard

    def key(discard: list[int]) -> object:
        thrown = set(discard)
        kept, rest = by_label(labels([c for i, c in enumerate(hand) if i not in thrown]))
        return counts(discard), tuple(sorted(rest)), tuple(sorted(
            (block_of[x], tuple(sorted(kept[x])), tuple(sorted(unseen[x]))) for x in block_of))

    return key


def _counts(sizes: list[int], budget: int) -> Iterator[tuple[int, ...]]:
    """Every way to take up to `sizes[g]` from each group, `budget` in all."""
    if not sizes:
        yield ()
        return
    for k in range(min(sizes[0], budget) + 1):
        for rest in _counts(sizes[1:], budget - k):
            yield (k, *rest)


def _representative(groups: list[list[int]], counts: tuple[int, ...] | None, forced: int | None) -> list[int]:
    if counts is None:
        return []
    discard = [i for g, k in zip(groups, counts) for i in g[:k]]
    return discard + ([forced] if forced is not None else [])


def _identity(c: Card) -> Card:
    """What the player sees of a card: cards alike in every way are interchangeable."""
    return replace(c, highlighted=False, forced=False)


def _expand(hand: list[Card], groups: list[list[int]], counts: tuple[int, ...] | None,
            forced: int | None) -> Iterator[list[int]]:
    """The distinct discards taking counts[g] cards from each group (the leftmost of
    identical ones); None keeps the hand."""
    if counts is None:
        yield []
        return
    per_group: list[list[list[int]]] = []
    for g, k in zip(groups, counts):
        alike: dict[Card, list[int]] = {}
        for i in g:
            alike.setdefault(_identity(hand[i]), []).append(i)
        per_group.append([[i for same, n in zip(alike.values(), split) for i in same[:n]]
                          for split in _counts([len(s) for s in alike.values()], k) if sum(split) == k])
    for parts in product(*per_group):
        yield [i for part in parts for i in part] + ([forced] if forced is not None else [])


def _order(hand: list[Card], option: tuple[int, ...] | list[int]) -> tuple:
    # A face-down card's rank is unknown, so it's thrown away before any known one.
    ranks = sorted((0 if hand[i].hidden else hand[i].rank_id or 0 for i in option), reverse=True)
    return len(option), ranks, list(option)
