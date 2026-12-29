# Plan: the crossover sweep (E2)

Status: **approved by Eric on 2026-12-29.** Not built yet.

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

So there are two results, and the chart has to show both:

1. Where a search is bought as a service, push is cheaper from a few monitors on. **But the saving is small next to the judge**: at the full rate, $113 against $137 for 1,000 hourly monitors. A chart of the crossover alone would hide this.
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

## Risks

- **At a long interval the paths no longer do the same work.** Pull may miss news through its cap, or judge pages later. Slice 2 measures this. If recall differs, costs are only compared at equal recall.
- The mean cost per monitor hides that a few busy monitors get most of the judge calls. The extrapolation uses the mean and says so.

## Not in this plan

The router (E6), a cheaper step before the judge, and live feeds. The router needs an LLM call per new monitor and its own small budget.
