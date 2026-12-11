"""Poker-hand targets expressed as card patterns, following Balatro's rules.

A target is satisfied if the final hand *contains* it, i.e. some selection of
up to 5 cards would be evaluated by Balatro as containing that hand type.
This mirrors Balatro's own containment: a Full House contains Two Pair, a
Straight Flush contains both Straight and Flush, but Four of a Kind does not
contain Two Pair.

A Target names the hand types; its patterns depend on the joker Rules in
play (Four Fingers, Shortcut, Smeared) and are built per Rules on demand.
Pareidolia only changes which cards are face cards, which no hand type checks.
Each target is a list of patterns (OR). A pattern is a tuple of requirements
(AND): "at least `need` cards whose class is in `keys`". Requirements are
usually disjoint, so each card fills one slot; when they overlap, a card counts
towards every requirement it matches (e.g. Four Fingers' Straight Flush:
"any card that completes the run" alongside "a suited card of another rank").
Card classes are (rank_id, suit) where suit is one of SUITS or "Wild". With
Smeared Joker a card's suit is its colour, named by the suit that stands for
it: Diamonds are classed as Hearts and Clubs as Spades (see flush_suits).
"""

from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from functools import cache
from itertools import combinations, pairwise, permutations
from threading import Lock

from .rules import Rules
from .state import SUITS, Card

WILD = "Wild"
RANKS = range(2, 15)  # 2..14, Ace = 14

type ClassKey = tuple[int, str]

# With Smeared Joker, the suit that stands for each colour in card classes.
SMEARED = {"Spades": "Spades", "Clubs": "Spades", "Hearts": "Hearts", "Diamonds": "Hearts"}


@dataclass(frozen=True)
class Requirement:
    keys: frozenset[ClassKey]
    need: int


type Pattern = tuple[Requirement, ...]

_building = Lock()  # see Target.patterns


@dataclass(frozen=True)
class Target:
    """One or more hand types; satisfied if the final hand contains any of them."""
    name: str
    hands: tuple[str, ...]

    def patterns(self, rules: Rules = Rules()) -> tuple[Pattern, ...]:
        # Pareidolia doesn't change any hand, so it shares the patterns built without it.
        # One build at a time: a calculation that needs patterns another one is
        # building (often one just cancelled for a newer state) waits for them
        # instead of building them again beside it.
        with _building:
            return _patterns(self.hands, replace(rules, pareidolia=False))


def flush_suits(rules: Rules) -> tuple[str, ...]:
    """The suits a flush can be of: with Smeared Joker, Spades for black and Hearts for red."""
    return ("Spades", "Hearts") if rules.smeared else tuple(SUITS)


def card_key(card: Card, rules: Rules = Rules()) -> ClassKey | None:
    """Class of a known card for hand evaluation; None if it can't contribute."""
    if card.hidden or card.is_stone or card.rank_id is None or card.suit is None:
        return None
    # A debuffed Wild Card loses its wildness for flushes (Card:is_suit, flush_calc),
    # but with Smeared Joker it still counts as both suits of its colour.
    if card.is_wild and not card.debuff:
        return (card.rank_id, WILD)
    return (card.rank_id, SMEARED.get(card.suit, card.suit) if rules.smeared else card.suit)


def _rank(r: int) -> frozenset[ClassKey]:
    return frozenset((r, s) for s in (*SUITS, WILD))


def _suited_rank(r: int, s: str) -> frozenset[ClassKey]:
    return frozenset({(r, s), (r, WILD)})


@cache
def suit_keys(s: str) -> frozenset[ClassKey]:
    """Classes of every card that counts as suit `s`, Wild Cards included."""
    return frozenset(k for r in RANKS for k in _suited_rank(r, s))


