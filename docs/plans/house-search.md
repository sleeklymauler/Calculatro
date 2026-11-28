# Best discard with many face-down cards

Ideas for making the best-discard search fast when the hand's sorts tell about many face-down cards, as on
The House's first hand, or most of a hand after its first discard ([Partly face-down
hands](#partly-face-down-hands)). Nothing here is built yet: the plan is to come back to it. The numbers are
from prototypes measured on 2026-11-27 and 28, which aren't in the repo; idea 1's core is sketched below.

The case is the benchmark scenario "Best discard: The House (all face-down), sorted by rank", Flush, no jokers
(`SEARCH_HOUSE` in `tests/perf/scenarios.py`): the 8-card benchmark hand (7♥ 8♥ 9♠ Q♣ K♦ 3♠ 5♦ J♥) all face
down, seen sorted by rank. Sorted, it's K♦ Q♣ J♥ 9♠ 8♥ 7♥ 5♦ 3♠, hand indices 4 3 7 2 1 0 6 5. Full House on
the same hand would be a better benchmark, but takes hours today.

## Where the time goes

- **Every discard is worked out.** A face-down card in the sorts is a group of its own (`search._hidden_group`),
  and discards aren't relabelled, so all 219 discards of up to 5 cards need their exact odds. Without the
  sorts the face-down cards are one group, and there are 6.
- **Most discards are slow.** A few are quick for Flush (7♥, 7♥ 8♥, 7♥ 8♥ 9♠: 30-70 ms), but 25 of the
  30 measured took over a second (7♥ 9♠: 4.2 s), even throwing away only the highest card, K♦. For Full House, 7♥ took 2.6 s,
  and three discards that split the sort (7♥ 9♠; 8♥ Q♣ 5♦; 7♥ 9♠ Q♣ 3♠) 166-222 s each. Which discards
  are quick wasn't worked out: windows split by their edge cards (`engine.evidence._split`) cover some,
  and the rest are summed by `posterior.summed`.
- **Most of it is the posterior.** One Flush discard, 7♥ and 9♠ (hand indices 0 and 2), took 4.2 s: 3.3 s
  in `summed` and 0.8 s evaluating its 840 branches (measured without a `Reuse`). `summed` steps through
  each state and each card that could come next, about a million times here, with the frontier card in the
  state, and builds sorted tuples for each step. The same posterior is then summed again from the start for
  every discard.
- **The whole search** took 416 s on one core (`benchmark.py`, 2026-11-27) and peaked at 3.75 GB, so in the
  app it's given up on at the memory limit (2 GB by default) or at `Limits.search`, whichever comes first. Its
  answer: 7.78%, throwing away 7♥ 9♠ Q♣ 3♠ or 8♥ K♦ 5♦ J♥.
- **The estimates can't tell the discards apart.** In 20 s the exact search finished 15 of 219 discards. The
  fallback (`search.estimated_best`) only starts after `Limits.search`, 30 s, and its first estimate of each
  discard, 20 ms, is about 3 points either side, where the discards' odds differ by about half a point
  (6.2% to 7.8%). After 35 s it picked 5♦ J♥, at 7.31%, 0.47 points below the best.

## Ideas

In the order to take them. 1 and 2 together make the common cases exact, which matters more than a better
estimate.

### 1. Walk a sorted run of face-down cards in sort order

With one sort, every card face down and no two alike in print, each set of 8 unseen cards is as likely as any
other, and the k-th card of the sort is the k-th highest of the set. So a discard's posterior can be built by
walking the unseen cards once, highest first, each either skipped or put in the next slot, and merging states
by the slot reached and what the odds see of the cards so far (the `_labels` of those kept and those gone).
There's no frontier card in the state, and no card that could come next to try: each card is one step.

```python
layer = {(0, kept0, gone0): 1}  # slot reached, what's seen of the kept and gone cards: weight
for card in unseen_sorted_highest_first:
    following = dict(layer)  # skipped
    for (slot, kept, gone), weight in layer.items():
        if slot < n:
            key = (slot + 1, kept, gone + label(card)) if gone_slot[slot] else (slot + 1, kept + label(card), gone)
            following[key] = following.get(key, 0) + weight
    layer = following
branches = {(kept, gone): w for (slot, kept, gone), w in layer.items() if slot == n}
```

What the states hold decides whether it's quick:

- **Flush** (suits only): kept and gone suit counts. 26 ms a discard, against 3.3 s in `summed`, with 840
  branches, as `summed` has. With idea 2, **all 219 discards exactly in 6.2 s** (416 s today), with the same answer.
- **Of-a-kind hands that ignore suits** (Pair, Two Pair, Three of a Kind, Full House, Four of a Kind, whose
  ranks `search._relabelled` finds symmetric; only Full House was measured):
  walking in rank order, a rank is finished once the walk passes it, so the state is the open rank's
  (kept, gone) and the sorted list of the finished ranks' (kept, gone): at most 324 states. Full House: **all
  219 discards exactly in 0.87 s**, against minutes for each discard that splits the sort today.
  With each rank its own class instead, the states reached 196,210 and two discards took 156 s.
- In general, a symmetric axis that's the sort's first key (ranks in a rank sort, suits in a suit sort) closes
  as the walk passes; one that's the second key (suits in a rank sort) keeps a count for each, which is fine
  for 4 suits.

The odds matched the engine's exact fractions on 5 discards (7♥; 7♥ 9♠; 8♥ Q♣ 5♦; 7♥ 9♠ Q♣ 3♠ for Full
House, and two for Flush). The best Flush discard throws away every other card of the sort (7.78%, keeping
the hand 6.96%), and the best Full House discard the lowest four (11.14%).

