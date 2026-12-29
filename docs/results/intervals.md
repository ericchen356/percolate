# E2: what pull reads at other intervals, and at the full rate

`percolate sweep` prices any interval from one run, as if gated pull always read the same pages as push. Here gated pull was replayed at 15 minutes, 1 hour, 6 hours and 1 day, so that the pages it does not read are missing from its cost and from its news.

The base is `ref2_stories`: 200 push-type monitors that nothing was fitted on, 9,677 page changes in 48 hours of CC-NEWS (9.3% of the feed). All runs have the same gate, judge, stories and pages. Costs are for these 200 monitors and 48 hours, at an assumed $0.50 per 1,000 searches. Push finds 86 of the 92 pieces of news and alerts in seconds at every rate.

## At the full rate

A search returns 10 pages on the first run and 40 on later ones, and at most 10 of them go to the judge per run. The feed holds 10.7 times the news of the slice. So these runs divide the limits by 10.7 (1, 4 and 1 page, `configs/pull_full_rate.yaml`) and price the work at the full rate. Push costs $20.7.

| Pull every | Pages it scores, of push's | Pages it passes to the judge | News found | Recall against push | Delay p50 / p95 | Cost | Cost, search at measured compute |
|---|---|---|---|---|---|---|---|
| 15 minutes | 92% | 96% | 86 of 92 | 0.00 | 9 min / 2 h | $39.3 | $20.1 |
| 1 hour | 49% | 63% | 79 of 92 | -0.08 [-0.15, -0.02] | 2 h / 21 h | $19.9 | $15.1 |
| 1 hour, 3 results instead of 4 | 40% | 55% | 79 of 92 | -0.08 [-0.15, -0.02] | 1.6 h / 14 h | $18.1 | $13.3 |
| 6 hours | 12% | 23% | 67 of 92 | -0.21 [-0.34, -0.07] | 14 h / 35 h | $7.91 | $7.12 |
| 1 day | 4% | 10% | 50 of 92 | -0.39 [-0.51, -0.23] | 22 h / 46 h | $3.67 | $3.47 |

40 divided by 10.7 is 3.7, so the truth for 1 hour lies between its two rows.

- **With these limits, hourly pull is not dearer than push.** It costs 4% to 13% less, because it reads about half the pages, and it misses 7 of the 86 pieces of news that push finds. The 7 are on 5 monitors.
- **Pull can find the same news in two ways, and both cost more than push at this price.** It can search every 15 minutes: $39.3, almost twice push's cost. Or each hourly search can return 10.7 times as many pages, about 430: $25.4, 23% above push, if a longer list of results costs no more. That is the assumption behind the "$113 against $137" for 1,000 monitors in [`lower_cut/e1.md`](lower_cut/e1.md), and it was not stated there before. Whether a search service charges more for long lists has not been checked.
- **At the measured compute of a search, push does not save money.** Hourly pull costs 27% less and finds less. At 15 minutes it costs 3% less, reads 4% fewer of the pages for the judge, and finds the same. What push offers there is its delay, and that no limit has to be set right.
- Longer intervals are cheaper only because they read little.

## On the sampled news

With the limits as they are. Push costs $1.92.

| Pull every | Pages it scores, of push's | Pages it passes to the judge | News found | Recall against push | Delay p50 / p95 | Cost |
|---|---|---|---|---|---|---|
| 15 minutes | 100% | 100% | 86 of 92 | 0.00 | 7 min / 14 min | $21.1 |
| 1 hour | 100% | 100% | 86 of 92 | 0.00 | 29 min / 57 min | $6.71 |
| 6 hours | 68% | 80% | 84 of 92 | -0.02 [-0.05, 0.00] | 3.5 h / 10 h | $2.44 |
| 1 day | 29% | 45% | 78 of 92 | -0.09 [-0.16, -0.02] | 15 h / 45 h | $1.31 |

At 15 minutes and 1 hour both paths do the same work, so the $10.6 against $34.5 for 1,000 monitors holds.

## Where the news is lost

Every piece of news that a pull run loses is one of which its searches returned no page that passes the gate. None is lost at the judge or at the cap of judged pages. The cap only delays alerts, because pages over it wait and the last run has no cap (D-025). The look-back of 48 hours is as long as the window, so these runs cannot show a loss there.

## What limits this result

- **Dividing the limits stands in for a feed that was not replayed.** It was tested on a smaller step: all pages of the slice with limits of 3 and 12, against each random third of them with limits of 1 and 4. The share of pages for the judge is 91.6% against 90.7%, 90.8% and 91.8% at 1 hour, 45.9% against 44.5%, 43.6% and 47.5% at 6 hours, and 21.0% against 20.0%, 20.0% and 22.1% at 1 day. `scripts/check_full_rate.py` prints this.
- **The loss of news at the full rate is likely smaller than shown.** The slice has 9.3% of the pages, so an event with one page here may have several in the feed, and pull has more chances to see one. In the same test, at 1 day, pull reaches 66 of 86 pieces of news (77%) with all pages and 76 of 109 (70%) with the thirds. At 1 hour there is no such difference (99% both times).
- The recall of push is an upper estimate and the labels were written by a model ([`README.md`](README.md)). The difference between the paths depends on this less than each value. One or two alerts per run have no label and count as not found, the same or fewer than for push.
- The 200 monitors were used for earlier results. Nothing was tuned on them here: the intervals were in the plan, and the limits follow from the size of the slice.
- Prices of search, embedding, lookup and cross-encoder are assumptions. The judge is most of the cost of both paths.
- One search carries up to six query texts for the price of one, and pull does not pay for its index. Both favour pull.

```
percolate replay --fixture news48-ref2 --path pull_gated --interval 60 --overlay configs/pull_full_rate.yaml ... --out runs/x2_60_full
percolate intervals runs/ref2_stories runs/x2_15 runs/x2_360 runs/x2_1440 runs/x2_*_full runs/x2_60_full3 --labels runs/pool_ref2
```

The replays made 132 live judge calls for $0.05.
