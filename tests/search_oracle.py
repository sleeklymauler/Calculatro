"""Trying every discard, to check the best-discard search against."""

from collections import Counter
from fractions import Fraction
from itertools import combinations
from random import Random

from calculatro.cards import CardQuery
from calculatro.engine import Reuse, Session, evaluate_cards, evaluate_discard, with_usable_evidence
from calculatro.hands import get_target
from calculatro.search import (
    Search,
    _identity,
    best_card_discards,
    best_discards,
    choice_odds,
    plan,
    relabel_keys,
    settle,
)
from calculatro.state import GameState


def brute_force(state: GameState, target, evaluate=evaluate_discard) -> tuple[Fraction, set]:
    """The best odds over every discard, and the tied discards as multisets of the cards thrown away:
    only keeping the hand if it's one of them, since a discard that does no better is wasted."""
    forced = state.forced if state.bell else None
    others = [i for i in range(len(state.hand)) if i != forced]
    limit = min(state.select_limit, len(state.hand)) if state.discards_left > 0 or state.hands_left > 1 else 0
    discards = [[]]
    for n in range(limit + 1):
        if forced is not None and n == limit:
            break
        for subset in combinations(others, n):
            if forced is not None:
                discards.append([*subset, forced])
            elif n:
                discards.append(list(subset))
    odds = [(evaluate(state, target, d).probability, d) for d in discards]
    best = max(p for p, _ in odds)
    if odds[0][0] == best:  # keeping the hand
        return best, {cards_of(state, [])}
    return best, {cards_of(state, d) for p, d in odds if p == best}


def cards_of(state: GameState, discard) -> frozenset:
    return frozenset(Counter(_identity(state.hand[i]) for i in discard).items())


def check(state: GameState, target) -> list[list[int]]:
    """Checks the search for a target hand, or a card query, against brute_force."""
    if isinstance(target, CardQuery):
        found = best_card_discards(state, target)
        best, tied = brute_force(state, target, evaluate_cards)
    else:
        found = best_discards(state, target)
        best, tied = brute_force(state, target)
    assert found.probability == best
    assert [cards_of(state, o) for o in found.options] == list({cards_of(state, o): 0 for o in found.options})
    assert {cards_of(state, o) for o in found.options} == tied
    sizes = [len(o) for o in found.options]
    assert sizes == sorted(sizes)
    return found.options


def in_steps(state: GameState, target, rng: Random) -> Search:
    """The search in the steps spread.py gives its workers, with the choices in a random order. No choice is
    left out for its bounds, which are checked against its odds instead."""
    session = Session()
    laid = plan(state, target, session=session)
    usable = with_usable_evidence(state, None, session)
    reuse = Reuse(usable.hand)
    count = len(laid.choices)

    def odds_by_key(goal, keys: list) -> list[Fraction | None]:
        """Each choice's odds of `goal`, worked out once for those with the same key; None for a miss."""
        known: dict[object, Fraction | None] = {}
        for j in rng.sample(range(count), count):
            if keys[j] not in known:
                known[keys[j]] = choice_odds(usable, goal, laid.discards[j], None, reuse, session,
                                             miss=1 in known.values())
        return [known[key] for key in keys]

    if isinstance(target, CardQuery):
        found = odds_by_key(target, list(range(count)))
    elif len(target.hands) == 1:
        found = odds_by_key(target, laid.keys[target.name])
    else:
        found = odds_by_key(target, relabel_keys(state, target, laid.discards, session=session))
        each = [odds_by_key(get_target(hand), laid.keys[hand]) for hand in target.hands]
        for j, p in enumerate(found):
            alone = [odds[j] for odds in each]
            if p is None:
                assert 1 not in alone, laid.discards[j]
            else:
                known = [q for q in alone if q is not None]
                assert max(known, default=0) <= p, laid.discards[j]
                assert len(known) < len(alone) or p <= sum(known), laid.discards[j]
    best = max(p for p in found if p is not None)
    return settle(state, laid, [j for j, p in enumerate(found) if p == best], best, session)


def check_steps(state: GameState, target, rng: Random) -> None:
    """Checks the search in steps against the search in one."""
    whole = best_card_discards if isinstance(target, CardQuery) else best_discards
    assert in_steps(state, target, rng) == whole(state, target)
