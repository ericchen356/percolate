# Plan: the crossover sweep (E2)

Status: **approved by Eric on 2026-12-29.** All four slices are built. One rule is open: ungated pull has no line in the chart (see slice 4).

## Goal

A chart that shows from how many monitors on push is cheaper than scheduled pull, by interval and by the price of a search. Context doc §5.5, §16.2, §16.3 (E2), §16.4; D-007, D-013, D-025, D-026, D-030, D-032.

## What a rough calculation already says

From the counts of `runs/news1000` at the full change rate, 48 hours, both paths with the same gate. The gate and the judge cost both paths the same, so they cancel out. What is left is push's embedding of all pages ($0.016) and its lookup per monitor ($0.0000006), against pull's searches. Number of monitors from which push is cheaper:

| Interval | $0.50 per 1,000 searches | $0.01 | $0.001 | $0.00006 (measured compute) |
|---|---|---|---|---|
| 15 minutes | 1 | 9 | 82 | 1,426 |
| 1 hour | 1 | 33 | 329 | 6,795 |
| 6 hours | 4 | 197 | 2,103 | never |
| 1 day | 16 | 803 | 11,022 | never |

Slice 1 found limits to both results, see below.

So there are two results, and the chart has to show both:

1. Where a search is bought as a service, push is cheaper from a few monitors on. **But the saving is small next to the judge**: at the full rate and $0.50 per 1,000 searches, $113 against $137 for 1,000 hourly monitors. A chart of the crossover alone would hide this.
2. For an operator who runs the search index, the crossover lies at thousands of monitors, or push never wins on cost. There the case for push is its latency: seconds against half an interval.

The last column is the weakest. The search was timed over 9,677 pages. The index at the full rate holds about 10 times as many, and a web index far more, so a search costs more there and push wins earlier.

## Rules fixed before any result

1. Both gated paths use the same gate, judge and stories. Ungated pull is shown as a line of its own and never as the headline (D-013).
2. Every crossover is quoted with its search price (D-032) and at the full change rate (D-030).
3. The total cost and the saving are shown next to the crossover, so that the judge's share stays visible.
4. Counts for more than 1,000 monitors are extrapolated and marked as such. The extrapolation is checked against 350 and 1,000 monitors first.
5. Nothing of the gate changes.

## Slices

| # | Slice | Check | Spend |
|---|---|---|---|
| 1 | `eval/sweep.py`: cost of both paths from the counts of a run, for any number of monitors, interval and price | Reproduces the table above and the costs in `lower_cut/e1.md` | none |
| 2 | Replay gated pull at 15 minutes, 6 hours and 1 day on the 200 reference monitors. Do the judged pages stay the same, and how much news is lost to the cap of 10 and to the look-back? | Invariants; news found per interval | under $0.50 |
| 3 | Time a search over indexes of 10,000 to 100,000 pages, and use the slope for the price at the full rate | Three sizes, repeated | none |
| 4 | Chart and text, `percolate sweep` | Verifier, reviewer, eval-auditor | none |

About $1.80 of the approved $53 is left, which is enough for this plan.

## Slice 1: what it shows

`percolate sweep runs/news1000` reproduces the table above, and `Sweep` the costs of `lower_cut/e1.md`: $113 and $137 at the full rate, $10.6 and $34.5 on the sampled news (`--sampled` prints these). The crossovers are up to 0.4% higher than in the table, because it assumed 48 searches per monitor and the run charged 47.87 (1,430 instead of 1,426, and 6,817 instead of 6,795).

**Extrapolation (rule 4).** The 350 monitors of `news48-350` are part of the 1,000. Their mean cost for the gate and the judge is 3.9% above that of all 1,000, and 6.1% above that of the other 650. Lookups and searches per monitor differ by 0.2% or less between the runs with 350 and with 1,000 monitors. The mean cost of a monitor has a 95% bootstrap interval of -11% to +12%, because 10% of the monitors hold 48% of it. This moves the total and the saving in percent, and not the crossover, where the gate and the judge cancel out. Above 1,000 monitors push's `match.top_k` has to grow too: the run had 2,000, and the default of 500 would cut pages at the top of the grid.

**At the full rate, only the row for 15 minutes can compare equal work.** A search returns 10 pages on the first run and 40 later, so with 10.7 times the news a monitor cannot read them all. Even if no search returned a page below the similarity cut, pull could return at most this share of the pages that push scores:

| Interval | Full rate | Sampled news |
|---|---|---|
| 15 minutes | 99.6% | 100% |
| 1 hour | 71.5% | 100% |
| 6 hours | 17.5% | 90.5% |
| 1 day | 4.9% | 45.0% |

Where it reads less, pull costs less than the tables say and may find less. In a simulation by the fairness audit, with the limits divided by 10.7, hourly searches returned 66% of the pages that pass the gate and 93% of those that gave an alert. The script is not in the repo. So **the $137 for hourly pull at the full rate and $0.50 per 1,000 searches, in the first result above and in `docs/results/`, charges pull for work that it could not do.** The $34.5 on the sampled news stands, because there pull did the same work in the run. The command marks cells of unequal work and prints no saving for them.

