"""What the hand's sorts say about its face-down cards: which unseen cards they are.

See docs/probability-model.md#face-down-cards-in-the-hands-sorts. The game sorts the hand by each card's true
rank and suit, face-down cards included, and the mod exports the sorts it saw
this round (`GameState.observations`), any number of each mode: a draw re-sorts
the hand, but an earlier sort is still true of the cards in it. A face-down card
in one of them, still in hand or since discarded face down, is a *latent* card
with evidence. Its identity is one of the unseen cards, and the order says
which: between a 9 and a 7 in a rank sort it's a 7, 8 or 9, and of two side by
side the left one is the higher.

The prior is a uniformly random injective assignment of the unseen cards to the
latent cards, those known to be face cards (`marked`, drawn face down by The
Mark) getting one of the unseen face cards (`allowed`). With marked face-down
cards outside the latent ones (`marked_rest`, in no sort), an assignment also
weighs how many ways those can still be face cards: C(f, marked_rest), for the
f unseen face cards the latent cards leave. That only differs between
assignments when some latent cards aren't marked (drawn while Pareidolia was
held): the face cards they take are ones the others can't be. The
likelihood of the observations given an assignment is:

  * 0 unless every observation is in the game's order (printed keys
    non-increasing, Stones lowest);
  * for each tie group (observed cards with the same printed rank and suit, or
    all Stones, which the player can't order), the share of its orders that
    every observation agrees with. Unknown tie-breakers (original suit,
    creation order, a Stone's underlying card) are taken as uniformly random,
    and as the same in every sort, as the game's are.

A `Posterior` lists the assignments with a positive weight (prior times
likelihood) as `Branch`es. `summed` sums the assignments that its caller can't
tell apart into one branch, as it goes, so that a run of eight face-down cards
(10^8 deals) costs a fraction of a second; without a label, each assignment is
its own branch. Nothing is skipped or sampled: the engine averages its odds
over all of them (engine.evidence._averaged). `windows` finds latent cards that are a
uniformly random set of some cards, which the engine weighs the draw by
instead of going through them.

Where that's too slow, `deals` draws deals at random by their weight, for
an estimate shown, marked, until the exact odds come (engine.sampling._estimate).

The tests check `summed` against `reference` (tests/state_oracle.py), which
merges nothing, enumerating the unseen cards one by one.

This module only does the counting; it doesn't import the engine, so the
engine can import it. Cancelling is the caller's `check`, which raises.
"""

from bisect import bisect
from collections import Counter
from collections.abc import Callable, Collection, Hashable, Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction
from itertools import batched, groupby, pairwise
from math import comb, factorial, prod
from random import Random

from .state import Card, Observation, ObservedCard

# Card:get_nominal's suit_nominal, lowest first.
SUIT_ORDER = {"Diamonds": 0, "Clubs": 1, "Hearts": 2, "Spades": 3}

# What the sort sees of a card: (rank_id, suit), or None for a Stone, whose
# key is below every other card's in both sorts.
type Printed = tuple[int, str] | None


def printed(card: Card | ObservedCard) -> Printed:
    """The printed rank and suit the sort orders a card by; None for a Stone."""
    if card.stone if isinstance(card, ObservedCard) else card.is_stone:
        return None
    assert card.rank_id is not None and card.suit is not None  # set for any card the sort sees
    return card.rank_id, card.suit


def sortable(card: Card) -> bool:
    """Whether the sort's place for `card` is known: a Stone, or a printed rank and suit."""
    return card.is_stone or (card.rank_id is not None and 2 <= card.rank_id <= 14 and card.suit in SUIT_ORDER)


def sort_value(key: Printed, mode: str) -> tuple[int, int]:
    """Where `key` sorts in `mode` ("desc" or "suit desc"): higher is further left."""
    if key is None:
        return (-1, -1)
    rank, suit = key
    return (rank, SUIT_ORDER[suit]) if mode == "desc" else (SUIT_ORDER[suit], rank)


@dataclass(frozen=True)
class Branch:
    """One assignment of the latent cards: each in hand by its hand index, with
    the unseen card it is; the unseen cards those discarded face down are, by id;
    and its weight (prior times likelihood, unnormalized)."""
    cards: tuple[tuple[int, Card], ...]
    weight: Fraction
    discarded: tuple[Card, ...] = ()


@dataclass(frozen=True)
class Posterior:
    branches: tuple[Branch, ...]
    total: Fraction  # the weights' sum; 0 if no assignment fits the observations


type Chains = tuple[tuple[int, ...], ...]

_orders: dict[Chains, int] = {}  # what `orders` has counted (functools.cache would count `check` as part of the key)