What the prototype assumed, and the work to go beyond it:

- **One sort.** Sorted both ways, the cards aren't a chain any more, and `summed` stays.
- **Face-up cards in the sort**: they're checks on the walk, and an earlier sort of the same mode can be the
  chain. Prototyped too: see [Partly face-down hands](#partly-face-down-hands).
- **Cards alike in print** (copies, Stones) tie, and need `tie_factor`. Marked cards (The Mark) and
  `marked_rest` need their face-card weighting. Cards discarded face down after the sort are slots like the
  others, with gone labels.
- **No symmetry.** Straight and Straight Flush can't merge ranks, so the states are as many as with each rank
  its own class: too slow. Those stay on the estimates (idea 3), as do Four Fingers + Shortcut.

It would be a fast path in `posterior.summed` (or in `engine.evidence._posterior_for`, which calls it) when the
latent cards form such a run, checked against `tests/state_oracle.py` in `tests/test_posterior.py` and by the
fuzz tests (`-m fuzz`), and checking `cancel` at most 0.1 s apart, with a case in `tests/test_cancel.py`.
The symmetric merge needs to know the target's symmetric axis, which `search._relabelled` already works out,
so the label passed to the posterior would carry it.

### 2. Share branch odds between discards

A branch's odds depend on the discard only through how many cards it throws away, the kept face-up cards,
and the labels of the kept and gone face-down cards. Discards of the same size reach the same branches, so
one cache for the whole search, kept in `Reuse`, saves most of the evaluations: Flush needed 4,950 for all
219 discards instead of about 184,000 (840 each), and Full House 337. Most of idea 1's 6.2 s for Flush is
these evaluations, and merging them by suit symmetry (sorted (kept, gone) per suit) would cut them by about
4 again. Check first how much `Reuse`'s results already share in the real search: the profile above ran
without it.

### 3. Estimate every discard from the same deals

`estimated_best` estimates each discard from deals of its own. Drawing the deals once and scoring every
discard on each, with the odds cached by what's seen of the kept and gone cards across deals and discards,
did 843 deals of all 219 discards in 3 s, with 4,067 engine evaluations. Its top pick (8♥ Q♣ 5♦, 7.69%)
was 0.09 points below the best, against 0.47 for today's fallback after 35 s. The differences between
discards weren't much more precise than each discard's own estimate (a standard error of about 0.004 both
ways), since each discard keeps different cards of a deal, so it ranks discards well but rarely proves a
winner. That's what it's for: idea 4, and the targets idea 1 can't help (Straight, Straight Flush, Four
Fingers + Shortcut, sorted both ways).

### 4. Work the choices out in a better order

For a single target every choice's upper bound is 1, so `best_discards` takes them in the order `_counts`
makes them, keeping the hand first. Taking them in the order of a quick estimate (idea 3), the discards worked
out before `Limits.search` would be the likely winners, and a search given up on would answer from better
ones. The bounds of "Any target" still come first.

### 5. Answer from estimates sooner

Today nothing shows for 30 s, then up to 5 s more. When the first exact choices are clearly slow, the app
could send the marked estimate at once and the exact answer when it's ready. That needs the mod to take a
second reply to the same request as a replacement: `receive_search` now drops options when a later payload
has others, and the button then asks again. It changes the odds file's shape, so bump `odds_schema` and
`overlay.SCHEMA` together, and it needs trying in game. With ideas 1 and 2 most of these searches would
finish before it matters, so it comes last.

