"""The discards that give the best odds of reaching a target after one draw.

Every discard the game allows is compared with keeping the hand, for this
discard and draw only (no looking ahead to later discards or hands). Hand
cards that the target can't tell apart give the same odds wherever they are,
so the search only enumerates how many to discard of each group of them
(_groups), evaluating one discard per choice. Choices that are the same up to
relabelling ranks or suits share their odds (_relabelled), and for several
hands the odds of each bound those of any of them, which rules out most
choices (best_discards). Once odds of 1 are found, one draw that misses rules
a choice out (engine.can_miss). The engine's work is shared between the discards
(engine.Reuse), since they all draw from the same unseen cards. The best
choices are then expanded into concrete discards, one for each distinct set
of cards the player could throw away (identical cards are one), ordered by
Search.options. Keeping the hand wins every tie: a discard is only worth
spending if it does better (_keep_if_tied).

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

from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from fractions import Fraction
from itertools import product
from random import Random
from time import monotonic

from .cards import CardQuery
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


class Progress:
    """What a search has found so far, filled in as it goes, for
    estimated_best: each choice of how many cards to discard from each group
    (`choices`, None keeping the hand) and a discard for it, bounds on its
    odds that are certain (`lows`, `highs`), its exact odds where they're
    known (`exact`), the choices certainly not the best (`out`), how to
    estimate a choice's odds in about so many seconds (`estimate`; exact
    where they're quick), and how to estimate many from the same deals of the
    face-down cards the hand's sorts tell about (`shared`, engine.SharedDeals)."""

    def __init__(self) -> None:
        self.state: GameState | None = None
        self.groups: list[list[int]] = []
        self.forced: int | None = None
        self.choices: list[tuple[int, ...] | None] = []
        self.discards: list[list[int]] = []
        self.lows: list[Fraction] = []
        self.highs: list[Fraction] = []
        self.exact: dict[int, Fraction] = {}
        self.out: set[int] = set()
        self.estimate: Estimator | None = None
        self.shared: Callable[[list[list[int]]], SharedDeals] | None = None
        self.pace = Pace()

    def start(self, state: GameState, groups: list[list[int]], forced: int | None,
              choices: list[tuple[int, ...] | None], estimate: Estimator,
              shared: Callable[[list[list[int]]], SharedDeals] | None = None) -> None:
        self.state, self.groups, self.forced, self.choices = state, groups, forced, choices
        self.discards = [_representative(groups, counts, forced) for counts in choices]
        self.lows, self.highs = [Fraction(0)] * len(choices), [Fraction(1)] * len(choices)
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

    def timing(self, call: Callable[[], Fraction]) -> Fraction:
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
    session = session or Session()
    state = with_usable_evidence(state, cancel, session)
    hand = state.hand
    forced = state.forced if state.bell else None
    limit = min(state.select_limit, len(hand)) if can_redraw(state) else 0
    groups = _groups(state, target, forced)
    budget = limit - (forced is not None)

    reuse = Reuse(hand)  # every discard draws from the same pool
    rule_sets = _rule_sets(state)
    relabelled: dict[Target, list[Callable[[list[int]], object]]] = {}
    known: dict[tuple[Target, object], Fraction] = {}

    keys: dict[tuple[Target, int], tuple] = {}

    def key_of(goal: Target, j: int) -> tuple:
        """Choice j's key for `goal`: choices with the same one have the same odds of it."""
        key = keys.get((goal, j))
        if key is None:
            if goal not in relabelled:
                relabelled[goal] = [_relabelled(state, goal, rules, cancel) for rules in rule_sets]
            key = keys[goal, j] = goal, tuple(k(discards[j]) for k in relabelled[goal])
        return key

    def odds(goal: Target, j: int) -> Fraction:
        key = key_of(goal, j)
        p = known.get(key)
        if p is None:
            if cancel is not None and cancel.is_set():
                raise Cancelled
            p = known[key] = pace.timing(
                lambda: evaluate_discard(state, goal, discards[j], cancel, reuse, session).probability)
        return p

    def left(goal: Target, js: list[int]) -> int:
        """How many of choices `js` odds of `goal` are still to work out (Pace.left)."""
        return len({key_of(goal, j) for j in js} - known.keys())

    choices: list[tuple[int, ...] | None] = [None]  # keeping the hand
    if budget >= 0:
        choices += [c for c in _counts([len(g) for g in groups], budget) if forced is not None or any(c)]
    progress = progress or Progress()
    progress.start(state, groups, forced, choices, _estimator(state, target, session),
                   _sharer(state, target, session))
    discards, pace = progress.discards, progress.pace
    # The odds of any of several hands are at least each one's and at most
    # their sum (or 1), and each hand alone is much quicker to work out than
    # all together. Taking the discards by that upper bound, highest first,
    # only the ones that could still be best need the exact odds, and not
    # even those whose bounds meet.
    lows, highs = progress.lows, progress.highs
    if len(target.hands) > 1:
        hands = [get_target(h) for h in target.hands]
        at = 0
        pace.left = lambda: sum(left(goal, list(range(at + 1, len(discards)))) for goal in hands)
        for j in range(len(discards)):
            at = j
            each = [odds(goal, j) for goal in hands]
            lows[j], highs[j] = max(each), min(Fraction(1), sum(each, Fraction(0)))
    floor = max(lows)

    rng = Random(0)  # only decides how quickly a miss is found, never the result
    best: Fraction | None = None
    winners: list[tuple[int, ...] | None] = []
    order = sorted(range(len(choices)), key=lambda j: -highs[j])

    def still() -> int:
        bar = max(floor, best or 0)
        if bar == 1:
            return 0  # a miss rules the rest out, and is usually quick to find
        return left(target, [j for j in order[at + 1:] if highs[j] >= bar and lows[j] != highs[j]])
    pace.left = still
    for i, j in enumerate(order):
        at = i  # for `still`
        if cancel is not None and cancel.is_set():
            raise Cancelled
        if highs[j] < max(floor, best or 0):
            break
        if lows[j] == highs[j]:
            p = lows[j]
        elif max(floor, best or 0) == 1 and can_miss(state, target, discards[j], rng, cancel=cancel,
                                                                session=session):
            progress.out.add(j)
            continue  # below 1, so it can't tie, and how far below doesn't matter
        else:
            p = odds(target, j)
        progress.exact[j] = p
        if best is None or p > best:
            best, winners = p, [choices[j]]
        elif p == best:
            winners.append(choices[j])
    assert best is not None  # the discard whose low is the floor is reached, and has exact odds

    options = {tuple(sorted(o)) for counts in _keep_if_tied(winners) for o in _expand(hand, groups, counts, forced)}
    return Search(sorted((list(o) for o in options), key=lambda o: _order(hand, o)), best)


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
    session = session or Session()
    state = with_usable_evidence(state, cancel, session)
    hand = state.hand
    forced = state.forced if state.bell else None
    limit = min(state.select_limit, len(hand)) if can_redraw(state) else 0
    budget = limit - (forced is not None)
    group_list = _query_groups(state, query, forced)

    choices: list[tuple[int, ...] | None] = [None]  # keeping the hand
    if budget >= 0:
        choices += [c for c in _counts([len(g) for g in group_list], budget) if forced is not None or any(c)]

    progress = progress or Progress()
    progress.start(state, group_list, forced, choices, _estimator(state, query, session),
                   _sharer(state, query, session))
    best: Fraction | None = None
    winners: list[tuple[int, ...] | None] = []
    for j, counts in enumerate(choices):
        if cancel is not None and cancel.is_set():
            raise Cancelled
        p = progress.exact[j] = evaluate_cards(state, query, progress.discards[j], cancel, session).probability
        if best is None or p > best:
            best, winners = p, [counts]
        elif p == best:
            winners.append(counts)
    assert best is not None  # `choices` has keeping the hand at least

    options = {tuple(sorted(o)) for counts in _keep_if_tied(winners)
               for o in _expand(hand, group_list, counts, forced)}
    return Search(sorted((list(o) for o in options), key=lambda o: _order(hand, o)), best)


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


