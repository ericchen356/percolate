# E2: from when push is cheaper than pull

![News found, cost at three prices of a search, crossover and saving](crossover.png)

**The price of a search decides, and the number of monitors hardly matters.** The design expected a crossover at some number of monitors. At $0.50 per 1,000 searches, push is cheaper from 1 monitor on than hourly pull that reads the same pages, which takes about 5 times today's list and cap. For 200 monitors it saves 19%, and 70% at $5. Against daily pull that reads the same pages it is cheaper from 16 monitors on at $0.50, but saves only about 1%. **With today's limits, pull every hour or less often reads less, and at $0.50 it also costs less:** hourly pull costs 4% to 13% less than push and misses 7 of its 86 pieces of news, and daily pull costs 82% less and misses 36. For an operator who runs the search index there is a crossover up to an interval of about 10 hours, and it is worth about 0.1% of the cost.

All costs here are for 200 monitors and 48 hours, estimated for the whole feed (10.7 times the news of the run). Push costs $20.7 and finds 86 of the 92 pieces of news.

| Price of 1,000 searches | Pull that finds the same news | Pull that finds less |
|---|---|---|
| $5, lowest list price with a known rule | Every 15 minutes: 10 times the cost of push. Hourly: 3.3 times, but this service does not return lists that long | Hourly: 3 times the cost of push, misses 1 or 7 of its 86. Every 6 hours: 27% less, misses 19. Every day: 74% less, misses 36 |
| $0.50, assumed | Every 15 minutes: 90% more. Hourly: 22% more, with 5 times today's list and cap | Hourly: 11% more and misses 1, or with today's limits 4% to 13% less and misses 7. Every 6 hours: 62% less, misses 19. Every day: 82% less, misses 36 |
| $0.00078, own index | Every 15 minutes or hourly: 1% to 3% less | Hourly: 13% less and misses 1, or with today's limits 27% to 36% less and misses 7. Every 6 hours: 66% less, misses 19. Every day: 83% less, misses 36 |

- **A buyer of searches who wants the same news saves money with push.** At $0.50, a buyer who can miss 7 of 86 pieces pays less for pull.
- **An operator of the index saves nothing.** There the case for push is its delay: seconds at the median in E1, against about half an interval for pull.
- **One rival is missing: pull without the gate.** For an operator, hourly pull without the gate may cost about as much as push, and less at longer intervals. See the limits below.

## News found next to the cost

| Pull | News found | of these, only in the last run | Own index ($0.00078) | $0.50 | $5 |
|---|---|---|---|---|---|
| Every 15 min, 43 results, cap 11 | 86 | 0 | $20.1 | $39.3 | $212 |
| Every 30 min, 43 results, cap 11 | 85 | 2 | $18.1 | $27.6 | $114 |
| Every hour, 215 results, cap 54 | 86 | 0 | $20.4 | $25.2 | $68.3, not sold |
| Every hour, 86 results, cap 21 | 85 | 3 | $18.1 | $22.9 | $66 |
| Every hour, 43 results, cap 11 | 79 | 6 | $15.1 | $19.9 | $63 |
| Every 6 h, 43 results, cap 11 | 67 | 30 | $7.12 | $7.91 | $15.1 |
| Every day, 43 results, cap 11 | 50 | 30 | $3.47 | $3.67 | $5.47 |

- 43 results and a cap of 11 stand for today's limits of 40 and 10, after rounding. The other way of rounding (32 results) finds the same number of pieces every hour, 79, and costs $13.3, $18.1 and $61.2.
- "Not sold": the service with the list price returns at most 100 results.
- **Pull at 6 hours or 1 day is cheaper than push at every price here, because it reads little.** Push could save in the same way with a stricter gate. That was not measured, so these rows do not show which path is better for a user who can miss some news.
- The last run of a monitor has no cap of judged pages. A service that never stops has no such run, so most of the news in that column would come later. This favours pull, most of all at 6 hours and 1 day.
- At 1 day pull likely loses less than shown, because dividing the limits thins the news too. In the check of `intervals.md` it kept 77% of the news with all pages and 70% with a third of them.
- The replays and their limits are in [`intervals.md`](intervals.md), the prices in [`timing.md`](timing.md).