@cache
def _straight_windows(rules: Rules) -> list[tuple[int, ...]]:
    """Sets of ranks that make a Straight: 5 of them, or 4 with Four Fingers.

    Each rank follows the previous one, or with Shortcut may skip one rank
    (`10 8 6 4 2`). Ace plays low (A-2-3-4-5) or high (10-J-Q-K-A); Balatro
    straights don't wrap around.
    """
    n = 4 if rules.four_fingers else 5
    steps = (1, 2) if rules.shortcut else (1,)
    runs = [(lo,) for lo in range(1, 15)]  # 1 is the low Ace
    for _ in range(n - 1):
        runs = [(*run, run[-1] + d) for run in runs for d in steps if run[-1] + d <= 14]
    return [tuple(14 if r == 1 else r for r in run) for run in runs]


def _n_of_a_kind(n: int) -> tuple[Pattern, ...]:
    return tuple((Requirement(_rank(r), n),) for r in RANKS)


def _straight_flush(rules: Rules) -> tuple[Pattern, ...]:
    """Straight Flush patterns (a Royal Flush is one: the game only names it so)."""
    windows = _straight_windows(rules)
    if not rules.four_fingers:
        return tuple(tuple(Requirement(_suited_rank(r, s), 1) for r in w)
                     for s in flush_suits(rules) for w in windows)
    # With Four Fingers the flush and the straight may be different cards, as long
    # as all of them fit in 5 played cards. That means: 3 run ranks have a suited
    # card, the 4th (`m`) has any card, and there are 4 suited cards in all. The
    # 4th suited card is a second one of a run rank, or one of any other rank: if
    # that's `m`, the whole run is suited.
    # Runs that share their 3 suited ranks differ only in `m`, so they're one
    # pattern with "a card of any rank that completes the run" (with Shortcut,
    # 5 7 9 is completed by a 3, 4, 6, 8, 10 or Jack). Saying "a suited card of
    # another rank" rather than "4 suited cards in all" matters for speed too:
    # the engine then only remembers whether a suit has shown up, not how often.
    completions: dict[tuple[int, ...], set[int]] = {}
    for w in windows:
        for m in w:
            completions.setdefault(tuple(r for r in w if r != m), set()).add(m)
    patterns: list[Pattern] = []
    for three, ms in completions.items():
        any_m = Requirement(frozenset(k for m in ms for k in _rank(m)), 1)
        for s in flush_suits(rules):
            other = frozenset(k for r in RANKS if r not in three for k in _suited_rank(r, s))
            patterns.append((*(Requirement(_suited_rank(r, s), 1) for r in three), any_m, Requirement(other, 1)))
            for twice in three:
                patterns.append((*(Requirement(_suited_rank(r, s), 2 if r == twice else 1)
                                   for r in three), any_m))
    return tuple(patterns)


def _flush_house(rules: Rules) -> tuple[Pattern, ...]:
    patterns: list[Pattern] = []
    for s in flush_suits(rules):
        for a, b in permutations(RANKS, 2):
            sa, sb = _suited_rank(a, s), _suited_rank(b, s)
            patterns.append((Requirement(sa, 3), Requirement(sb, 2)))
            if rules.four_fingers:  # one of the five cards may be off-suit
                patterns.append((Requirement(sa, 3), Requirement(sb, 1), Requirement(_rank(b) - sb, 1)))
                patterns.append((Requirement(sa, 2), Requirement(_rank(a) - sa, 1), Requirement(sb, 2)))
    return tuple(patterns)


def _flush_five(rules: Rules) -> tuple[Pattern, ...]:
    patterns: list[Pattern] = []
    for s in flush_suits(rules):
        for r in RANKS:
            sr = _suited_rank(r, s)
            patterns.append((Requirement(sr, 5),))
            if rules.four_fingers:  # one of the five cards may be off-suit
                patterns.append((Requirement(sr, 4), Requirement(_rank(r) - sr, 1)))
    return tuple(patterns)


