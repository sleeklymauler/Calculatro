# Face-down cards in the hand's sorts

What the odds cost when the hand's sorts narrow down its face-down cards, and which cases are still
slow. How the model works is in
[probability-model.md](../probability-model.md#face-down-cards-in-the-hands-sorts). The benchmarks are
the "sorted" scenarios in `tests/perf/scenarios.py`.

This page was moved here from the plan the sorts were built from, now removed
(`git show a4e85fb^:docs/plans/face-down-windows.md`, "Performance"), which also has each stage's
numbers.

## What made it fast

The exact optimizations (windows, splitting a window by its blocks' edge cards, `_says_nothing_here`)
were checked against the deal-by-deal sum (no windows), which took up to 7 minutes on the new
scenarios, and left every existing scenario's result unchanged. They made:

- one or two face-down cards in sorts 2-10x faster for "any" and for Four Fingers + Shortcut, and
  their slowest best-discard searches about 8x faster;
- five face-down cards kept around three face-up ones (The House after its first discard) go from
  1-2 s to a few milliseconds, and The Fish with earlier sorts about 50x faster;
- The House after its first discard with the earlier sort of all 8 (`HOUSE_EARLIER`), about 1.7 * 10^8
  deals, finish in under a second, where it hadn't finished in 9 minutes;
- a discard that throws away The House's 3 highest cards take under 0.5 s, where summing every deal
  took minutes.

The only slowdown measured was small: sorted both ways, Flush, by about 25 ms. The Mark is unchanged,
as it uses no windows. Cancelling takes under 75 ms everywhere measured, the slowest part being freeing
the partial sums of a big `summed`.

**The House's first hand sorted both ways** (found in game, 2026-11-12). Two sorts with no face-up card
say how the cards split into suits, so `_says_nothing_here` doesn't apply and nothing narrows the deals
down: the exact odds take seconds (`THE_HOUSE_BOTH`). Building the estimate's sampler of deals took
over a second for each value, so with its own drawing most values went over the estimate's time limit
and had no estimate. The sampler is now built once for every value of a state (`engine.evidence._deals_for`) and
counted in the estimate's time, and the quick pass stops trying values once one has run out of time
checking the sorts, which every other one would too (`engine.evidence_unchecked`). Every row then had
an estimate after 7.4 s, where it took 91 s for every row to show anything.

### The House sorted: one walk and shared branches

From the plan, now removed (`git show 0110dac^:docs/plans/house-search.md`, 2026-11-28). On The House's first hand sorted by rank, every
discard but keeping all or none needs its exact odds, and each took seconds: most of it `summed`, which
stepped through each state and each card that could come next, and the rest evaluating its branches, again
for every discard.

- **One walk** (`posterior._walked`). With every latent card in one sort, and none of the cards they could
  be alike in print, each set of cards fits one way, so the unseen cards are walked once in sort order,
  each passed over or put in the next slot. A Flush discard's posterior (7♥ 9♠) went from 3.3 s to 10 ms.
- **Ranks merged** (`posterior.Symmetry`, `engine.evidence._relabel`). For a target that can't tell ranks
  apart (Pair, Full House...), the walk finishes each rank as it passes it, and keeps the finished ones as
  a multiset with their contexts. Full House's 7♥ 9♠ went from 120,055 branches to 39, and its
  discards that split the sort from 166-222 s to under 0.1 s. Splitting windows by their edge cards
  (`_split`) is slower than that, so it isn't used then.
- **Branches shared** (`Reuse.branches`, `engine.evidence._shared_key`). A branch's odds depend on the discard
  only through what the engine sees of the cards kept and gone, so a search's discards share them.

The best-discard searches on one core: The House's first hand for Flush 9.0 s (416 s before), Full House
1.0 s (hours), Pair 0.7 s; after its first discard, Flush 11 s (456 s), Full House 5.6 s, Pair 2.4 s. Some
are faster since ([below](#deals-alike-share-their-work)).

### Deals alike share their work

2026-12-17, from a profile of the slow cases without jokers, whose time was mostly outside the engine's
search.

- **Odds shared between deals alike** (`Reuse.odds`, `engine.counting._odds_key`). `Reuse.branches` keeps a
  branch's odds by the cards kept and gone, but many different branches come to the same calculation: for a
  Flush, only how many cards of each suit are kept and unseen matters, and the suits can be swapped. After
  The House's first discard, Flush's 25,531 evaluations were only 1,152 different ones. The key counts the
  classes the target tells apart, up to the swaps `hands.relabelling` allows, with each window's cards
  marked. It's only used for branches and The Hook's kept cards (`probability`'s `alike`): other discards
  were already merged by the search, and building the key made ordinary searches 5-15% slower.
- **What fits, worked out once** (`posterior.summed`). Which cards the next slot can be, and which are still
  possible later, depend only on the assigned cards at the frontier, which many partial deals share. It
  made `summed` about 3x faster for The House's first hand sorted both ways.

Benchmarked before and after, on one core:

| Scenario (no jokers) | Before | After |
|---|---|---|
| Best discard, after The House's first discard, Flush | 12.5 s | 5.3 s |
| Best discard, after The House's first discard, Full House | 6.2 s | 3.1 s |
| Best discard, The House's first hand, Flush | 10.9 s | 7.5 s |
| The House's first hand sorted both ways, Straight Flush | 10.7 s | 6.9 s |
| The House's first hand sorted both ways, Pair | 4.8 s | 2.5 s |
| Best discard, 2 face-down, sorted both ways, Full House | 0.37 s | 0.12 s |
| Best discard, The Hook, played, Straight Flush | 0.34 s | 0.13 s |

The first three also peak at 114-204 MB instead of 461-540 MB. Four Fingers + Shortcut's slowest cases are
unchanged: their time is in the search itself, or under The Mark in building its tables (`_layout`) for
each deal. Keeping `_layout`'s table of which requirements each class counts towards, the same for every
deal, gained next to nothing: the cost is spread over many small steps.

### A search that can't finish gives up sooner

2026-12-17. The House's first hand sorted by rank, and after its first discard, for Straight or Straight
Flush: in 120 s the search had worked out 1-17 of its 219 discards. It ran to the search's limit (30 s), or
to the memory limit (2 GB in 8-12 s; they grow to 4-11.5 GB), before answering from estimates.

- **Given up by its pace** (`search.Pace`; see
  [best-discard.md](best-discard.md#whats-still-slow)). They now answer from estimates in 4.4-8.3 s on one
  core, and 5.1-8.5 s with four worker processes.
- **The walk checks `cancel` as it goes** (`posterior._walked`). It checked once for each layer of states a
  card was put into, and for a Straight Flush a layer can hold millions: up to 4.9 s without checking, so a
  search went on 8.5 s past its limit (more with the garbage collector running). It now checks every 20,000
  states, and more often in the loops closing a symbol and building the branches. Unwinding still takes a moment:
  freeing what the walk built (5.8 s for 11.5 GB, under a second at the default memory limit).
  `test_cancel_is_checked_often_in_the_walk_of_a_straight` covers it.

### Many copies, and nearly empty decks

2026-12-22. Both of these could run for seconds without checking `cancel`, and now check it as they go.

- **Orders of cards alike in print** (`posterior.orders`) were counted in a table of every subset of them, 2^n for
  n copies: 1 GB for 27. Now only the subsets the sorts can reach are kept, one size at a time.
- **Checking a window** (`posterior._uniform`) went through every multiset of its cards, far more than there are
  deals when the deck is nearly empty. It now goes through the deals that fit, whose total shows none is missing.

## What's still slow

The cases still slow after those optimizations, in rough order. They're why the panel shows an
estimate first ([probability-model.md](../probability-model.md#approximations)), which covers them all
in about a second.

1. **Discards that split The House's first hand into several blocks**, for Straight and Straight Flush,
   such as throwing away every other card of the sort (K, J, 8, 5 of K Q J 9 8 7 5 3): they run for
   minutes. The walk takes them (above), but no relabelling of ranks keeps a straight's patterns, so its
   states are as many as the multisets of labels, each rank a label of its own, and so are the branches
   to evaluate. Flush, Pair, Full House and the like are quick (above).
2. **Best discard on The House's first hand** (all 8 face down, sorted), and **after its first discard**
   (the `HOUSE_EARLIER` hand), for Straight and Straight Flush: many of their discards are case 1. Over 5
   minutes after the first discard. They're given up after about 3 s, once their pace says they can't finish
   ([above](#a-search-that-cant-finish-gives-up-sooner)), and answered from estimates of every discard from
   the same deals (`engine.SharedDeals`). Not built: working the choices out in order of a quick estimate
   (idea 4 of the plan above).
3. **Sorts the walk doesn't take**: two modes (sorted both ways), cards alike in print (copies, Stones),
   and some latent cards unmarked under The Mark with marked cards in no sort. Those go the general way
   (`posterior.summed`), as before.
4. **Four Fingers + Shortcut best-discard searches with face-down cards**, for Straight Flush or "any".
   Each discard is one search, but weighing a window's draw makes the engine's search slower than with
   no face-down cards.
5. **The Mark** with sorted face-down cards: windows aren't used there, as The Mark's split already
   weighs the draw by face cards. Four Fingers + Shortcut with Straight Flush or "any" takes seconds.
6. **Face-down cards in sorts under The Hook and Cerulean Bell**, which take no windows (their deals are
   summed). Two face-down cards are fine; five kept (`HOUSE_AFTER`) takes from under a second to over a minute.
   Not measured: DNA's copies of a face-down card (branched on with every unseen card), which the
   estimate covers too (`test_estimates_hold_the_exact_odds`).
7. **The House's first hand sorted both ways**, kept (see above).
8. **Memory.** `summed` keeps one layer of partial sums at a time, but for long mixed-fate runs and
   fine-grained targets a layer can hold millions (case 1). Nothing bounds it but the app's memory limit
   (`worker.Watchdog`), which gives the value up.