def orders(chains: Chains, check: Callable[[], None] = lambda: None) -> int:
    """How many orders of the items 0..n-1 keep the order of each chain.

    The items are those in the chains, numbered by first appearance. Counted
    over subsets: an item can come next once its predecessor in each chain has.
    Only the subsets reached that way are kept, a size at a time: the chains
    leave few of them, where all 2^n of a deck of copies wouldn't fit in memory.
    """
    known = _orders.get(chains)
    if known is not None:
        return known
    n = 1 + max((x for chain in chains for x in chain), default=-1)
    before = [0] * n
    for chain in chains:
        for a, b in pairwise(chain):
            before[b] |= 1 << a
    items = [(1 << x, before[x]) for x in range(n)]
    layer = {0: 1}  # each subset of one size that can come first: its orders
    steps = 0
    for _ in range(n):
        following: dict[int, int] = {}
        for mask, ways in layer.items():
            steps += 1
            if steps % 256 == 0:
                check()
            for bit, needs in items:
                if not mask & bit and needs & mask == needs:
                    after = mask | bit
                    following[after] = following.get(after, 0) + ways
        layer = following
    found = _orders[chains] = sum(layer.values())  # the full set's, or none if the chains contradict each other
    return found


def tie_factor(members: Sequence[int], observations: Sequence[Observation],
               check: Callable[[], None] = lambda: None) -> Fraction:
    """The share of a tie group's orders that every observation agrees with:
    each of its t! orders is equally likely, and one order holds in every sort."""
    if len(members) < 2:
        return Fraction(1)
    inside = set(members)
    number: dict[int, int] = {}
    chains = []
    for observation in observations:
        chain = []
        for card_id in observation.cards:
            if card_id in inside:
                chain.append(number.setdefault(card_id, len(number)))
        chains.append(tuple(chain))
    return Fraction(orders(tuple(chains), check), factorial(len(members)))


def _face_up_bound(entries: Sequence[int], face_up: dict[int, Printed], mode: str) -> tuple[int, int] | None:
    """Where the first face-up card of `entries` sorts in `mode`, if there's one."""
    return next((sort_value(face_up[i], mode) for i in entries if i in face_up), None)


def latent_ids(observed: Sequence[ObservedCard]) -> list[int]:
    """The ids of the latent cards (face down in hand, or discarded face down), in
    order of first appearance."""
    return [card_id for card_id, card in enumerate(observed) if card.latent]


def _branch(hand_of: Sequence[int | None], picked: Sequence[Card], weight: Fraction) -> Branch:
    """A Branch of the latent cards' `picked` identities, at `hand_of` (None if discarded)."""
    return Branch(tuple((i, c) for i, c in zip(hand_of, picked) if i is not None), weight,
                  tuple(c for i, c in zip(hand_of, picked) if i is None))


@dataclass
class _Setup:
    """What `summed` and `windows` work from: the latent cards to assign (slots:
    those in the observations, by id, then `extra`), the cards they can be, and
    what the observations say about each."""
    observations: list[Observation]  # without the latent cards left out
    ids: list[int]  # the slots' card ids, for those in the observations
    hand_of: list[int | None]  # each slot's hand index; None if discarded face down
    marked: list[bool]  # each slot's `ObservedCard.marked`: then it's one of the `allowed` cards
    cards: list[Card]  # the unseen cards they can be, each once
    counts: list[int]  # how many of each are unseen
    keys: list[Printed]
    value_at: list[list[tuple[int, int]]]  # value_at[o][v]: where card v sorts in observation o
    face_up_groups: dict[Printed, list[int]]  # face-up cards' ids, by printed key
    face_up_factor: dict[Printed, Fraction]  # tie_factor of each of those groups
    position: list[list[int | None]]  # position[o][k]: slot k's place in observation o
    candidates: list[list[int]]  # each slot's cards, within the face-up cards around it


