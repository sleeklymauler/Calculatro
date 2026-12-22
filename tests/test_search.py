"""Best-discard search, checked against trying every discard."""

import random
import threading
from dataclasses import replace
from fractions import Fraction
from itertools import combinations

import pytest

from calculatro import search
from calculatro.cards import CardQuery, parse_query
from calculatro.engine import Cancelled, Estimate, Reuse, can_miss, evaluate_discard
from calculatro.hands import combine, get_target
from calculatro.search import (
    KEEP,
    PACE_FROM,
    PACE_SLACK,
    Estimated,
    Pace,
    Plan,
    Progress,
    Search,
    Standings,
    _order,
    _relabelled,
    best_card_discards,
    best_discards,
    estimated_best,
)
from calculatro.state import SUITS, Card, GameState, Joker
from poker import card
from search_oracle import cards_of, check

# Estimates stop at a deadline: by a clock that moves with the work done, so they are the same on any machine.
pytestmark = pytest.mark.usefixtures("fake_clock")


def random_state(rng: random.Random, hand=8, deck=14, **kw) -> GameState:
    cards = [card(r, s) for s in SUITS for r in range(2, 15)]
    rng.shuffle(cards)
    return GameState(**{"in_run": True, "hand_size": hand, "discards_left": 3, "hand": cards[:hand],
                        "unseen": cards[hand:hand + deck], **kw})


TARGETS = ["Pair", "Two Pair", "Three of a Kind", "Straight", "Flush", "Full House"]


@pytest.mark.parametrize("seed", range(6))
def test_matches_trying_every_discard(seed):
    rng = random.Random(seed)
    state = random_state(rng)
    for name in TARGETS:
        check(state, get_target(name))
    check(state, combine([get_target("Flush"), get_target("Straight")]))


@pytest.mark.parametrize("jokers", [["j_smeared"], ["j_four_fingers", "j_shortcut"]])
def test_matches_trying_every_discard_with_jokers(jokers):
    rng = random.Random(7)
    state = random_state(rng, deck=10, jokers=[Joker(j) for j in jokers])
    for name in ("Straight", "Flush", "Straight Flush"):
        check(state, get_target(name))
    # "Any target": the hands' own odds bound it, and decide it when the bounds meet.
    check(state, combine([get_target(n) for n in ("Pair", "Flush", "Straight")]))
    check(state, combine([get_target(n) for n in ("Flush", "Straight Flush", "Full House")]))


def test_wild_stone_and_debuffed_cards():
    hand = [card(5, "Hearts", "m_wild"), card(9, "Clubs", "m_wild", debuff=True), card(7, "Spades", "m_stone"),
            card(7, "Hearts", debuff=True), card(12, "Hearts"), card(3, "Hearts"), card(3, "Diamonds"),
            card(13, "Spades")]
    deck = [card(r, s) for s in ("Hearts", "Clubs") for r in range(6, 13)]
    state = GameState(in_run=True, hand_size=8, discards_left=1, hand=hand, unseen=deck)
    for name in ("Flush", "Pair", "Two Pair", "Straight"):
        check(state, get_target(name))


def test_the_serpent_always_draws_three():
    rng = random.Random(3)
    state = random_state(rng, blind="The Serpent")
    for name in ("Pair", "Flush", "Three of a Kind"):
        check(state, get_target(name))


def face_down(blind: str | None, n: int) -> list[Card]:
    """`n` face-down cards as drawn under `blind`: The Mark's are face cards (`Card.marked`)."""
    return [Card(hidden=True, marked=blind == "The Mark")] * n


def test_face_down_cards_are_interchangeable():
    # The House/The Mark: face-down cards can be thrown away, but the app can't tell them apart.
    rng = random.Random(4)
    state = random_state(rng, deck=10)
    hidden = [card(11, "Spades"), card(13, "Hearts")]
    for blind in ("The House", "The Mark"):
        s = replace(state, hand=state.hand[:6] + face_down(blind, 2), unseen=state.unseen + hidden, blind=blind)
        for name in ("Pair", "Three of a Kind", "Flush"):
            for option in check(s, get_target(name)):
                # The leftmost face-down cards, never a choice between them.
                assert [i for i in option if i >= 6] in ([], [6], [6, 7])


