"""The perf scenarios' exact results, without timings.

A plain `pytest` (and so CI) checks all but those in SLOW, which are marked
`slow`: `pytest -m slow` checks them, as .github/workflows/fuzz.yml does weekly.
test_perf.py checks the same results along with timings, which need this
machine's baseline.json. These tests need no baseline.
"""

import pytest

from perfdata import load_expected
from scenarios import SCENARIOS, Scenario

EXPECTED = load_expected()

# The scenarios whose mean in baseline.json is 0.5 s or more, which would take
# most of the run's time. Keep it in step when adding slow scenarios.
SLOW = {
    "wild | 8 unknown: The House (all face-down) | Straight Flush | Four Fingers",
    "wild | 8 unknown: The House (all face-down) | Full House + Straight Flush (any) | Four Fingers",
    "standard | 8 unknown: The Mark, 3 face-down, draw 5 | Full House + Straight Flush (any) | Four Fingers",
    "wild | 7 unknown: 2 face-down, draw 5 | Straight Flush | Four Fingers + Shortcut",
    "wild | 8 unknown: The House (all face-down) | Straight Flush | Four Fingers + Shortcut",
    "wild | 8 unknown: The House (all face-down) | Full House + Straight Flush (any) | Four Fingers + Shortcut",
    "standard | Keep 3, draw 5, Cerulean Bell | Straight Flush | Four Fingers + Shortcut",
    "standard | Keep 3, draw 5, Cerulean Bell | Full House + Straight Flush (any) | Four Fingers + Shortcut",
    "standard | 8 unknown: The Mark, 3 face-down, draw 5 | Straight Flush | Four Fingers + Shortcut",
    "standard | 8 unknown: The Mark, 3 face-down, draw 5 | Full House + Straight Flush (any) | Four Fingers + Shortcut",
    "wild | 8 unknown: The House (all face-down) | Full House + Straight Flush (any) "
    "| Four Fingers + Shortcut + Smeared",
    "standard | Best discard: 8 cards | Straight Flush | Four Fingers + Shortcut",
    "standard | Best discard: 8 cards, two pairs | Straight Flush | Four Fingers + Shortcut",
    "standard | Best discard: 10 cards | Straight Flush | Four Fingers + Shortcut",
    "standard | Best discard: 8 cards, Crimson Heart, played, Joker debuffed | Straight Flush "
    "| Four Fingers + Shortcut",
    "standard | Best discard: 8 cards, Crimson Heart, played, Four Fingers debuffed | Straight Flush | Shortcut",
    # The hand's sorts (Situation.sorts).
    "standard | 6 unknown: The Mark, 3 face-down, draw 3, sorted by rank | Full House + Straight Flush (any) "
    "| No jokers",
    "standard | 7 unknown: 2 face-down, draw 5, sorted by rank | Straight Flush | Four Fingers + Shortcut",
    "standard | 7 unknown: 2 face-down, draw 5, sorted by rank | Full House + Straight Flush (any) "
    "| Four Fingers + Shortcut",
    "standard | 7 unknown: 2 face-down, draw 5, sorted by suit | Straight Flush | Four Fingers + Shortcut",
    "standard | 7 unknown: 2 face-down, draw 5, sorted by suit | Full House + Straight Flush (any) "
    "| Four Fingers + Shortcut",
    "standard | 7 unknown: 2 face-down, draw 5, sorted by suit | Full House + Straight Flush (any) | No jokers",
    "standard | 6 unknown: The Mark, 3 face-down, draw 3, sorted by rank | Straight Flush | Four Fingers + Shortcut",
    "standard | 6 unknown: The Mark, 3 face-down, draw 3, sorted by rank | Full House + Straight Flush (any) "
    "| Four Fingers + Shortcut",
    "standard | 8 unknown: The House (all face-down), sorted by rank, the 3 in the middle discarded | Flush "
    "| Four Fingers + Shortcut",
    "standard | Best discard: 8 cards, 2 face-down, sorted by rank | Straight Flush | Four Fingers + Shortcut",
    "standard | Best discard: 8 cards, 2 face-down, sorted by rank | Flush + Straight + Full House (any) "
    "| Four Fingers + Shortcut",
    "standard | Best discard: 8 cards, 2 face-down, sorted both ways | Straight Flush | Four Fingers + Shortcut",
    "standard | Best discard: 11 cards, holding no target | Flush + Straight + Full House (any) | No jokers",
    *(f"standard | Best discard: The House {s} | {t} | No jokers"
      for s in ("(all face-down), sorted by rank", "after its first discard, sorted by rank before and after")
      for t in ("Flush", "Full House", "Pair")),
    "standard | 7 unknown: 2 face-down, draw 5, sorted by rank, The Hook, played | Straight Flush | No jokers",
    *(f"standard | 7 unknown: 2 face-down, draw 5, sorted by rank, Cerulean Bell | {t} | No jokers"
      for t in ("Full House", "Straight Flush")),
    *(f"standard | 8 unknown: The House (all face-down), sorted both ways | {t} | No jokers"
      for t in ("Pair", "Straight Flush")),
    *(f"standard | Keep {k}, The Hook takes 2, draw {8 - k + 2}, played | {t} | Four Fingers + Shortcut"
      for k in (3, 6) for t in ("Straight Flush", "Full House + Straight Flush (any)")),
}


def test_every_scenario_has_an_expected_result():
    ids = {s.id for s in SCENARIOS}
    assert sorted(ids - EXPECTED.keys()) == [], "check them, then run benchmark.py -k <id> --update-expected"
    assert sorted(EXPECTED.keys() - ids) == [], "expected.json has results for scenarios that are gone"
    assert sorted(SLOW - ids) == [], "SLOW names scenarios that are gone"


@pytest.mark.parametrize("scenario", [
    pytest.param(s, id=s.id, marks=pytest.mark.slow if s.id in SLOW else ()) for s in SCENARIOS])
def test_scenario_result(scenario: Scenario):
    assert str(scenario.run()) == EXPECTED[scenario.id]