def _setup(observations: Sequence[Observation], observed: Sequence[ObservedCard], unseen: Sequence[Card],
           allowed: Callable[[Card], bool], extra: Sequence[ObservedCard], skip: Collection[int],
           check: Callable[[], None]) -> _Setup | None:
    """The _Setup for these, leaving out the latent cards with ids in `skip`; None
    if the face-up cards alone already contradict the observations."""
    if skip:
        observations = [Observation(o.mode, tuple(i for i in o.cards if i not in skip)) for o in observations]
    observations = list(observations)
    ids = [i for i in latent_ids(observed) if i not in skip]
    slots = [observed[card_id] for card_id in ids] + list(extra)
    hand_of: list[int | None] = [slot.hand for slot in slots]
    marked = [slot.marked for slot in slots]
    n = len(hand_of)
    slot_of = {card_id: k for k, card_id in enumerate(ids)}

    values: dict[Card, int] = {}
    anything = not all(marked)
    for card in unseen:
        if (anything or allowed(card)) and sortable(card):
            values[card] = values.get(card, 0) + 1
    cards = list(values)
    counts = list(values.values())
    keys = [printed(c) for c in cards]
    modes = [observation.mode for observation in observations]
    value_at = [[sort_value(key, mode) for key in keys] for mode in modes]

    # Face-up cards in the same order in every observation they're in, ties apart.
    face_up = {card_id: printed(card) for card_id, card in enumerate(observed) if not card.latent}
    for o, observation in enumerate(observations):
        shown = [sort_value(face_up[i], modes[o]) for i in observation.cards if i in face_up]
        if any(a < b for a, b in pairwise(shown)):
            return None
    face_up_groups: dict[Printed, list[int]] = {}
    for card_id, key in face_up.items():
        face_up_groups.setdefault(key, []).append(card_id)
    face_up_factor = {key: tie_factor(members, observations, check) for key, members in face_up_groups.items()}
    if not all(face_up_factor.values()):
        return None

    position: list[list[int | None]] = [[None] * n for _ in observations]
    for o, observation in enumerate(observations):
        for p, card_id in enumerate(observation.cards):
            if card_id in slot_of:
                position[o][slot_of[card_id]] = p
    candidates: list[list[int]] = []
    for k in range(n):
        here = [v for v in range(len(cards)) if not marked[k] or allowed(cards[v])]
        for o, observation in enumerate(observations):
            p = position[o][k]
            if p is None:
                continue
            hi = _face_up_bound(observation.cards[:p][::-1], face_up, modes[o])
            lo = _face_up_bound(observation.cards[p + 1:], face_up, modes[o])
            here = [v for v in here if (hi is None or value_at[o][v] <= hi) and (lo is None or value_at[o][v] >= lo)]
        candidates.append(here)
    return _Setup(observations, ids, hand_of, marked, cards, counts, keys, value_at, face_up_groups,
                  face_up_factor, position, candidates)


type Label = Callable[[int | None, Card], Hashable]


@dataclass
class _Trace:
    """How `summed` got to its sums, for `deals` to draw from: for each slot, each
    partial state's ways from the one before, as (state before, card, weight
    through it); and each last state's weight, its tie factors applied."""
    cards: list[Card]
    hand_of: list[int | None]
    layers: list[dict[tuple, list[tuple[tuple, int, Fraction]]]]
    last: dict[tuple, Fraction]