## Partly face-down hands

None of this needs every card face down. Ideas 2 to 5 don't depend on how many are: any discard of a hand
whose sorts tell about face-down cards is averaged over branches (2), estimated from deals of whichever cards
are face down (3), and ordered and answered the same way (4, 5). Idea 2's key then has the kept face-up cards
in it too. Idea 1 needs the face-down cards to be one chain in one order, which face-up cards don't break.

### Face-up cards are checks on the walk

A sort orders cards by rank then suit (or suit then rank), so each unseen card sorts either above a face-up
card or below it: a face-up card splits the unseen cards cleanly. When the walk passes a face-up card's
place, it keeps only the states that have filled every slot above it and none below it. Slots fill in the
chain's order, so that's a range of slots reached, a check on the state and no more state. It's the same thing
windows rely on today (a run between face-up neighbours, uniform over the sets of its candidates), but it
doesn't mind the run's cards meeting different fates, which is what's slow now.

### The House after its first discard

The case that matters most, as the hand is still mostly face down: 3 of the first hand discarded face down and
3 drawn face up, so 5 face down and 3 face up. It's the benchmark scenario "Best discard: The House after its
first discard, sorted by rank before and after", Flush, no jokers (`SEARCH_HOUSE_AFTER`, the odds scenarios'
`HOUSE_EARLIER` hand): the first hand's sort (A♠ K♦ Q♣ J♥ 10♦ 6♣ 5♦ 3♠, all face down, A♠ 10♦ 6♣ since
discarded face down), then the hand sorted again, K♦ Q♣ J♥ 9♠ 8♥ 7♥ 5♦ 3♠, with 9♠ 8♥ 7♥ face up.

- **Today:** 456 s on one core, peaking at 1.6 GB, so in the app it's given up on at `Limits.search`.
  Its answer: 14.42%, throwing away 9♠ and Q♣. Other targets are slower: in 2 minutes Pair finished 13 of its
  219 discards, Straight 11, Full House 2 and Straight Flush 1. Each discard takes about 4.4 s for Flush
  (case 3 in [face-down.md](../performance/face-down.md#whats-still-slow)).
- **The chain** is the first hand's sort: its 8 slots, highest first, are the 8 first cards, 5 still in hand and
  3 gone. The second sort adds no face-down card, only the 3 face-up ones, which are checks: above slot 6 and
  below slot 3, so the walk must have reached 4 to 6 slots when it passes each. The 3 face-down discards are
  slots with gone labels, as are the cards thrown away now.
- **Prototyped**, Flush: **all 162 choices exactly in 20 s**, with 26,595 branch evaluations, and the same
  answer as the search (333196665/2310665126). The odds matched the engine's exact fractions on the 4 discards
  checked (each about 4.4 s in the engine). The branch cache's key had the face-up cards thrown away in it,
  which shares less than idea 2's, and most of the 20 s is those evaluations.

### Which sorts make one chain

- **Sorts of the same mode** agree with one order of every card in them, so their face-down cards are one chain
  if together they say how every two of them compare. Then each known card in any of them is a check on the
  slots it sits between, as above. That holds when one sort has every face-down card, as The House's first
  hand's does.
- **The Fish** (cards drawn face down after a play): face-down cards kept from the hand before are in the
  earlier sort, those drawn since only in the current one, and the current one has them all. So the current
  sort is the chain, and the earlier sort's known cards are checks on the slots of the cards kept. Not if a
  face-down card has been discarded face down since: it's in the earlier sort only (two chains, below). Untried.
- **Two chains in one order** (face-down cards no sort compares, such as some discarded face down in one hand
  and some drawn face down in a later one): a slot count for each chain, so the states grow by the product of
  their lengths. Fine for short chains, untried.
- **A rank sort and a suit sort together** aren't one order (`THE_HOUSE_BOTH`, the "sorted both ways" scenarios):
  `summed` stays, and the estimates (idea 3).
- **Suit sorts** work the same in suit order: for Flush under a suit sort, suits close as the walk passes,
  as ranks do for Full House under a rank sort.
- **The Mark, ties, DNA**: as in idea 1's assumptions.

## Done

- The benchmark scenarios `SEARCH_HOUSE` and `SEARCH_HOUSE_AFTER` (whose `Hand` can now have earlier sorts),
  in `test_expected.SLOW`.
