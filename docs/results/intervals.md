# E2: what pull reads at other intervals, and at the full rate

`percolate sweep` prices any interval from one run, as if gated pull always read the same pages as push. Here gated pull was replayed at other intervals and limits, so that the pages it does not read are missing from its cost and from its news.

The base is `ref2_stories`: 200 push-type monitors that nothing was fitted on, 9,677 page changes in 48 hours of CC-NEWS (`data/raw/news48-ref2`, 9.3% of the feed). All runs have the same gate, judge, stories and pages. Costs are for these 200 monitors and 48 hours, at an assumed $0.50 per 1,000 searches. Push finds 86 of the 92 pieces of news.

## At the full rate

A search returns 10 pages on the first run and 40 on later ones, and at most 10 of them go to the judge per run. The feed holds 10.7 times the news of the slice. So these runs divide the limits by 10.7 (1, 4 and 1 page, and the depth of the rank fusion with them, `configs/pull_full_rate.yaml`) and price the work at the full rate. Push costs $20.7.

| Pull every | Results per search and cap, whole feed | Pages it scores, of push's | Pages it passes to the judge | News found | of these, only in the last run | Recall against push | Delay p50 / p95 in the replay | Cost | Cost, search at measured compute | Costs the same as push at, per 1,000 searches |
|---|---|---|---|---|---|---|---|---|---|---|
| 15 minutes | 43, 11 | 92% | 96% | 86 | 0 | 0.00 | 9 min / 2 h | $39.3 | $20.1 | $0.015 |
| 30 minutes | 43, 11 | 73% | 83% | 85 | 2 | -0.01 [-0.04, 0.00] | 31 min / 9 h | $27.6 | $18.1 | $0.14 |
| 1 hour | 215, 54 | 96% | 98% | 86 | 0 | 0.00 | 30 min / 1 h | $25.2 | $20.4 | $0.03 |
| 1 hour | 86, 21 | 73% | 83% | 85 | 3 | -0.01 [-0.04, 0.00] | 44 min / 8 h | $22.9 | $18.1 | $0.27 |
| **1 hour** | **43, 11** | 49% | 63% | 79 | 6 | -0.08 [-0.15, -0.02] | 2 h / 21 h | $19.9 | $15.1 | $0.58 |
| **1 hour** | **32, 11** | 40% | 55% | 79 | 4 | -0.08 [-0.15, -0.02] | 1.6 h / 14 h | $18.1 | $13.3 | $0.77 |
| 6 hours | 43, 11 | 12% | 23% | 67 | 30 | -0.21 [-0.34, -0.07] | 14 h / 35 h | $7.91 | $7.12 | $8.50 |
| 1 day | 43, 11 | 4% | 10% | 50 | 30 | -0.39 [-0.51, -0.23] | 22 h / 46 h | $3.67 | $3.47 | $43 |

The limits of today are 40 results and a cap of 10. As far as rounding goes, they lie between the two rows in bold.

- **With the limits of today, hourly pull costs about as much as push at $0.50 per 1,000 searches** (4% to 13% less), reads about half the pages and misses 7 of the 86 pieces of news that push finds. Above $0.58 to $0.77 per 1,000 searches it is the dearer one. The 7 pieces are on 5 monitors.
- **To find the same news, pull has to search more often, or get longer lists and a higher cap of judged pages. At this price both cost more than push.** Hourly searches with 215 results and a cap of 54 find all of it for 22% more, and with 86 results and a cap of 21 all but one piece for 11% more. Searching every 15 minutes with today's limits finds all of it for 90% more. This assumes that a longer list costs no more. That holds for some search services up to 100 results, and not for others ([`timing.md`](timing.md)).
- **Longer lists alone are not enough.** With 215 results and today's cap the news found and the cost are the same, but 20 of the 86 pieces come only in the last run of a monitor, which has no cap, and the median delay is 5.6 hours. With 86 results it is 13 of 85. The busy monitors have more pages for the judge than the cap lets through.
- **The "$113 against $137" for 1,000 monitors in [`lower_cut/e1.md`](lower_cut/e1.md) assumed a search that returns 10.7 times as many pages**, and did not say so. It prices pull that reads every page that push reads. Here that would be $25.4.
- **The assumed $0.50 is below every list price whose rule was found** ([`timing.md`](timing.md)). Serper may be near it. For 40 results the lowest is about $5 per 1,000 searches, at a service that returns up to 100 for the same price. There hourly pull with today's limits costs $63 against $20.7 and misses 7 pieces of news, and with 86 results and a cap of 21 $66 and misses 1.
- **At the measured compute of a search ($0.00078 per 1,000 at the full rate, [`timing.md`](timing.md)), push does not save money.** Hourly pull with the limits of today costs 27% to 36% less and finds less. Pull that finds the same news costs 1% to 3% less than push, and reads 2% to 4% fewer of the pages for the judge.
- Longer intervals are cheaper only because they read little. Push could save the same way, with a stricter gate. That was not measured.