def test_marked_and_unmarked_face_down_cards_are_told_apart():
    # Pareidolia sold under The Mark: one drawn with it is any card, one drawn after a face card.
    rng = random.Random(5)
    state = random_state(rng, deck=10, blind="The Mark")
    hidden = [card(4, "Spades"), card(12, "Hearts")]
    state = replace(state, hand=state.hand[:6] + [Card(hidden=True), Card(hidden=True, marked=True)],
                    unseen=state.unseen + hidden)
    for name in ("Pair", "Three of a Kind", "Flush"):
        check(state, get_target(name))
    for text in ("king", "2+ face cards"):
        check(state, parse_query(text))


def test_cerulean_bell_discards_its_forced_card():
    rng = random.Random(5)
    state = random_state(rng, deck=10, blind="Cerulean Bell")
    state = replace(state, hand=[replace(c, forced=i == 2) for i, c in enumerate(state.hand)])
    for name in ("Pair", "Flush", "Straight"):
        for option in check(state, get_target(name)):
            assert option == [] or 2 in option


def test_cerulean_bell_relabels_only_where_its_card_can_matter():
    # Throwing the 7 or the 8 away (with the forced King) is alike for Three of a
    # Kind, which the forced card can't change. Full House needs all 5 played, so
    # there the forced card's class matters, and discards aren't relabelled.
    hand = [card(7, "Hearts"), card(8, "Spades"), card(2, "Clubs"), card(2, "Diamonds"),
            card(13, "Hearts", forced=True)]
    deck = [card(7, "Clubs"), card(8, "Clubs"), card(2, "Hearts"), card(4, "Spades"), card(10, "Diamonds")]
    state = GameState(in_run=True, hand_size=5, discards_left=1, hand=hand, unseen=deck, blind="Cerulean Bell")
    for name, alike in (("Three of a Kind", True), ("Full House", False)):
        key = _relabelled(state, get_target(name), state.rules)
        assert (key([0, 4]) == key([1, 4])) == alike, name
        check(state, get_target(name))


def test_ties_go_to_fewest_cards_then_lowest_ranks():
    # Pair in hand: keeping wins outright.
    hand = [card(9, "Hearts"), card(9, "Spades"), card(2, "Clubs"), card(13, "Diamonds")]
    deck = [card(r, "Clubs") for r in range(3, 9)]
    state = GameState(in_run=True, hand_size=4, discards_left=1, hand=hand, unseen=deck)
    assert best_discards(state, get_target("Pair")).options[0] == []
    # Only Clubs left to draw: throwing away the 3 other cards makes a Flush
    # certain, and so does throwing away more, but that's more cards.
    hand = [card(9, "Hearts"), card(2, "Clubs"), card(13, "Clubs"), card(4, "Spades"), card(10, "Diamonds")]
    deck = [card(r, "Clubs") for r in range(5, 9)] + [card(11, "Clubs")]
    state = GameState(in_run=True, hand_size=5, discards_left=1, hand=hand, unseen=deck)
    found = best_discards(state, get_target("Flush"))
    assert found.probability == 1
    assert found.options == [[0, 3, 4], [0, 1, 3, 4], [0, 2, 3, 4], [0, 1, 2, 3, 4]]  # the 2 before the King


def test_ties_in_size_keep_higher_ranks():
    hand = [card(14, "Hearts"), card(3, "Spades"), card(9, "Clubs")]
    options = [[0], [0, 2], [], [2], [0, 1], [1], [1, 2]]
    assert sorted(options, key=lambda o: _order(hand, o)) == [[], [1], [2], [0], [1, 2], [0, 1], [0, 2]]


def test_a_target_no_discard_can_make_only_keeps_the_hand():
    """B7: with only Stone Cards to draw, no discard can make a Pair. Every discard ties with keeping the hand
    at 0%, and the answer is keeping it, not all of them."""
    hand = [card(14, "Hearts"), card(3, "Spades"), card(9, "Clubs")]
    deck = [card(5, "Hearts", "m_stone")] * 3
    state = GameState(in_run=True, hand_size=3, discards_left=1, hand=hand, unseen=deck)
    found = best_discards(state, get_target("Pair"))
    assert found.probability == 0 and found.options == [[]]
    assert check(state, get_target("Pair")) == [[]]
    assert best_card_discards(state, parse_query("2+ aces")).options == [[]]


def test_discards_tied_with_keeping_the_hand_only_keep_it():
    """A hand that already holds its target ties with every discard keeping it: none is worth spending."""
    hand = [card(14, "Hearts"), card(14, "Spades"), card(9, "Clubs"), card(4, "Diamonds")]
    deck = [card(r, "Clubs") for r in (2, 5, 7, 11)]
    state = GameState(in_run=True, hand_size=4, discards_left=1, hand=hand, unseen=deck)
    found = best_discards(state, get_target("Pair"))
    assert found.probability == 1 and found.options == [[]]
    assert best_card_discards(state, parse_query("2+ aces")).options == [[]]