def summed(observations: Sequence[Observation], observed: Sequence[ObservedCard], unseen: Sequence[Card],
           allowed: Callable[[Card], bool], extra: Sequence[ObservedCard] = (), label: Label | None = None,
           check: Callable[[], None] = lambda: None, skip: Collection[int] = (),
           trace: list[_Trace] | None = None, marked_rest: int = 0,
           symmetry: Symmetry | None = None) -> Posterior:
    """Every assignment of the latent cards in `observations` to cards of `unseen`
    (the marked ones to cards that `allowed` lets them be), with its weight, the
    assignments that `label` can't tell apart summed into one branch.

    `label(hand, card)` is what the caller sees of a latent card at hand index
    `hand` (None if discarded face down) being `card`; None for nothing. A
    Branch stands for every assignment with the same multiset of labels: its
    weight is theirs summed, and its cards are one of them. Without `label`,
    every assignment is its own branch (copies are one card, with their number
    as a factor of the weight).

    `extra` are more face-down cards in hand to enumerate (each `hand` and
    `marked`), with no evidence: DNA's copies of a face-down card
    (engine.evidence._posterior_for). `marked_rest` is how many marked face-down cards
    aren't among the cards enumerated (see the module's docstring). Latent
    cards discarded face down are enumerated like those in hand: they're out of
    play, but the order says what they are, and so what's left to draw. The
    latent cards with ids in `skip` are left out, as if they weren't in the
    observations: right for those that don't depend on the others (`windows`).
    `check` is called now and then, and raises to cancel.

    The latent cards are assigned one by one, in order of first appearance,
    and the partial assignments are merged as they go, by all that the rest
    depends on: the cards that bound the latent cards still to come (the
    nearest assigned one on each side in each observation), how many of each
    card they've used that a card still to come could be, which latent cards
    share a printed key that a card still to come could have (their tie group),
    and the labels so far. A long run of face-down cards in one sort then
    costs about its length times the number of cards and labels, not the
    number of its deals. That's exact: the merged assignments have the same
    completions, with the same weights.

    With a list as `trace`, a _Trace of the sum is added to it (see `deals`).

    Latent cards all in one sort, none alike in print with another card they
    could be, are summed by walking the unseen cards in its order instead
    (_walked), which can also merge deals alike up to a `symmetry`.
    """
    s = _setup(observations, observed, unseen, allowed, extra, skip, check)
    if s is None:
        return Posterior((), Fraction(0))
    # The face cards left for the marked cards in no sort: weighed by how many the unmarked slots take.
    rest_weighed = marked_rest > 0 and not all(s.marked)
    if trace is None and not rest_weighed and (chain := _chain(s)) is not None:
        return _walked(s, chain, label, check, symmetry)
    if trace is not None:
        trace.append(_Trace(s.cards, s.hand_of, [], {}))
    observations, ids, hand_of, cards, counts, keys = s.observations, s.ids, s.hand_of, s.cards, s.counts, s.keys
    value_at, candidates, position = s.value_at, s.candidates, s.position
    face_up_groups, face_up_factor = s.face_up_groups, s.face_up_factor
    n = len(hand_of)
    candidate_sets = [set(c) for c in candidates]
    faces_left = sum(map(allowed, unseen)) - sum(s.marked)
    takes_face = [[not s.marked[k] and allowed(c) for c in cards] for k in range(n)] if rest_weighed else []

    # bounds[k][k2], for slots k2 >= k: the nearest slots before k on each side
    # of k2 in each observation, as (o, j, whether j is on the left). Once
    # slots 0..k-1 are assigned, slot k2 sorts at or below the one on its left
    # and at or above the one on its right, and the others say no more.
    bounds: list[list[list[tuple[int, int, bool]]]] = []
    for k in range(n + 1):
        row = []
        for k2 in range(n):
            found = []
            if k2 >= k:
                for o in range(len(observations)):
                    p = position[o][k2]
                    if p is None:
                        continue
                    left = [(q, j) for j in range(k) if (q := position[o][j]) is not None and q < p]
                    right = [(q, j) for j in range(k) if (q := position[o][j]) is not None and q > p]
                    if left:
                        found.append((o, max(left)[1], True))
                    if right:
                        found.append((o, min(right)[1], False))
            row.append(found)
        bounds.append(row)
    # frontier[k]: the assigned slots whose cards the slots from k on depend on.
    frontier = [sorted({j for k2 in range(k, n) for _, j, _ in bounds[k][k2]}) for k in range(n + 1)]
    slots_of_value = [[k for k in range(n) if v in candidate_sets[k]] for v in range(len(cards))]

    # Printed keys whose tie group can have two or more cards, one of them latent.
    pool_of_key: dict[Printed, int] = {}
    for v, key in enumerate(keys):
        pool_of_key[key] = pool_of_key.get(key, 0) + counts[v]
    tied = {key for key, c in pool_of_key.items() if len(face_up_groups.get(key, ())) + c >= 2}
    values_of_key: dict[Printed, list[int]] = {}
    for v, key in enumerate(keys):
        values_of_key.setdefault(key, []).append(v)

    def factor(key: Printed, latent: tuple[int, ...]) -> Fraction:
        """The tie factor of key's group with the latent cards in slots `latent`,
        relative to the face-up cards' alone."""
        members = face_up_groups.get(key, [])
        if len(members) + len(latent) < 2:
            return Fraction(1)
        return tie_factor(members + [ids[k] for k in latent], observations, check) / face_up_factor.get(key, 1)

    labels: list[dict[int, int]] = [{} for _ in range(n)]
    label_ids: dict[Hashable, int] = {}

    def label_of(k: int, v: int) -> int:
        """The label of slot k being card v, as a small int (-1 for none)."""
        found = labels[k].get(v)
        if found is None:
            seen = (k, v) if label is None else label(hand_of[k], cards[v])
            found = labels[k][v] = -1 if seen is None else label_ids.setdefault(seen, len(label_ids))
        return found

    def fits(v: int, k2: int, k: int, assigned: Sequence[int]) -> bool:
        """Whether slot k2 can be card v as far as slots before k say."""
        for o, j, on_left in bounds[k][k2]:
            here, there = value_at[o][v], value_at[o][assigned[j]]
            if here > there if on_left else here < there:
                return False
        return True

    def live(v: int, k: int, assigned: Sequence[int], known: dict[int, bool]) -> bool:
        """Whether some slot from k on can be card v, as far as slots before k say.
        `known` keeps the answers for assignments with the same cards in frontier[k], all it depends on."""
        found = known.get(v)
        if found is None:
            found = known[v] = any(fits(v, k2, k, assigned) for k2 in slots_of_value[v] if k2 >= k)
        return found

    # A layer's states: (frontier cards, live used counts, live tie groups, face cards the unmarked slots
    # took if that's weighed, labels) -> [weight, assignment]
    layer: dict[tuple, list] = {((), (), (), 0, ()): [1, ()]}
    steps = 0
    for k in range(n):
        check()
        following: dict[tuple, list] = {}
        ways: dict[tuple, list[tuple[tuple, int, Fraction]]] | None = None if trace is None else {}
        observed_slot = k < len(ids)
        # Many states share their frontier's cards, which decide what slot k can be, and by the next
        # frontier's, which cards are still live: worked out once for each.
        fitting: dict[tuple[int, ...], list[int]] = {}
        alive: dict[tuple[int, ...], dict[int, bool]] = {}
        for before, (weight, assigned) in layer.items():
            edges, used_items, ties_items, faces, signature = before
            steps += 1  # some have no options, and still take time
            if steps % 16 == 0:
                check()
            options = fitting.get(edges)
            if options is None:
                options = fitting[edges] = [v for v in candidates[k] if fits(v, k, k, assigned)]
            used = dict(used_items)
            ties = dict(ties_items)
            for v in options:
                steps += 1
                if steps % 16 == 0:
                    check()
                left = counts[v] - used.get(v, 0)
                if left <= 0:
                    continue
                now = (*assigned, v)
                w = weight * left
                new_used = dict(used)
                new_used[v] = new_used.get(v, 0) + 1
                new_ties = dict(ties)
                key = keys[v]
                if observed_slot and key in tied:
                    new_ties[key] = (*new_ties.get(key, ()), k)
                next_edges = tuple([now[j] for j in frontier[k + 1]])
                known = alive.get(next_edges)
                if known is None:
                    known = alive[next_edges] = {}
                kept_used = tuple(sorted([(u, c) for u, c in new_used.items() if live(u, k + 1, now, known)]))
                kept_ties = []
                for tie_key, latent in sorted(new_ties.items(), key=lambda item: _sortable_key(item[0])):
                    if any(live(u, k + 1, now, known) for u in values_of_key[tie_key]):
                        kept_ties.append((tie_key, latent))
                    else:
                        w *= factor(tie_key, latent)
                if not w:
                    continue
                lab = label_of(k, v)
                sig = signature if lab < 0 else tuple(sorted((*signature, lab)))
                state = (next_edges, kept_used, tuple(kept_ties),
                         faces + (rest_weighed and takes_face[k][v]), sig)
                entry = following.get(state)
                if entry is None:
                    following[state] = [w, now]
                else:
                    entry[0] += w
                if ways is not None:
                    ways.setdefault(state, []).append((before, v, w))
        layer = following
        if trace is not None and ways is not None:  # (ways with the trace)
            trace[-1].layers.append(ways)

    found: dict[tuple, list] = {}
    for i, (state, (weight, assigned)) in enumerate(layer.items()):
        if i % 256 == 0:
            check()
        _, _, ties_items, faces, signature = state
        for tie_key, latent in ties_items:
            weight *= factor(tie_key, latent)
        if rest_weighed:
            weight *= comb(max(0, faces_left - faces), marked_rest)
        if not weight:
            continue
        if trace is not None:
            trace[-1].last[state] = weight
        entry = found.get(signature)
        if entry is None:
            found[signature] = [weight, assigned]
        else:
            entry[0] += weight
    # Over 100,000 branches for The House's first hand sorted both ways, so this checks too.
    out = []
    total = Fraction(0)
    for i, (weight, assigned) in enumerate(found.values()):
        if i % 256 == 0:
            check()
        out.append(_branch(hand_of, [cards[v] for v in assigned], Fraction(weight)))
        total += weight
    return Posterior(tuple(out), total)


