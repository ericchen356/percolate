# E2: from when push is cheaper than pull

![News found, cost at three prices of a search, crossover and saving](crossover.png)

**The price of a search decides, and the number of monitors hardly matters.** The design expected a crossover at some number of monitors. Where searches are bought there is almost none to see: at $0.50 per 1,000 searches or more, push is the cheaper one from 1 monitor on against hourly pull that reads the same pages, and from 16 on against daily pull. For an operator who runs the search index there is a crossover, but it is worth about 0.1% of the cost.

| Who pays for a search | Price of 1,000 searches | Push against pull that finds the same news | Push against pull that reads less |
|---|---|---|---|
| Buys it at the lowest list price with a known rule | $5 | pull every 15 minutes costs 10 times as much. Hourly pull would cost 3.3 times as much, but this service does not return lists that long | hourly pull costs 3 times as much and misses 1 or 7 of push's 86. At 6 hours pull costs 27% less and misses 19 |
| Buys it at the price assumed until now | $0.50 | hourly pull costs 22% more, with 5 times today's list and cap | hourly pull costs 11% more and misses 1, or 4% to 13% less with today's limits and misses 7 |
| Runs the index | $0.00078 | pull costs 1% to 3% less | hourly pull costs 13% less and misses 1, or 27% to 36% less with today's limits and misses 7 |

So push saves money for a buyer of searches, and not for an operator of the index. There the case for push is its delay: seconds at the median in E1, against about half an interval for pull.

**One rival is missing: pull without the gate.** For an operator it may cost about as much as push, see the limits below.

## News found next to the cost

200 monitors, 48 hours, at the full change rate. Push finds 86 of the 92 pieces of news and costs $20.7.

| Pull | News found | of these, only in the last run | Own index ($0.00078) | $0.50 | $5 |
|---|---|---|---|---|---|
| Every 15 min, 43 results, cap 11 | 86 | 0 | $20.1 | $39.3 | $212 |
| Every 30 min, 43 results, cap 11 | 85 | 2 | $18.1 | $27.6 | $114 |
| Every hour, 215 results, cap 54 | 86 | 0 | $20.4 | $25.2 | $68.3 * |
| Every hour, 86 results, cap 21 | 85 | 3 | $18.1 | $22.9 | $66 |
| Every hour, 43 results, cap 11 | 79 | 6 | $15.1 | $19.9 | $63 |
| Every 6 h, 43 results, cap 11 | 67 | 30 | $7.12 | $7.91 | $15.1 |
| Every day, 43 results, cap 11 | 50 | 30 | $3.47 | $3.67 | $5.47 |

\* Not on sale at this price. The service returns at most 100 results.

- 43 results and a cap of 11 stand for today's limits of 40 and 10, after rounding. The other way of rounding (32 results) finds the same 79 pieces of news every hour and costs $13.3, $18.1 and $61.2.
- **Pull at 6 hours or 1 day is cheaper than push at every price here, because it reads little.** Push could save in the same way with a stricter gate. That was not measured, so these rows do not show which path is better for a user who can miss some news.
- The last run of a monitor has no cap of judged pages. A service that never stops has no such run, so the news in that column would come later. This favours pull, most of all at 6 hours and 1 day.
- The replays and their limits are in [`intervals.md`](intervals.md), the prices in [`timing.md`](timing.md).

## The crossover

Monitors from which push costs less than pull that reads the same pages:

| Pull every | Own index, both pay for the embeddings | Own index, only push pays | $0.50 | $5 |
|---|---|---|---|---|
| 15 minutes | 1 | 107 | 1 | 1 |
| 1 hour ! | 1 | 465 | 1 | 1 |
| 6 hours ! | 1 | 6,521 | 4 | 1 |
| 1 day ! | never | never | 16 | 2 |

! With today's limits pull cannot read the same pages at the full rate, so for these rows it needs longer lists and a higher cap. The $0.50 and $5 columns assume that a longer list costs no more.

- The run has 200 monitors, so 465 and 6,521 are extrapolated. The run with 1,000 monitors gives 465 and 6,524. The gate and the judge cost both paths the same, so the crossover does not depend on them.
- The curve of the own index ends at about 10 hours. Above that the lookups of push cost more than the searches of pull, however many monitors there are. A faster lookup would move this ([`timing.md`](timing.md)).
- A 1 in the first column can be a few monitors (about 10 at 6 hours), because the fixed part of a lookup is not in its price.

## What the saving is worth

Share of the cost that push saves on hourly pull that reads the same pages:

| Monitors | Own index | $0.50 | $5 |
|---|---|---|---|
| 100 | -0.1% | 18.7% | 69.8% |
| 1,000 to 100,000 (extrapolated) | under 0.1% | 18.8% | 69.9% |

- **More monitors do not make push better.** Both paths pay the judge for each monitor, and pull pays its searches for each monitor too. Only the embeddings are shared, and they cost $0.016.
- This is why the judge matters more than the choice between push and pull once searches are cheap: it is 97% of push's cost.

## What limits this result

- **Ungated pull is not in the chart.** The plan asked for a line of its own. It never ran on these monitors, so the news that it finds is not known, and D-029 quotes no cost against it. The gap may favour push. On the first reference it sent 517 pages per monitor to the judge, for $10.5 per 100 monitors. That is its cap of 10 in every run, and a fuller feed cannot raise it. So at the full rate hourly ungated pull with today's cap would cost about $21 for 200 monitors plus its searches, about as much as push for an operator of the index. What it would find among 10.7 times the news with the same cap is open. A replay with divided limits would answer it for about $2.50.
- The total cost and the saving are the mean of 200 monitors, of which a few busy ones hold much. On the 1,000 monitors (with the stand-in for stories) a monitor costs 10% more, and the saving at $0.50 is 17.4% instead of 18.8%.
- $5 is the lowest list price whose rule was found, for 40 results. One service may be near $0.50. Large customers may pay less, and other services charge more, also for longer lists.
- Everything that limits [`intervals.md`](intervals.md) and [`timing.md`](timing.md) limits this: divided limits stand in for the whole feed, the labels were written by a model, recall is an upper estimate, and the prices of embedding, lookup and cross-encoder are assumptions.

```
percolate crossover runs/ref2_stories runs/x2_15_full runs/x2_30_full \
  runs/x2_60_full20_cap5 runs/x2_60_full8_cap2 runs/x2_60_full runs/x2_360_full \
  runs/x2_1440_full --labels runs/pool_ref2 --out docs/results/crossover.png
```
draws the chart and prints the numbers in 30 seconds. No API call.