def test_identical_cards_are_one_option():
    hand = [card(3, "Spades"), card(3, "Spades"), card(3, "Spades"), card(14, "Hearts")]
    deck = [card(14, r) for r in ("Spades", "Clubs")] + [card(2, "Hearts")] * 3
    state = GameState(in_run=True, hand_size=4, discards_left=1, hand=hand, unseen=deck)
    options = check(state, get_target("Two Pair"))
    # Any of the 3s would do: only the leftmost are offered.
    threes = [[i for i in o if i < 3] for o in options]
    assert all(t == list(range(len(t))) for t in threes)


def test_stones_are_one_option():
    # Stones are exported without rank or suit, as the player sees them, so
    # two of them are the same card: throwing either is one option.
    stone = Card(enhancement="m_stone")
    hand = [stone, stone, card(14, "Spades"), card(13, "Diamonds")]
    # Only Aces to draw: anything thrown away draws one, but keeping the hand makes no Pair.
    state = GameState(in_run=True, hand_size=4, discards_left=1, hand=hand, unseen=[card(14, "Hearts")] * 4)
    options = check(state, get_target("Pair"))
    assert options[:2] == [[0], [3]] and [1] not in options


def test_selection_limit_and_no_discards():
    rng = random.Random(8)
    state = random_state(rng, select_limit=2)
    options = check(state, get_target("Flush"))
    assert max(map(len, options)) <= 2
    # Without discards, a hand can be played to throw cards away, if another is left after it.
    assert (best_discards(replace(state, discards_left=0, hands_left=2), get_target("Flush"))
            == best_discards(state, get_target("Flush")))
    last_hand = replace(state, discards_left=0, hands_left=1)
    found = best_discards(last_hand, get_target("Flush"))
    assert found.options == [[]]
    assert found.probability == evaluate_discard(last_hand, get_target("Flush"), []).probability


@pytest.mark.parametrize("jokers", [[], ["j_four_fingers", "j_shortcut"], ["j_smeared"]])
@pytest.mark.parametrize("seed", range(6))
def test_every_discard_tied_at_certain_odds_is_found(seed, jokers):
    # A pair in hand makes the best odds 1, so draws that miss rule discards out
    # (can_miss), which must never lose a tied one.
    state = random_state(random.Random(seed), hand=9, deck=12, jokers=[Joker(j) for j in jokers])
    check(state, combine([get_target(n) for n in ("Pair", "Flush", "Straight")]))
    check(state, get_target("Pair"))


def test_certain_only_with_several_hands_together():
    # The draw is one of two cards, one making a Flush and the other a Straight.
    hand = [card(10, "Spades"), card(11, "Spades"), card(12, "Spades"), card(13, "Spades"), card(2, "Hearts")]
    state = GameState(in_run=True, hand_size=5, discards_left=1, hand=hand,
                      unseen=[card(5, "Spades"), card(14, "Diamonds")])
    assert best_discards(state, get_target("Flush")).probability == Fraction(1, 2)
    assert best_discards(state, get_target("Straight")).probability == Fraction(1, 2)
    assert check(state, combine([get_target("Flush"), get_target("Straight")])) == [[4]]


@pytest.mark.parametrize("blind, discards, kw", [
    (None, 3, {}),
    (None, 0, {"dna_copies": 2}),
    ("The Serpent", 3, {}),
    ("The House", 3, {}),
    ("The Mark", 3, {}),
    ("Cerulean Bell", 3, {}),
    ("The Hook", 0, {}),
    ("Crimson Heart", 0, {"jokers": [Joker("j_four_fingers", debuff=True), Joker("j_shortcut")]}),
])
def test_a_miss_means_odds_below_1(blind, discards, kw):
    misses = played = 0
    for seed in range(8):
        rng = random.Random(seed)
        state = replace(random_state(rng, deck=10, blind=blind, **kw), discards_left=discards, hands_left=3)
        if blind in ("The House", "The Mark"):  # the last two cards go face down
            state = replace(state, unseen=[*state.unseen, *state.hand[-2:]],
                            hand=[*state.hand[:-2], *face_down(blind, 2)])
        for target in (get_target("Pair"), get_target("Straight"),
                       combine([get_target("Flush"), get_target("Three of a Kind")])):
            for discard in ([], [0], [1, 2], [0, 3, 5], [0, 1, 2, 3, 4]):
                if can_miss(state, target, discard, rng):
                    misses += 1
                    played += bool(discard)
                    assert evaluate_discard(state, target, discard).probability < 1, (seed, target, discard)
    # It gives up under Cerulean Bell, and finds misses otherwise: under The Hook after a play too.
    assert (misses == 0) == (blind == "Cerulean Bell")
    assert blind != "The Hook" or played