**The second result depends on who pays for pull's index.** The table assumes that a search engine embeds its pages anyway, so pull does not pay for it, while push pays for the same embedding of the same pages. That fits a bought search. An operator who runs the index has paid for these vectors on both paths or on neither. The crossover at measured compute is then 1 monitor or never. The thousands of monitors in the last column come only from this one item, $0.016 of $113.

Which of the two it is stays open. The price of a search covers the whole search, and that of a lookup only the comparison of vectors. In the run a lookup took 2.05 ms on average, and its price stands for 0.41 ms. With the measured times of both, push would never win at 1 hour. At that price the paths differ by less than 0.15% of the cost, and at 100 monitors push is the dearer one if pull does not pay for its index.

**Changes to the next slices, approved by Eric on 2026-12-29:**

- Slice 2 runs a second time with the limits of a search divided by 10.7 and rounded, at 1 hour as well. On the sampled news the limits do not bind at 1 hour, so it would clear a cell that does not hold at the full rate.
- Slice 3 also times the lookup over a growing number of monitors, next to the search.
- The published $113 against $137 is corrected after slice 2.

## Slice 2: what it shows

`docs/results/intervals.md` has the tables. The replays cost $0.05.

- On the sampled news, pull does the same work as push at 15 minutes and 1 hour. At 6 hours it finds 84 instead of 86 pieces of news, at 1 day 78.
- At the full rate, with today's limits and $0.50 per 1,000 searches, hourly pull costs 4% to 13% less than push and finds 79 instead of 86. It is the dearer one above $0.58 to $0.77. At 15 minutes it finds the same news for 90% more than push.
- **So the crossover at 1 hour and more compares unequal services, unless a search returns more pages.** At 1 hour, about twice today's list is nearly enough (85 of 86), but with today's cap 13 of them come only in the last run, so the cap has to be raised as well. The table at the top holds if pull reads everything that push reads and a longer list costs no more. The chart of slice 4 has to say this, and to show the news found next to the cost.
- The loss comes from the number of results per search. The cap of judged pages loses nothing here, because the last run has no cap, but it delays alerts. The look-back could not be tested, because it is as long as the window.

## Slice 3: what it shows

`docs/results/timing.md` has the tables. No spend.

- A search grows in a straight line to 52 ms at 100,000 pages. At the full rate it costs $0.00078 per 1,000, 13 times the measured price in the table at the top. So for an operator the column for $0.001 there is nearer than the one for $0.00006.
- **The open question of slice 1 is answered with the whole time of both.** If both paths pay for the embeddings of the pages, push needs less compute from 1 or 2 monitors on at 15 minutes and 1 hour, from about 10 at 6 hours, and never at 1 day. If only push pays, it takes 107, 465 and 6,524 monitors, and never at 1 day. These numbers do not change with the amount of news. From 1 hour on they compare compute and not equal work, because with today's limits pull cannot read all pages at the full rate.
- This moves at most about 0.1% of the cost. For the same work the cost decides nothing for an operator.
- A lookup spends most of its time on results for monitors below the similarity cut. Dropping them first would make it about three times faster at 100,000 monitors. Not built.
- **Most search services charge more than assumed.** For 40 results the lowest list price with a known rule is about $5 per 1,000. Serper may be near $0.50. Whether a longer list costs more depends on the service.

**For slice 4:** the chart should show $5 next to $0.50 and the measured compute. The grid in `prices.search_sweep` has $2 and $7.

## Slice 4: what it shows

`docs/results/crossover.md` has the chart, drawn by `percolate crossover`. No spend.

- The price of a search decides and the number of monitors hardly matters, because both paths pay the judge, and pull its searches, for each monitor. On hourly pull that reads the same pages push saves 19% at $0.50 and 70% at $5, for 200 monitors, and nothing at the measured compute. On daily pull that reads the same pages it saves 1% at $0.50, so the crossover at 16 monitors there is worth little. With today's limits daily pull costs 82% less than push at $0.50 and misses 36 of its 86 pieces of news.
- The chart uses the 200 reference monitors for all panels, so the news and the costs belong together. The run with 1,000 monitors gives the same crossovers (6,524 instead of 6,521 at 6 hours).
- **Rule 1 is not met in full.** Ungated pull has no line, because it never ran on these monitors. By its counts on the first reference, its judge cost at the full rate stays near $21 for 200 monitors, since nearly every run fills its cap already. This is an estimate, because D-029 quotes no cost from a sample. That is about the cost of push, so for an operator it is a rival that this plan has not measured. A replay with divided limits costs about $2.50 and labels for its new alerts, more than is left.

## Risks

- **At a long interval the paths no longer do the same work.** Pull may miss news through its cap, or judge pages later. Slice 2 measures this. If recall differs, costs are only compared at equal recall.
- The mean cost per monitor hides that a few busy monitors get most of the judge calls. The extrapolation uses the mean and says so.

## Not in this plan

The router (E6), a cheaper step before the judge, and live feeds. The router needs an LLM call per new monitor and its own small budget.