## The crossover, and what it is worth

Monitors from which push costs less than pull that reads the same pages:

| Pull every | Own index, both pay for the embeddings | Own index, only push pays | $0.50 | $5 |
|---|---|---|---|---|
| 15 minutes | 1 | 107 | 1 | 1 |
| 1 hour ! | 1 | 465 * | 1 | 1 |
| 6 hours ! | 1 | 6,521 * | 4 | 1 |
| 1 day ! | never | never | 16 | 2 |

Share of the cost that push saves on such pull, for 200 monitors:

| Pull every | Own index, only push pays | $0.50 | $5 |
|---|---|---|---|
| 15 minutes | 0.1% | 48% | 90% |
| 1 hour ! | about 0% | 19% | 70% |
| 6 hours ! | -0.1% | 3.6% | 28% |
| 1 day ! | -0.1% | 0.9% | 8.7% |

! With today's limits pull cannot read the same pages at the full rate, so these rows need longer lists and a higher cap. To return 95% of these pages, a list needs at least about 110 results at 1 hour, 680 at 6 hours and 2,700 at 1 day, if no result is wasted (`sweep.reach`). The replay at 1 hour used 215. The columns with a price assume that a longer list costs no more. At $5 such lists are not sold: on hourly pull with 86 results, which misses 1 piece, push saves 69%.

\* Extrapolated beyond the 200 monitors of the run. The run with 1,000 monitors gives 465 and 6,524. The gate and the judge cost both paths the same, so the crossover does not depend on them.

- **More monitors do not make push better.** Both paths pay the judge for each monitor, and pull pays its searches for each monitor too. Only the embeddings are shared, and they cost $0.016. On hourly pull at $0.50 push saves 7% with 1 monitor, 18.7% with 100, and 18.8% with 1,000 to 100,000 (extrapolated).
- The curve of the own index ends at about 10 hours. Above that the lookups of push cost more than the searches of pull, however many monitors there are. A faster lookup would move this ([`timing.md`](timing.md)).
- A 1 in the first column can be a few monitors (about 10 at 6 hours), because the fixed part of a lookup is not in its price.
- The judge is 96% to 97% of push's cost. Once searches are cheap, a cheaper judge matters more than the choice between push and pull.

## What limits this result

- **Ungated pull is not in the chart, and this may favour push.** The plan asked for a line of its own. It never ran on these monitors, so what it finds there is not known.
  - On the first reference, at the rate of the slice, it found 16 of 16 pieces of news, and today's gate 15.
  - What follows is an estimate and not a result, because D-029 quotes no cost from a sample. There it judged 517 pages per monitor, for $10.5 per 100 monitors. Nearly every run filled its cap of 10, so a fuller feed hardly raises this. For 200 monitors at the full rate, hourly ungated pull with today's cap would then cost about $21 on an own index, $26 at $0.50 and $69 at $5. The last run without a cap is 7% of it.
  - What it finds among 10.7 times the news with the same cap is open. A replay with divided limits would cost about $2.50, plus labels for alerts outside the pool.
- The costs are the mean of 200 monitors, of which a few busy ones hold much. On the 1,000 monitors (with the stand-in for stories) a monitor costs 10% more, and the saving on hourly pull at $0.50 is 17.4% instead of 18.8%.
- $5 is the lowest list price whose rule was found, for 40 results. One service may be near $0.50. Large customers may pay less, and other services charge more, also for longer lists.
- Everything that limits [`intervals.md`](intervals.md) and [`timing.md`](timing.md) limits this: divided limits stand in for the whole feed, the labels were written by a model, recall is an upper estimate, and the prices of embedding, lookup and cross-encoder are assumptions.

```
percolate crossover runs/ref2_stories runs/x2_15_full runs/x2_30_full \
  runs/x2_60_full20_cap5 runs/x2_60_full8_cap2 runs/x2_60_full runs/x2_360_full \
  runs/x2_1440_full --labels runs/pool_ref2 --out docs/results/crossover.png
```
draws the chart and prints the numbers in about 40 seconds. No API call.