@cache
def _hand_patterns(rules: Rules) -> dict[str, tuple[Pattern, ...]]:
    flush_size = 4 if rules.four_fingers else 5
    return {
        "Pair": _n_of_a_kind(2),
        "Two Pair": tuple(
            (Requirement(_rank(a), 2), Requirement(_rank(b), 2)) for a, b in combinations(RANKS, 2)
        ),
        "Three of a Kind": _n_of_a_kind(3),
        "Straight": tuple(
            tuple(Requirement(_rank(r), 1) for r in w) for w in _straight_windows(rules)
        ),
        "Flush": tuple((Requirement(suit_keys(s), flush_size),) for s in flush_suits(rules)),
        "Full House": tuple(
            (Requirement(_rank(a), 3), Requirement(_rank(b), 2)) for a, b in permutations(RANKS, 2)
        ),
        "Four of a Kind": _n_of_a_kind(4),
        "Straight Flush": _straight_flush(rules),
        "Five of a Kind": _n_of_a_kind(5),
        "Flush House": _flush_house(rules),
        "Flush Five": _flush_five(rules),
    }


TARGETS: dict[str, Target] = {name: Target(name, (name,)) for name in _hand_patterns(Rules())}

_ALIASES = {"trips": "Three of a Kind", "quads": "Four of a Kind"}


def get_target(name: str) -> Target:
    """Look up a target by name, slug ("full-house") or alias ("trips")."""
    norm = name.strip().lower().replace("-", " ").replace("_", " ")
    if norm in _ALIASES:
        return TARGETS[_ALIASES[norm]]
    for full, target in TARGETS.items():
        if full.lower() == norm:
            return target
    raise KeyError(f"unknown target {name!r}; choose from: {', '.join(TARGETS)} (or trips, quads)")


def disjoint_groups(sets: Sequence[frozenset] | Sequence[int]) -> list[list[int]]:
    """Greedily split the indices of `sets` into groups whose sets don't overlap:
    each goes in the first group it fits. The sets are frozensets, or ints as bitmasks.

    Requirements with disjoint classes are met by different cards, so a group's
    needs add up to a lower bound on the cards needed. Being greedy, it can
    miss a better group, which only costs speed.
    """
    used: list = []
    groups: list[list[int]] = []
    for i, s in enumerate(sets):
        for g, taken in enumerate(used):
            if not taken & s:
                used[g] = taken | s
                groups[g].append(i)
                break
        else:
            used.append(s)
            groups.append([i])
    return groups


def _at_least(pattern: Pattern, keys: frozenset[ClassKey]) -> int:
    """Fewest cards with a class in `keys` in a hand that satisfies `pattern`,
    as far as the group (`disjoint_groups`) with its largest requirement shows."""
    inner = [r for r in pattern if r.keys <= keys]
    if len(inner) < 2:
        return inner[0].need if inner else 0
    inner.sort(key=lambda r: -r.need)
    return sum(inner[q].need for q in disjoint_groups([r.keys for r in inner])[0])


def _implies(a: Pattern, b: Pattern) -> bool:
    """Whether satisfying pattern `a` always satisfies pattern `b`.

    Each requirement is a count of its own, so it's enough that `a` guarantees
    the cards each requirement of `b` needs.
    """
    return all(_at_least(a, rb.keys) >= rb.need for rb in b)


def _minimal(patterns: tuple[Pattern, ...]) -> tuple[Pattern, ...]:
    """Drop patterns that imply another one; they never change an OR's outcome.

    Of several equivalent patterns, the first is kept.

    With Four Fingers and Shortcut, flush-type hands have thousands of
    patterns, too many to compare every pair. A pattern can only imply one
    whose every requirement has one of its own requirements within it
    (`_at_least` counts no others), so only those pairs are compared: the
    patterns with a requirement within each set of classes are kept as a
    bitmask, and a pattern's candidates are those common to all of its
    requirements.
    """
    unique = list(dict.fromkeys(patterns))
    need = [sum(r.need for r in p) for p in unique]
    having: dict[frozenset[ClassKey], int] = {}  # patterns with a requirement on exactly these classes
    for i, p in enumerate(unique):
        for r in p:
            having[r.keys] = having.get(r.keys, 0) | 1 << i
    within: dict[frozenset[ClassKey], int] = {}  # patterns with a requirement within these classes

    def inside(keys: frozenset[ClassKey]) -> int:
        if keys not in within:
            bits = 0
            for k, mask in having.items():
                if k <= keys:
                    bits |= mask
            within[keys] = bits
        return within[keys]

    everyone = (1 << len(unique)) - 1
    dropped = 0
    for j, b in enumerate(unique):
        candidates = everyone & ~dropped & ~(1 << j)
        for rb in b:
            if rb.need > 0:
                candidates &= inside(rb.keys)
        while candidates:
            bit = candidates & -candidates
            candidates ^= bit
            i = bit.bit_length() - 1
            a = unique[i]
            if need[j] <= need[i] and _implies(a, b) and (j < i or not _implies(b, a)):
                dropped |= bit
    return tuple(a for i, a in enumerate(unique) if not dropped >> i & 1)