def test_no_miss_when_the_kept_cards_hold_the_target():
    hand = [card(5, "Spades"), card(5, "Hearts"), card(9, "Clubs")]
    state = GameState(in_run=True, hand_size=3, discards_left=1, hand=hand, unseen=[card(2, "Clubs"), card(3, "Clubs")])
    assert not can_miss(state, get_target("Pair"), [2], random.Random(0))
    assert can_miss(state, get_target("Pair"), [0], random.Random(0))


def test_cancelled():
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(Cancelled):
        best_discards(random_state(random.Random(0)), get_target("Flush"), cancel)


def test_the_hook_when_playing_to_throw_cards_away():
    rng = random.Random(9)
    state = random_state(rng, deck=10, blind="The Hook", discards_left=0, hands_left=2)
    for name in ("Pair", "Flush", "Three of a Kind"):
        check(state, get_target(name))


@pytest.mark.parametrize("jokers", [
    [Joker("j_four_fingers", debuff=True), Joker("j_joker"), Joker("j_shortcut")],
    # Smeared may be lost, telling apart cards that are alike now.
    [Joker("j_smeared"), Joker("j_four_fingers", debuff=True), Joker("j_joker")],
])
def test_crimson_heart_when_playing_to_throw_cards_away(jokers):
    # Cards alike under the current rules may not be under those after the play.
    state = random_state(random.Random(11), deck=10, blind="Crimson Heart", discards_left=0, hands_left=2,
                         jokers=jokers)
    for name in ("Straight", "Flush", "Straight Flush"):
        check(state, get_target(name))
    check(state, combine([get_target(n) for n in ("Pair", "Flush", "Straight")]))


def test_crimson_heart_card_queries():
    # Pareidolia may be lost: every card is a face card now, but not after the play.
    state = enhanced_state(random.Random(12), blind="Crimson Heart", discards_left=0, hands_left=2,
                           jokers=[Joker("j_pareidolia"), Joker("j_joker", debuff=True), Joker("j_smeared")])
    for text in ("2+ face cards", "at most 1 heart", "between 1 and 2 face cards of spades"):
        check(state, parse_query(text))


@pytest.mark.parametrize("jokers, blind, names", [
    ([], None, ["Full House", "Straight Flush", "Flush / Straight / Full House"]),
    (["j_four_fingers", "j_shortcut"], None, ["Straight Flush", "Flush / Straight / Full House"]),
    (["j_smeared", "j_four_fingers"], None, ["Straight Flush", "Flush House"]),
    ([], "The Mark", ["Pair", "Straight Flush"]),
    ([], "Cerulean Bell", ["Flush", "Full House"]),
    ([], "The Hook", ["Flush", "Two Pair"]),
])
def test_shared_work_gives_the_same_odds(jokers, blind, names):
    # The search shares the engine's work between discards (engine.Reuse), which
    # must give exactly the odds of working each one out alone. A full deck
    # with face-down cards and Wild Cards gives it many classes and patterns.
    rng = random.Random(10)
    cards = [card(r, s, "m_wild" if (r + len(s)) % 9 == 0 else "c_base") for s in SUITS for r in range(2, 15)]
    rng.shuffle(cards)
    hand = cards[:6] + face_down(blind, 2)
    state = GameState(in_run=True, hand_size=8, hands_left=3, discards_left=0 if blind == "The Hook" else 2,
                      hand=hand, unseen=cards[6:], blind=blind,
                      jokers=[Joker(j) for j in jokers])
    if blind == "Cerulean Bell":
        state = replace(state, hand=[replace(c, forced=i == 1) for i, c in enumerate(hand)])
    discards = [[]] + [list(d) for n in (1, 2) for d in combinations(range(8), n)]
    for name in names:
        target = combine([get_target(n) for n in name.split(" / ")])
        reuse = Reuse(state.hand)
        for d in discards:
            alone = evaluate_discard(state, target, d).probability
            assert evaluate_discard(state, target, d, reuse=reuse).probability == alone, (name, d)