# --- A search in steps, for one spread over worker processes (spread.py) ---------------------------------
#
# `plan` lays the search out, `choice_odds` works out one choice's odds (any number of them side by side),
# and `settle` turns the best choices into the search's result: together they're best_discards, or
# best_card_discards, and give the same answer, whatever order the choices are worked out in.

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


def plan(state: GameState, row: Target | CardQuery, cancel: CancelFlag | None = None,
         session: Session | None = None) -> Plan:
    """The layout of the search for `row`'s best discards."""
    state = with_usable_evidence(state, cancel, session or Session())
    forced = state.forced if state.bell else None
    limit = min(state.select_limit, len(state.hand)) if can_redraw(state) else 0
    budget = limit - (forced is not None)
    groups = _groups(state, row, forced) if isinstance(row, Target) else _query_groups(state, row, forced)
    choices: list[tuple[int, ...] | None] = [None]
    if budget >= 0:
        choices += [c for c in _counts([len(g) for g in groups], budget) if forced is not None or any(c)]
    discards = [_representative(groups, counts, forced) for counts in choices]
    keys: dict[str, list[object]] = {}
    if isinstance(row, Target):
        goals = [get_target(h) for h in row.hands] if len(row.hands) > 1 else [row]
        keys = {goal.name: relabel_keys(state, goal, discards, cancel, session) for goal in goals}
    return Plan(groups, forced, choices, discards, keys)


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
    with usable evidence (`with_usable_evidence`), and `reuse` one for its hand, as in best_discards."""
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
    chosen = _keep_if_tied([laid.choices[j] for j in winners])
    options = {tuple(sorted(o)) for counts in chosen for o in _expand(hand, laid.groups, counts, laid.forced)}
    return Search(sorted((list(o) for o in options), key=lambda o: _order(hand, o)), best)


def estimated_from(state: GameState, row: Target | CardQuery, laid: Plan, lows: list[Fraction],
                   highs: list[Fraction], exact: dict[int, Fraction], out: set[int], cancel: CancelFlag | None = None,
                   seconds: float = 5.0, session: Session | None = None) -> Search | None:
    """estimated_best, for a search in steps given up on, from what it had found of its choices."""
    session = session or Session()
    state = with_usable_evidence(state, cancel, session)
    progress = Progress()
    progress.start(state, laid.groups, laid.forced, laid.choices, _estimator(state, row, session),
                   _sharer(state, row, session))
    progress.lows, progress.highs, progress.exact, progress.out = list(lows), list(highs), dict(exact), set(out)
    return estimated_best(progress, cancel, seconds)


FIRST_SHARE = 0.02  # the most seconds each choice's first estimate gets (estimated_best)


KEEP = 0  # the index of keeping the hand in a search's `choices`


def estimated_best(progress: Progress, cancel: CancelFlag | None = None, seconds: float = 5.0) -> Search | None:
    """The best discards by estimates, for a search given up on, from what it
    had found (`progress`); None if it hadn't got as far as the choices.

    The choices that could still be best are those whose upper bound reaches
    the highest lower bound or exact odds found. Each is estimated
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
    state, estimate = progress.state, progress.estimate
    if state is None or estimate is None or not progress.choices:
        return None
    deadline = monotonic() + seconds
    lows, highs, exact = progress.lows, progress.highs, dict(progress.exact)
    floor = max([*lows, *exact.values()])
    ranges = {j: (p, p) for j, p in exact.items()}  # likely ranges
    means: dict[int, Fraction] = dict(exact)
    open_ = [j for j in range(len(progress.choices)) if j not in progress.out and highs[j] >= floor]
    draws, guessed = False, False
    per = min(FIRST_SHARE, seconds / 8 / max(1, len(open_)))
    shared = progress.shared(progress.discards) if progress.shared is not None else None
    while True:
        todo = [j for j in open_ if j not in exact]
        covered = [j for j in todo if j in shared.covers] if shared is not None else []
        both = shared.run(covered, cancel, per * len(covered)) if shared is not None and covered else {}
        for j in todo:
            found = both.get(j) or estimate(progress.discards[j], cancel, per)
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
    if KEEP in winners:
        winners = [KEEP]
    hand = state.hand
    options = {tuple(sorted(o)) for j in winners
               for o in _expand(hand, progress.groups, progress.choices[j], progress.forced)}
    return Search(sorted((list(o) for o in options), key=lambda o: _order(hand, o)), top,
                  Estimated(*ranges[first], draws) if guessed else None)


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