def combine(targets: Sequence[Target]) -> Target:
    """A target satisfied when any of `targets` is (e.g. Three of a Kind OR Full House)."""
    if len(targets) == 1:
        return targets[0]
    targets = list(dict.fromkeys(targets))
    hands = tuple(dict.fromkeys(h for t in targets for h in t.hands))
    return Target(" / ".join(t.name for t in targets), hands)


@cache
def _patterns(hands: tuple[str, ...], rules: Rules) -> tuple[Pattern, ...]:
    by_hand = _hand_patterns(rules)
    if len(hands) == 1:
        return by_hand[hands[0]]
    return _minimal(tuple(p for h in hands for p in by_hand[h]))


# --- Cerulean Bell: one card must be part of every hand played ---------------

def _disjoint(pattern: Pattern) -> tuple[Pattern, ...]:
    """`pattern` as an OR of patterns whose requirements don't overlap.

    Two overlapping one-card requirements A and B are met by one card of A & B,
    or else by a card of A - B and one of B. Only Four Fingers' Straight Flush
    overlaps ("any card that completes the run" and "a suited card of another
    rank"), and only that way.
    """
    for i, j in combinations(range(len(pattern)), 2):
        a, b = pattern[i], pattern[j]
        if a.keys & b.keys:
            if a.need != 1 or b.need != 1:
                raise ValueError(f"can't split overlapping requirements {a} and {b}")
            rest = tuple(r for q, r in enumerate(pattern) if q not in (i, j))
            out = _disjoint((*rest, Requirement(a.keys & b.keys, 1)))
            if a.keys - b.keys:
                out += _disjoint((*rest, Requirement(a.keys - b.keys, 1), b))
            return out
    return (pattern,)


@cache
def _bell_parts(hands: tuple[str, ...], rules: Rules) -> tuple[Pattern, ...]:
    """The target's patterns with disjoint requirements."""
    return tuple(part for pattern in _patterns(hands, rules) for part in _disjoint(pattern))


def bell_matters(target: Target, rules: Rules) -> bool:
    """Whether a forced card can change whether `target` is played: only if
    some pattern needs 5 cards."""
    return any(sum(r.need for r in part) > 4
               for part in _bell_parts(target.hands, replace(rules, pareidolia=False)))


@cache
def _forced_patterns(hands: tuple[str, ...], rules: Rules, key: ClassKey | None) -> tuple[Pattern, ...]:
    patterns: list[Pattern] = []
    for part in _bell_parts(hands, rules):
        q = next((q for q, r in enumerate(part) if key in r.keys), None)
        if q is not None:
            # The forced card is one of the pattern's cards.
            reduced = tuple(r if i != q else Requirement(r.keys, r.need - 1) for i, r in enumerate(part))
            patterns.append(tuple(r for r in reduced if r.need))
        elif sum(r.need for r in part) <= 4:
            patterns.append(part)  # it's played beside them
    return tuple(dict.fromkeys(patterns))


def forced_patterns(target: Target, rules: Rules, key: ClassKey | None) -> tuple[Pattern, ...]:
    """Patterns for "`target` can be played with a forced card of class `key`" (Cerulean Bell).

    They apply to the hand without the forced card: a pattern it's part of
    needs one card fewer, and one it isn't part of only counts if its cards
    and the forced one fit in the 5 played. Adding a card to at most 4 never loses any other hand they make:
    rank counts only grow (Five of a Kind contains Four of a Kind, a Full
    House Two Pair), and 4 suited cards or a 4-card run stay one.
    """
    with _building:
        return _forced_patterns(target.hands, replace(rules, pareidolia=False), key)