def _chain(s: _Setup) -> list[int] | None:
    """The slots, highest first, if `_walked` can sum them: all in one sort, every sort of the same mode and
    agreeing with it, none an `extra` card, and no two of the cards they can be alike in print, nor one alike
    in print with a face-up card in the sorts (none of them tie). None otherwise."""
    n = len(s.hand_of)
    if not n or n != len(s.ids) or len({o.mode for o in s.observations}) != 1:
        return None
    values = {v for c in s.candidates for v in c}
    keys = [s.keys[v] for v in values]
    if any(s.counts[v] != 1 for v in values) or len(set(keys)) != len(keys) or any(
            k in s.face_up_groups for k in keys):
        return None
    whole = next((places for places in s.position if None not in places), None)
    if whole is None:
        return None
    chain = sorted(range(n), key=lambda k: whole[k])
    step = {k: i for i, k in enumerate(chain)}
    for places in s.position:
        on = [step[k] for _, k in sorted((p, k) for k, p in enumerate(places) if p is not None)]
        if any(a > b for a, b in pairwise(on)):
            return None
    return chain


def walkable(observations: Sequence[Observation], observed: Sequence[ObservedCard], unseen: Sequence[Card],
             allowed: Callable[[Card], bool], check: Callable[[], None] = lambda: None) -> bool:
    """Whether `summed` adds up these latent cards by walking the unseen cards in one order (`_walked`)."""
    s = _setup(observations, observed, unseen, allowed, (), (), check)
    return s is not None and _chain(s) is not None


@dataclass(frozen=True)
class Symmetry:
    """What a caller of `summed` sees of the latent cards up to relabelling their ranks (or suits), for the
    sum to merge more by: each card's `symbol` (its rank, say), None for one that isn't relabelled; `label`,
    what's seen of a card as `summed`'s label is, its symbol left out; and each symbol's `context`, all else
    that's seen of it (the rank's cards kept face up and unseen, say). Two deals the same but for swapping
    symbols of the same context have to look alike to the caller."""
    symbol: Callable[[Card], Hashable | None]
    label: Label
    context: Mapping[Hashable, Hashable]