QUERIES = ["queen", "2+ hearts", "3+ face cards", "at most 1 heart", "exactly 2 spades",
           "between 1 and 2 even", "no face cards", "lucky", "not sealed"]


def enhanced_state(rng: random.Random, **kw) -> GameState:
    """A random state whose cards are sometimes enhanced, sealed or debuffed."""
    def vary(c: Card) -> Card:
        return replace(c, enhancement=rng.choice(["c_base"] * 4 + ["m_lucky", "m_wild", "m_stone"]),
                       seal=rng.choice([None] * 3 + ["Red"]), debuff=rng.random() < 0.1)
    state = random_state(rng, deck=10, **kw)
    return replace(state, hand=[vary(c) for c in state.hand], unseen=[vary(c) for c in state.unseen])


@pytest.mark.parametrize("seed", range(4))
def test_card_queries_match_trying_every_discard(seed):
    state = enhanced_state(random.Random(seed))
    for text in QUERIES:
        check(state, parse_query(text))


def test_card_queries_keep_matching_cards():
    # Throwing a queen away for one draw can only lose one: keep them, throw the rest.
    hand = [card(12, "Hearts"), card(2, "Clubs"), card(12, "Spades"), card(3, "Clubs"), card(4, "Clubs")]
    deck = [card(12, "Clubs")] + [card(r, "Diamonds") for r in range(5, 12)]
    state = GameState(in_run=True, hand_size=5, discards_left=1, hand=hand, unseen=deck)
    assert check(state, parse_query("3+ queens")) == [[1, 3, 4]]
    # At most one: throwing both away is certain, as only one is left to draw.
    assert check(state, parse_query("at most 1 queen"))[0] == [0, 2]


@pytest.mark.parametrize("blind", ["The House", "The Mark", "Cerulean Bell", "The Serpent"])
def test_card_queries_with_bosses(blind):
    rng = random.Random(blind)
    state = enhanced_state(rng, blind=blind)
    if blind in ("The House", "The Mark"):
        state = replace(state, hand=state.hand[:6] + face_down(blind, 2),
                        unseen=state.unseen + [card(11, "Spades"), card(13, "Hearts")])
    if blind == "Cerulean Bell":
        state = replace(state, hand=[replace(c, forced=i == 2) for i, c in enumerate(state.hand)])
    for text in ("king", "2+ face cards", "at most 1 heart", "between 1 and 2 hearts"):
        check(state, parse_query(text))


def test_card_queries_with_the_hook():
    state = enhanced_state(random.Random(9), blind="The Hook", discards_left=0, hands_left=2)
    for text in ("queen", "2+ hearts", "at most 1 face card"):
        check(state, parse_query(text))


def test_card_query_search_cancelled():
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(Cancelled):
        best_card_discards(random_state(random.Random(0)), parse_query("queen"), cancel)


@pytest.mark.parametrize("copies", [1, 2])
@pytest.mark.parametrize("blind", [None, "The Hook", "The Serpent", "Cerulean Bell"])
def test_dna_when_playing_a_lone_card(copies, blind):
    # A card thrown away with DNA comes back, which isn't like a discard for the
    # search's groups and relabelling.
    state = random_state(random.Random(21), deck=10, blind=blind, discards_left=0, hands_left=2, dna_copies=copies)
    if blind == "Cerulean Bell":
        state = replace(state, hand=[replace(c, forced=i == 0) for i, c in enumerate(state.hand)])
    for name in ("Pair", "Two Pair", "Three of a Kind", "Flush", "Full House"):
        check(state, get_target(name))
    check(state, combine([get_target(n) for n in ("Three of a Kind", "Flush")]))
    for text in ("2+ spades", "at most 1 heart"):
        check(state, parse_query(text))


def test_dna_never_recommends_playing_a_lone_card_for_nothing():
    # With no Pair in hand, a lone card played comes back, so it can't make one.
    hand = [card(3, "Hearts"), card(5, "Clubs"), card(7, "Spades"), card(9, "Hearts"), card(13, "Diamonds")]
    deck = [card(3, "Spades"), card(5, "Hearts"), card(7, "Clubs"), card(9, "Clubs"), card(13, "Spades")]
    state = GameState(in_run=True, hand_size=5, discards_left=0, hands_left=2, dna_copies=1, hand=hand, unseen=deck)
    options = check(state, get_target("Pair"))
    assert all(len(o) != 1 for o in options)