Push was not replayed at the full rate, so there is no delay of push to compare with. Why pull's delays are uncertain is under the limits below.

## On the sampled news

With the limits as they are. Push costs $1.92 and alerts within seconds.

| Pull every | Pages it scores, of push's | Pages it passes to the judge | News found | Recall against push | Delay p50 / p95 | Cost | Costs the same as push at, per 1,000 searches |
|---|---|---|---|---|---|---|---|
| 15 minutes | 100% | 100% | 86 | 0.00 | 7 min / 14 min | $21.1 | under $0.001 |
| 1 hour | 100% | 100% | 86 | 0.00 | 29 min / 57 min | $6.71 | under $0.001 |
| 6 hours | 68% | 80% | 84 | -0.02 [-0.05, 0.00] | 3.5 h / 10 h | $2.44 | $0.18 |
| 1 day | 29% | 45% | 78 | -0.09 [-0.16, -0.02] | 15 h / 45 h | $1.31 | $2 |

At 15 minutes and 1 hour both paths do the same work, so the $10.6 against $34.5 for 1,000 monitors holds.

## Where the news is lost

Every piece of news that a pull run loses is one of which its searches returned no page that passes the gate. None is lost at the judge or at the cap of judged pages. The cap only delays alerts, because pages over it wait and the last run of a monitor has no cap (D-025). That last run favours pull, most of all at long intervals, as the table shows. On the sampled news, 4 of the 84 pieces come in it at 6 hours and 25 of 78 at 1 day. Not all of them are owed to the missing cap: 2 of the 4 and 14 of the 25 were new and within the cap. A service that never stops has no such run, so its pages over the cap would wait longer.

The look-back of 48 hours is as long as the window, so these runs cannot show a loss there.

## What limits this result

- **Dividing the limits stands in for a feed that was not replayed.** `scripts/check_full_rate.py` tests it on a smaller step: all pages of the slice with limits of 3 and 12, against each random third of them with limits of 1 and 4.

  | Pull every | Pages for the judge, all pages | the three thirds | News, all pages | thirds together | Median wait for the judge, all pages | the three thirds |
  |---|---|---|---|---|---|---|
  | 1 hour | 91.6% | 90.7%, 90.8%, 91.8% | 85 of 86 | 108 of 109 | 37 min | 46 to 49 min |
  | 6 hours | 45.9% | 44.5%, 43.6%, 47.5% | 77 of 86 | 98 of 109 | 5.7 h | 7.3 to 8.9 h |
  | 1 day | 21.0% | 20.0%, 20.0%, 22.1% | 66 of 86 | 76 of 109 | 18 h | 20 to 21 h |

- **The share of pages holds up.** The news found does at 1 and 6 hours. At 1 day the thirds find less (70% against 77%), because an event with one page here may have several in the feed. So the loss at long intervals is likely smaller than shown.
- **The delays at the full rate are uncertain in both directions.** Pages wait more often for a cap of 1 than for a cap of 10, as the last columns show, which makes the delays too long. The last run ends every wait, which makes them too short where many pieces come only in that run.
- Near-copies skip the judge, and a fuller feed has more of them for each story. So the judge likely costs less at the full rate than shown, on both paths. The searches then weigh more, and hourly pull would look a little worse.
- The recall of push is an upper estimate and the labels were written by a model ([`README.md`](README.md)). The difference between the paths depends on this less than each value. At most two alerts per run have no label and count as not found, no more than for push.
- The 200 monitors were used for earlier results, and nothing was tuned on them. The intervals and the division of the limits were in the plan. The rows with 30 minutes, 86 and 215 results were added after the others had been seen, because fairness audits asked what pull needs to find the same news.
- Prices of search, embedding, lookup and cross-encoder are assumptions. The judge is 96% to 97% of push's cost.
- One search carries up to six query texts for the price of one, and pull does not pay for its index. Both favour pull.

`percolate intervals runs/ref2_stories runs/x2_15 runs/x2_360 runs/x2_1440 --whole-feed runs/x2_60_full ... --labels runs/pool_ref2` prints the numbers. The replays made 152 live judge calls for $0.05.