WALK_BATCH = 20_000  # the most states _walked puts a card into between two checks of `cancel`


def _walked(s: _Setup, chain: list[int], label: Label | None, check: Callable[[], None],
            symmetry: Symmetry | None = None) -> Posterior:
    """`summed`, for latent cards that `_chain` puts in one order.

    With no two cards alike in print, each assignment of the slots has weight 1, and the sorts allow it if
    the cards fall in the chain's order, each within its face-up neighbours (its candidates). Each set of
    cards then fits at most one way, its k-th highest in the chain's k-th slot. So the unseen cards are
    walked once, highest first, each either passed over or put in the next slot that can take it, and the
    partial assignments are merged by the slots filled and their labels so far. Nothing else about them
    matters to what's left: the cards still to come are all below those taken. A step for each card and
    state, against summed's for each slot, state and card that could come next.

    With a `symmetry` whose symbols each come in one run of the walk (ranks in a sort by rank), a symbol is
    finished once the walk has passed it, and the labels of its cards are kept with its context, the
    finished symbols' in a multiset: deals that only differ by swapping finished symbols then merge.
    """
    n = len(chain)
    values = s.value_at[0]
    walk = sorted({v for c in s.candidates for v in c}, key=lambda v: values[v], reverse=True)
    at = {v: t for t, v in enumerate(walk)}
    # The walk's last card each slot can take: a state that hasn't filled it by then is dead.
    last = [max((at[v] for v in s.candidates[k]), default=-1) for k in chain]
    symbols: list[Hashable | None] = []
    if symmetry is not None:
        symbols = [symmetry.symbol(s.cards[v]) for v in walk]
        runs = [x for x, _ in groupby(x for x in symbols if x is not None)]
        if len(runs) == len(set(runs)):
            label = symmetry.label
        else:
            symbols = []
    # The label of the chain's i-th slot being card v, by v, as a small int (-1 for none).
    label_ids: dict[Hashable, int] = {}
    labels: list[dict[int, int]] = []
    for k in chain:
        here = {}
        for v in s.candidates[k]:
            seen = (k, v) if label is None else label(s.hand_of[k], s.cards[v])
            here[v] = -1 if seen is None else label_ids.setdefault(seen, len(label_ids))
        labels.append(here)
    # What the states have seen, numbered: the labels of cards with no symbol, the finished symbols' contexts
    # with their cards' labels, and the labels of the open symbol's cards, each a sorted tuple. For each
    # label, each one's number with that label added (to the open symbol's if the card has one).
    seens: list[tuple[tuple, tuple, tuple]] = [((), (), ())]
    numbered: dict[tuple[tuple, tuple, tuple], int] = {seens[0]: 0}
    more: list[list[dict[int, int]]] = [[{} for _ in label_ids] for _ in range(2)]

    def number(seen: tuple[tuple, tuple, tuple]) -> int:
        found = numbered.get(seen)
        if found is None:
            found = numbered[seen] = len(seens)
            seens.append(seen)
        return found

    def plus(sig: int, lab: int, part: int) -> int:
        plain, finished, open_ = seens[sig]
        if part:
            found = number((plain, finished, tuple(sorted((*open_, lab)))))
        else:
            found = number((tuple(sorted((*plain, lab))), finished, open_))
        more[part][lab][sig] = found
        return found

    # For each number of slots filled, each state: its ways, and a way to it (its cards). A card passed over
    # leaves every state as it is, so only putting it in a slot is a step.
    ways: list[dict[int, int]] = [{0: 1}] + [{} for _ in range(n)]
    picked: list[dict[int, tuple[int, ...]]] = [{0: ()}] + [{} for _ in range(n)]
    # Contexts numbered, so that the finished symbols sort by number.
    contexts: dict[Hashable, int] = {}

    def close(context: Hashable) -> None:
        """Finish the open symbol, of `context`, in every state."""
        c = contexts.setdefault(context, len(contexts))
        closed: dict[int, int] = {}
        for i in range(n + 1):
            check()
            merged: dict[int, int] = {}
            paths: dict[int, tuple[int, ...]] = {}
            for j, (sig, w) in enumerate(ways[i].items()):
                if j % 4096 == 4095:
                    check()
                after = closed.get(sig)
                if after is None:
                    plain, finished, open_ = seens[sig]
                    after = closed[sig] = sig if not open_ else number(
                        (plain, tuple(sorted((*finished, (c, open_)))), ()))
                if after in merged:
                    merged[after] += w
                else:
                    merged[after] = w
                    paths[after] = picked[i][sig]
            ways[i], picked[i] = merged, paths

    symbol_context = symmetry.context if symmetry is not None else {}  # (no symbols without a symmetry)
    current: Hashable | None = None
    for t, v in enumerate(walk):
        check()
        part = 0
        if symbols and symbols[t] is not None:
            part = 1
            if symbols[t] != current:
                if current is not None:
                    close(symbol_context.get(current))
                current = symbols[t]
        for i in reversed(range(n)):  # the highest first, so the card goes in one slot at most
            here = ways[i]
            lab = labels[i].get(v)
            if here and lab is not None:
                there, paths, ways_of = ways[i + 1], picked[i + 1], picked[i]
                adding = more[part][lab] if lab >= 0 else None
                # A layer can hold millions of states (The House's first hand, for a Straight Flush).
                batches = batched(here.items(), WALK_BATCH, strict=False) if len(here) > WALK_BATCH else [here.items()]
                for batch in batches:
                    check()
                    for sig, w in batch:
                        after = sig if adding is None else adding.get(sig)
                        if after is None:
                            after = plus(sig, lab, part)
                        found = there.get(after)
                        if found is None:
                            there[after] = w
                            paths[after] = (*ways_of[sig], v)
                        else:
                            there[after] = found + w
            if last[i] <= t and here:  # dead: slot i can't be filled any more
                ways[i], picked[i] = {}, {}
    if current is not None:
        close(symbol_context.get(current))

    out = []
    total = 0  # the weights are counts of ways: summed as ints, much quicker than as Fractions
    for j, (sig, w) in enumerate(ways[n].items()):
        if j % 256 == 255:
            check()
        cards: list[Card] = [s.cards[0]] * n
        for i, v in enumerate(picked[n][sig]):
            cards[chain[i]] = s.cards[v]
        out.append(_branch(s.hand_of, cards, Fraction(w)))
        total += w
    return Posterior(tuple(out), Fraction(total))