def test_dna_face_down_cards():
    rng = random.Random(22)
    state = random_state(rng, deck=10, discards_left=0, hands_left=2, dna_copies=1)
    hidden = state.hand[-2:]
    state = replace(state, hand=state.hand[:-2] + [Card(hidden=True)] * 2, unseen=[*state.unseen, *hidden])
    for name in ("Pair", "Flush"):
        check(state, get_target(name))


# --- A search given up on (docs/probability-model.md#best-discard) -------------------


class StopAfter:
    """A `cancel` that's set after it has been asked `n` times: a search stopped part of the way."""

    def __init__(self, n: int):
        self.n = n

    def is_set(self) -> bool:
        self.n -= 1
        return self.n < 0


def given_up(search, state, target, asked: int) -> Progress:
    progress = Progress()
    with pytest.raises(Cancelled):
        search(state, target, StopAfter(asked), progress)
    return progress


@pytest.mark.parametrize("seed", range(4))
def test_a_search_given_up_answers_from_estimates(seed):
    """Stopped part of the way, the search's estimates find a discard as good as the best, or nearly (within a
    point: estimates can't tell much closer), whose odds are in the likely range it gives."""
    rng = random.Random(seed)
    state = random_state(rng, jokers=[Joker("j_four_fingers"), Joker("j_shortcut")] if seed % 2 else [])
    targets = [get_target(n) for n in ("Straight", "Flush", "Full House")]
    targets.append(combine(targets[:2]))
    for target in targets:
        exact = best_discards(state, target)
        if evaluate_discard(state, target, []).probability == 1:
            assert exact == Search([[]], Fraction(1))  # settled by keeping the hand: too quick to give up on
            continue
        progress = given_up(best_discards, state, target, rng.randint(1, 30))
        found = estimated_best(progress, None, 1.0)
        assert found.estimated is not None and found.estimated.draws
        p = evaluate_discard(state, target, found.options[0]).probability
        assert p >= exact.probability - Fraction(1, 100), target.name
        assert found.estimated.low <= p <= found.estimated.high, target.name
        assert {cards_of(state, o) for o in found.options} == {cards_of(state, found.options[0])} | {
            cards_of(state, o) for o in found.options}  # one choice's options, or ties found exactly


def test_a_search_records_what_it_found_before_it_was_given_up():
    """Its choices, their exact odds as they're found, and for several hands each one's bounds. (A full search of
    Straight here asks whether to stop 1401 times, and of the two hands 1444, mostly for the bounds.)"""
    state = random_state(random.Random(5))
    target = get_target("Straight")
    progress = given_up(best_discards, state, target, 700)
    laid, found = progress.laid, progress.standings
    assert laid.choices and len(laid.discards) == len(laid.choices)
    assert 0 < len(found.exact) < len(laid.choices)
    assert all(evaluate_discard(state, target, laid.discards[j]).probability == p for j, p in found.exact.items())
    target = combine([get_target("Flush"), get_target("Straight")])
    progress = given_up(best_discards, state, target, 700)
    laid, found = progress.laid, progress.standings
    known = [j for j, high in enumerate(found.highs) if high < 1 or found.lows[j] > 0]
    assert 0 < len(known) < len(laid.choices)
    assert all(found.lows[j] <= evaluate_discard(state, target, laid.discards[j]).probability <= found.highs[j]
               for j in known)


def estimated_choices(ranges: list) -> Search:
    """estimated_best over keeping a hand of 5 and throwing away each card alone, each estimated as given
    (keeping the hand first): a likely range, or exact odds."""
    state = GameState(in_run=True, hand_size=5, discards_left=1, hand=[card(r, "Spades") for r in (2, 4, 6, 8, 10)],
                      unseen=[card(14, "Hearts")] * 5)
    choices = [None, *[tuple(int(g == i) for g in range(5)) for i in range(len(ranges) - 1)]]
    by_discard = {}

    def estimate(discard, cancel, seconds):
        return by_discard[tuple(discard)]

    progress = Progress()
    discards = [[i for i in range(5) if counts and counts[i]] for counts in choices]
    progress.start(state, Plan([[i] for i in range(5)], None, choices, discards, {}), Standings(len(choices)), estimate)
    for discard, r in zip(discards, ranges):
        by_discard[tuple(discard)] = r if isinstance(r, Fraction) else Estimate(sum(r) / 2, *r, 1000, True)
    found = estimated_best(progress, None, 0.2)
    assert found is not None
    return found