@dataclass(frozen=True)
class Relabelling:
    """How a target's odds can relabel card classes (`relabelling`): ranks it can't tell apart dropped
    (`blind_to_ranks`) or suits (`blind_to_suits`), and the `axis` (0 for ranks, 1 for suits, None for
    neither) whose values can be swapped within each of the `blocks`, mapping its patterns onto themselves."""
    blind_to_ranks: bool
    blind_to_suits: bool
    axis: int | None
    blocks: tuple[tuple, ...]

    def label(self, key: ClassKey) -> ClassKey:
        """A class as the target sees it: what it's blind to dropped."""
        return 0 if self.blind_to_ranks else key[0], "" if self.blind_to_suits else key[1]

    @property
    def block_of(self) -> dict[object, int]:
        return {x: b for b, block in enumerate(self.blocks) for x in block}


_relabellings: dict[tuple[Target, Rules, bool], Relabelling] = {}
_relabellings_lock = Lock()


def relabelling(target: Target, rules: Rules, marked: bool, check: Callable[[], None] = lambda: None) -> Relabelling:
    """How `target`'s odds under `rules` can relabel classes (see Relabelling), with The Mark's marked cards
    (`marked`) or not: they're drawn from the face cards apart, so then a face card's rank is only swapped for
    another face card's. Ranks are relabelled if the patterns allow it, else suits. Worked out once for each:
    with Four Fingers and Shortcut, each swap reshapes thousands of patterns, about 10 ms. `check` is called
    before each, and raises to cancel."""
    key = target, rules, marked
    with _relabellings_lock:
        found = _relabellings.get(key)
    if found is not None:
        return found
    patterns = target.patterns(rules)
    reqs = {req for pattern in patterns for req in pattern}
    blind_to_suits = all((r, t) in req.keys for req in reqs for r, _ in req.keys for t in (*SUITS, WILD))
    blind_to_ranks = not marked and all((t, s) in req.keys for req in reqs for _, s in req.keys for t in RANKS)
    plain = Relabelling(blind_to_ranks, blind_to_suits, None, ())

    def shape(pattern: Pattern, swap: Callable[[ClassKey], object] = lambda k: k) -> frozenset:
        return frozenset(Counter((frozenset(swap(plain.label(k)) for k in req.keys), req.need)
                                 for req in pattern).items())

    shapes = {shape(pattern) for pattern in patterns}

    def symmetric(blocks: list[list], axis: int) -> bool:
        """Whether swapping any two ranks (axis 0) or suits (1) in a block maps the patterns onto themselves."""
        def swapper(a: object, b: object) -> Callable[[ClassKey], object]:
            check()
            return lambda k: tuple((b if x == a else a if x == b else x) if i == axis else x
                                   for i, x in enumerate(k))
        return all({shape(pattern, swapper(a, b)) for pattern in patterns} == shapes
                   for block in blocks for a, b in pairwise(block))

    faces = (11, 12, 13)
    rank_blocks = [[r for r in RANKS if r not in faces], list(faces)] if marked else [list(RANKS)]
    suit_blocks = [list(flush_suits(rules))]  # with Smeared Joker, classes only have these
    if not blind_to_ranks and symmetric(rank_blocks, 0):
        found = replace(plain, axis=0, blocks=tuple(map(tuple, rank_blocks)))
    elif not blind_to_suits and symmetric(suit_blocks, 1):
        found = replace(plain, axis=1, blocks=tuple(map(tuple, suit_blocks)))
    else:
        found = plain
    with _relabellings_lock:
        _relabellings[key] = found
    return found


def clear_relabellings() -> None:
    """Empty relabelling's cache (for engine.clear_caches, with the functools caches)."""
    with _relabellings_lock:
        _relabellings.clear()