def _sortable_key(key: Printed) -> tuple:
    return (0, 0, "") if key is None else (1, *key)


def no_label(hand: int | None, card: Card) -> None:
    """A `summed` label that tells no deals apart."""
    return None


class Deals:
    """Draws deals of the latent cards at random, each as likely as its weight in
    the posterior (see `deals`): the weights are exact, but drawing by them uses
    floats (`_table`), so each deal's chance is right to about 1e-16."""

    def __init__(self, trace: _Trace, check: Callable[[], None] = lambda: None):
        self.cards, self.hand_of = trace.cards, trace.hand_of
        self._last = self._table(list(trace.last.items()))
        # For each slot, from the last: each state's ways back, by their weight. A slot's take up to a tenth of a
        # second (The House's first hand sorted both ways).
        self._back: list[dict] = []
        for layer in reversed(trace.layers):
            back = {}
            for state, ways in layer.items():
                check()
                back[state] = self._table([((before, v), w) for before, v, w in ways])
            self._back.append(back)

    @staticmethod
    def _table[T](weighted: list[tuple[T, Fraction]]) -> tuple[list[T], list[float]]:
        """The items, and their cumulative weights as a share of the total, for bisect."""
        total = sum((w for _, w in weighted), Fraction(0))
        running, cumulative = Fraction(0), []
        for _, w in weighted:
            running += w
            cumulative.append(float(running / total))
        return [item for item, _ in weighted], cumulative

    @staticmethod
    def _pick[T](table: tuple[list[T], list[float]], rng: Random) -> T:
        items, cumulative = table
        return items[min(bisect(cumulative, rng.random()), len(items) - 1)]

    def draw(self, rng: Random) -> Branch:
        """A deal, as a Branch of weight 1."""
        state = self._pick(self._last, rng)
        picked: list[Card] = []
        for back in self._back:
            state, v = self._pick(back[state], rng)
            picked.append(self.cards[v])
        picked.reverse()
        return _branch(self.hand_of, picked, Fraction(1))


def deals(observations: Sequence[Observation], observed: Sequence[ObservedCard], unseen: Sequence[Card],
          allowed: Callable[[Card], bool], extra: Sequence[ObservedCard] = (),
          check: Callable[[], None] = lambda: None, marked_rest: int = 0) -> Deals | None:
    """A way to draw deals of the latent cards (as `summed`'s, with `extra`) in
    proportion to their posterior weight; None if none fits the observations.

    It's `summed` telling no deals apart, which is quick even for The House's
    first hand, with how it got to each partial state kept: a deal is drawn
    from the last card back, each card picked in proportion to the weight of
    the partial deals through it. That gives each deal its weight's share
    exactly, as the merged partial deals have the same completions.
    """
    trace: list[_Trace] = []
    if not summed(observations, observed, unseen, allowed, extra, no_label, check, trace=trace,
                  marked_rest=marked_rest).total:
        return None
    return Deals(trace[0], check)


@dataclass(frozen=True)
class Window:
    """Latent cards that are a uniformly random set of `size` of the unseen
    cards `cards` (each copy counting), whatever the other latent cards are:
    the card ids `ids`.

    If they're side by side in an observation, and no two of `cards` are alike
    in print, `order` has their ids as they sit there, left to right, and
    `mode` is its mode: a set then sorts into them one way, the highest card on
    the left. Otherwise `order` is empty."""
    ids: frozenset[int]
    cards: frozenset[Card]
    size: int
    order: tuple[int, ...] = ()
    mode: str = ""