def test_a_search_given_up_keeps_the_hand_unless_a_discard_is_clearly_better():
    """By estimates, a discard is the answer only if its likely range is above keeping's: one that may be no
    better isn't worth spending."""
    found = estimated_choices([(0.40, 0.50), (0.45, 0.55)])
    assert found.options == [[]] and found.estimated == Estimated(Fraction(2, 5), Fraction(1, 2), True)
    found = estimated_choices([(0.30, 0.40), (0.45, 0.55)])
    assert found.options == [[0]] and found.estimated == Estimated(Fraction(9, 20), Fraction(11, 20), True)
    found = estimated_choices([Fraction(1, 2), (0.45, 0.60)])  # keeping's odds exact
    assert found.options == [[]] and found.estimated == Estimated(Fraction(1, 2), Fraction(1, 2), True)
    found = estimated_choices([(0.30, 0.40), Fraction(1, 2), Fraction(1, 2)])  # discards tied exactly
    assert found.options == [[0], [1]] and found.estimated is not None
    found = estimated_choices([Fraction(1, 2), Fraction(1, 2), (0.30, 0.40)])  # tied exactly with keeping
    assert found.options == [[]]


def test_a_search_given_up_compares_every_discard_with_keeping_the_hand():
    """Keeping the hand isn't dropped with the half of the choices whose ranges reach least far, while it still
    overlaps the best's: every one of these discards may be no better."""
    found = estimated_choices([(0.40, 0.52), (0.50, 0.60), (0.49, 0.59), (0.48, 0.58), (0.47, 0.57)])
    assert found.options == [[]]


def test_a_search_given_up_before_its_choices_has_no_answer():
    assert estimated_best(Progress()) is None


def test_a_search_is_overdue_once_its_pace_would_take_it_well_past_its_limit():
    """At the pace of its calls so far, those left must take it past PACE_SLACK times its limit, and not before
    PACE_FROM seconds. A call still running counts as if it ended now, and calls side by side share the work."""
    pace = Pace()
    pace.done, pace.spent = 10, 10.0  # a second each
    pace.left = lambda: 40
    assert not pace.overdue(PACE_FROM - 0.01, 10.0, 100.0)  # too soon to judge
    assert pace.overdue(PACE_FROM, 10.0, 100.0)  # 40 s more, past 15 s
    assert not pace.overdue(PACE_FROM, 30.0, 100.0)  # 43 s in all, within 45 s
    assert not pace.overdue(PACE_FROM, 10.0, 100.0, width=4)  # 10 s more, 4 at a time
    pace.left = lambda: 0
    assert not pace.overdue(29.0, 20.0, 100.0)  # nothing left: it's about to finish
    stuck = Pace()  # one call, running for 5 s, 10 more to come
    stuck.running, stuck.left = {"call": 95.0}, lambda: 10
    assert stuck.overdue(5.0, 30.0, 100.0)  # 5 + 10 * 5 = 55 s, past 45 s
    assert not stuck.overdue(5.0, 30.0, 99.0)  # running for 4 s: 4 + 10 * 4 = 44 s, within it
    assert not Pace().overdue(10.0, 1.0, 100.0)  # no calls yet: nothing to judge by
    assert PACE_SLACK == 1.5


def test_a_card_query_search_given_up_answers_exactly():
    """Without face-down cards in the hand's sorts, a card query's odds are quick: the answer is exact, unmarked."""
    state = random_state(random.Random(2))
    query = parse_query("at least 5 hearts")  # the hand doesn't hold them, which would settle it
    found = estimated_best(given_up(best_card_discards, state, query, 3), None, 1.0)
    assert found == best_card_discards(state, query)


FOUR_FINGERS_SHORTCUT = [Joker("j_four_fingers"), Joker("j_shortcut")]


@pytest.mark.parametrize("row", [
    get_target("Straight"), combine([get_target("Straight"), get_target("Straight Flush")]),
    parse_query("at least 1 spade")], ids=lambda row: getattr(row, "name", None) or row.text)
def test_a_hand_certain_to_hold_its_target_is_the_answer_at_once(monkeypatch, row):
    """Keeping the hand wins every tie, so with odds of 1 no discard's odds are worked out."""
    hand = [card(r, SUITS[r % 4]) for r in range(2, 13)]
    state = GameState(in_run=True, hand_size=11, discards_left=3, hand=hand, jokers=FOUR_FINGERS_SHORTCUT,
                      unseen=[card(r, s) for s in SUITS for r in range(2, 15) if card(r, s) not in hand])
    asked = []
    real = search.choice_odds
    monkeypatch.setattr(search, "choice_odds",
                        lambda state, goal, discard, *rest: asked.append(discard) or real(state, goal, discard, *rest))
    find = best_card_discards if isinstance(row, CardQuery) else best_discards
    assert find(state, row) == Search([[]], Fraction(1))
    assert asked and not any(asked)