WINDOW_SETS = 5000  # most sets of cards a window is checked over


def windows(observations: Sequence[Observation], observed: Sequence[ObservedCard], unseen: Sequence[Card],
            allowed: Callable[[Card], bool], check: Callable[[], None] = lambda: None) -> list[Window]:
    """The groups of latent cards that are a Window.

    Latent cards depend on each other when they're side by side in an
    observation, or can be cards of the same printed rank and suit (they can't
    both be one card, and they'd tie). The rest of the deal doesn't change what
    a group of them that depends on no other is, since the weight of a deal is
    a product over such groups: so the group's own sum (`summed` with the
    others left out) is its posterior. It's a Window if that gives every set of
    `size` of its candidates the same weight. The engine then weighs the draw
    by how many of those cards it has (engine.counting._window_split) instead of going
    through them.

    A run of face-down cards side by side in one sort, and in no other, between
    face-up cards none of them can tie with, is a Window: each set of the cards
    between sorts into it one way (cards alike in print in each of their
    orders, whose tie factors add up to 1). Other groups are checked by their
    sum, if they have at most WINDOW_SETS sets: the rest are left to `summed`,
    which is as exact, if slower.
    """
    s = _setup(observations, observed, unseen, allowed, (), (), check)
    if s is None:
        return []
    n = len(s.ids)
    parent = list(range(n))

    def find(k: int) -> int:
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    for o in range(len(s.observations)):
        on = sorted((p, k) for k in range(n) if (p := s.position[o][k]) is not None)
        for (p, a), (q, b) in pairwise(on):
            if q == p + 1:
                parent[find(a)] = find(b)
    by_key: dict[Printed, int] = {}
    for k in range(n):
        for v in s.candidates[k]:
            first = by_key.setdefault(s.keys[v], k)
            parent[find(k)] = find(first)
    groups: dict[int, list[int]] = {}
    for k in range(n):
        groups.setdefault(find(k), []).append(k)

    found = []
    for slots in groups.values():
        check()
        values = sorted({v for k in slots for v in s.candidates[k]})
        size, total = len(slots), sum(s.counts[v] for v in values)
        if total < size or any(s.keys[v] in s.face_up_groups for v in values):  # tying with a face-up card
            continue
        ids = frozenset(s.ids[k] for k in slots)
        seen_in = [o for o in range(len(s.observations)) if any(s.position[o][k] is not None for k in slots)]
        # An observation the group is side by side in, all of it.
        run = next((o for o in seen_in if _side_by_side([s.position[o][k] for k in slots])), None)
        if not (len(seen_in) == 1 and run is not None
                and all(len(s.candidates[k]) == len(values) for k in slots)) and not _uniform(
                    s, slots, values, ids, observations, observed, unseen, allowed, check):
            continue
        order, mode = (), ""
        if run is not None and len({s.keys[v] for v in values}) == len(values) == total:
            order = tuple(s.ids[k] for k in sorted(slots, key=lambda k: s.position[run][k]))
            mode = s.observations[run].mode
        found.append(Window(ids, frozenset(s.cards[v] for v in values), size, order, mode))
    return found


def _side_by_side(places: Sequence[int | None]) -> bool:
    known = [p for p in places if p is not None]
    return len(known) == len(places) and max(known) - min(known) == len(known) - 1


def _uniform(s: _Setup, slots: Sequence[int], values: Sequence[int], ids: frozenset[int],
             observations: Sequence[Observation], observed: Sequence[ObservedCard], unseen: Sequence[Card],
             allowed: Callable[[Card], bool], check: Callable[[], None]) -> bool:
    """Whether the group of latent cards in `slots` gives every set of its
    candidates `values` the same weight, by its sum (if it has at most
    WINDOW_SETS sets)."""
    size, total = len(slots), sum(s.counts[v] for v in values)
    if comb(total, size) > WINDOW_SETS:
        return False
    post = summed(observations, observed, unseen, allowed, (), _card_of, check,
                  skip=[i for i in s.ids if i not in ids])
    if not post.total:
        return False
    # A branch is a multiset of the candidates, and should weigh as much as the sets of copies it stands for.
    # If they all do, none is missing: the weights add up to the total, so the sets do to all there are.
    each = post.total / comb(total, size)
    counts = {card: s.counts[v] for v, card in enumerate(s.cards)}
    for i, b in enumerate(post.branches):
        if i % 256 == 0:
            check()
        picked = Counter([*(c for _, c in b.cards), *b.discarded])
        if b.weight != each * prod(comb(counts[c], taken) for c, taken in picked.items()):
            return False
    return True


def _card_of(hand: int | None, card: Card) -> Card:
    return card