def test_a_hand_certain_only_of_any_of_several_is_the_answer_before_the_others_odds(monkeypatch):
    """With its last card face down, one suit or rank away from both, the hand holds a Flush or a Straight for
    sure, though neither alone: its own odds are worked out as soon as their sum reaches 1."""
    hand = [*[card(r, "Hearts") for r in (5, 6, 7, 8)], Card(hidden=True)]
    state = GameState(in_run=True, hand_size=5, discards_left=3, hand=hand,
                      unseen=[card(2, "Hearts"), card(9, "Clubs"), card(4, "Spades")])
    target = combine([get_target("Flush"), get_target("Straight")])
    assert all(0 < evaluate_discard(state, get_target(h), []).probability < 1 for h in target.hands)
    asked = []
    real = search.choice_odds
    monkeypatch.setattr(search, "choice_odds",
                        lambda state, goal, discard, *rest: asked.append(discard) or real(state, goal, discard, *rest))
    assert best_discards(state, target) == Search([[]], Fraction(1))
    assert asked == [[], [], []]


def test_a_search_given_up_with_the_hand_certain_keeps_it_unmarked():
    found = Standings(3)
    found.record((None, [KEEP]), Fraction(1))
    progress = Progress()

    def estimate(*_):
        raise AssertionError("nothing needs estimating")
    progress.start(random_state(random.Random(0), hand=2), Plan([[0], [1]], None, [None, (1, 0), (0, 1)],
                                                              [[], [0], [1]], {}), found, estimate)
    assert estimated_best(progress, None, 1.0) == Search([[]], Fraction(1))


def test_the_standings_ask_only_for_what_can_still_be_the_answer():
    """Two hands' odds, choice by choice, then the choices' own by upper bound: not those that can't do better
    than keeping the hand, those whose bounds meet, or a second one with the same key."""
    found = Standings(6, ["Flush", "Straight"])
    keys: list[object] = [0, 1, 2, 3, 4, 5]
    alone = {"Flush": [Fraction(n, 10) for n in (2, 1, 4, 5, 3, 3)],
             "Straight": [Fraction(n, 10) for n in (2, 1, 0, 2, 3, 3)]}
    found.add_hands({"Flush": keys, "Straight": keys})
    asked = []
    while (ask := found.next()) is not None:
        asked.append(ask)
        hand, js = ask
        found.record(ask, alone[hand][js[0]])
    assert asked == [(hand, [j]) for j in range(6) for hand in ("Flush", "Straight")]
    assert found.bar == Fraction(1, 2) and found.exact == {2: Fraction(2, 5)}  # its bounds meet
    assert [j for j in range(6) if found.open(j)] == [3, 4, 5]  # keeping's 0.4 at most is below 0.5
    found.add_row([0, 1, 2, 3, "alike", "alike"])
    assert found.left() == 2
    first = found.next()
    assert first == (None, [3])
    found.again(first)
    assert found.next() == first  # it was stopped
    found.record(first, Fraction(11, 20))
    second = found.next()
    assert second == (None, [4, 5])
    found.record(second, Fraction(11, 20))
    assert found.next() is None and not found.undecided()
    assert found.best() == ([3, 4, 5], Fraction(11, 20))

    tied = Standings(2)  # a discard no better than keeping the hand can't be the answer
    tied.record((None, [KEEP]), Fraction(1, 2))
    tied.highs[1] = Fraction(1, 2)
    assert not tied.undecided()


@pytest.mark.parametrize("hands", [("Flush",), ("Flush", "Straight")])
def test_the_pace_counts_the_discards_while_keeping_a_face_down_hand_is_worked_out(monkeypatch, hands):
    """Keeping it can take seconds, so a search that can't finish has to be given up on during it."""
    state = random_state(random.Random(0))
    state = replace(state, hand=[*state.hand[:-1], Card(hidden=True)], unseen=[*state.unseen, state.hand[-1]])
    progress, left = Progress(), []
    real = search.choice_odds
    monkeypatch.setattr(search, "choice_odds",
                        lambda state, goal, discard, *rest: left.append((discard, progress.pace.left()))
                        or real(state, goal, discard, *rest))
    best_discards(state, combine([get_target(h) for h in hands]), None, progress)
    assert left[0][0] == [] and left[0][1] >= len(left) // 2 > 5
