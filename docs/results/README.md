# Results

**Current result: [`lower_cut/e1.md`](lower_cut/e1.md).** Push finds 86 of the 92 pieces of news on 200 fresh monitors, 0.93 [0.88, 0.98], and alerts in 1.8 s at the median. The target is 95%, so it is narrowly missed. Gated pull finds the same news, in 31 minutes. For 1,000 monitors and 48 hours, push costs $10.6 and gated pull $34.5 at an assumed $0.50 per 1,000 searches, on 9.3% of the feed. At the measured compute of a search, both cost the same.

**At the full rate, hourly pull with the limits of these runs costs about as much as push, and finds less** ([`intervals.md`](intervals.md)). At $0.50 per 1,000 searches it costs 4% to 13% less on 200 monitors, reads about half the pages and misses 7 of the 86 pieces of news. Above $0.58 to $0.77 per 1,000 searches it is the dearer one. To find the same news it needs more frequent searches, or longer lists of results and a higher cap of judged pages. At that price this costs 22% to 90% more than push, if a longer list costs no more, or 11% more if it may miss one piece. At the measured compute of a search, hourly pull with these limits costs 27% to 36% less than push, and pull that finds the same news 1% to 3% less. The $113 against $137 given here before assumed that a search returns 10.7 times as many pages at the same price.

**The price of a search decides who is cheaper** ([`timing.md`](timing.md)). For 40 results, the lowest list price with a known rule is about $5 per 1,000 searches, ten times the price assumed here (one service may be near the assumed price). At $5 hourly pull costs three times as much as push at the full rate: $63 against $20.7 with today's limits, missing 7 of 86 pieces of news, or $66 with 86 results and a higher cap, missing 1, where a longer list costs no more. An operator who runs the index pays about $0.0008 per 1,000 searches. Then both paths cost the same to within about 0.1% for the same work, and pull that reads less costs less and finds less (13% less for hourly pull that misses 1, 27% to 36% less for hourly pull that misses 7).

![News found, cost at three prices of a search, crossover and saving](crossover.png)

**From when push is cheaper** ([`crossover.md`](crossover.md)). At the full rate, estimated from 200 monitors and 48 hours, the number of monitors hardly matters. For a buyer of searches at $0.50 per 1,000 or more, push is cheaper from 1 monitor on than hourly pull that reads the same pages, which takes about 5 times today's list and cap. From about 20 monitors on it saves 17% to 19% at $0.50 and 70% at $5 (lists that long are not sold at $5; with 86 results pull misses 1 piece and push saves 69%). On daily pull that reads the same pages, which would take lists of thousands of results, it saves about 1% at $0.50. **With today's limits, pull every 6 hours or every day costs less than push at every price here, and misses 19 or 36 of its 86 pieces of news.** For an operator of the index the crossover lies at 1 to a few monitors if both paths pay for the embeddings of the pages, and at 107 (15 minutes) to 6,521 (6 hours, extrapolated) if only push does. Above about 10 hours there is none. It is worth about 0.1% of the cost. **Pull without the gate does not change this:** every hour with today's limits it costs 33% more than push for an operator and 56% more at $0.50, and finds 75 pieces against 86. Every 6 hours or every day it costs less than push and finds less. At the same interval it costs more than pull with the gate.

| Result | Gate | Push finds | Scored on | Judge cost, the same 350 monitors |
|---|---|---|---|---|
| [`e1.md`](e1.md) | ms-marco-MiniLM, fitted on 19 dev monitors of the tiny fixture | 9 of 16 (0.56 [0.33, 0.80]) | first reference, 100 monitors | $0.76 |
| [`new_gate/e1.md`](new_gate/e1.md) | gte-reranker-modernbert, fitted on 250 news monitors (D-033) | 14 of 16 (0.88 [0.71, 1.00]) | first reference | $2.11 |
| [`lower_cut/e1.md`](lower_cut/e1.md) | the same, with the similarity cut at 0.79 instead of 0.80 (D-034) | **86 of 92 (0.93 [0.88, 0.98])** | second reference, 200 monitors | $3.74 |

- **The rows do not share a yardstick.** The first reference counts news that ungated pull or the gated paths found, the second news that push with a loose gate or the gated paths found. On the first reference, the last gate finds 15 of 16, but its misses were known by then.
- **These runs grouped pages with a word-overlap stand-in.** 55 of push's 141 correct alerts on the second reference are about an event that the monitor had been told about. 27 of them add nothing new. Precision (0.84) counts them as right. Pull has the same. With real stories ([`stories.md`](stories.md)), the same 86 pieces of news are found and the repeats fall to 13. The price is that at least 7 later pages with something new are held back.
- Recall is pooled: news that every path missed is not in it. Costs are for 48 hours on 9.3% of the feed, with hourly pull. Push and gated pull share the gate, so recall and judge cost are the same for both.
- A model wrote all labels, and no person has checked them.

**More recall costs more, on both paths.** From the first gate to the last, the judge costs 4.9 times as much on the same 350 monitors. The judge is 97% of push's cost.

**What is missing to 95%:** two pieces of news of 92. Three of the six misses are below the similarity cut and three below the threshold. Keeping 95% by a looser threshold would pass 9,547 pages instead of 6,934, and cost $13 instead of $10.6.

**What the second gate gained over the first**, on the first reference: it passes 987 pages, the old one 236. With 987 pages the old model would keep 12 pieces of news. To keep 14, the old model needs 1,633 pages and the new one 928. So part of the gain was a looser threshold, and part a better model.

## How the comparison was kept fair

**The current result**

- The rules, the similarity cut, the threshold, the 200 monitors and the pool were fixed and committed (`8320943`) before this gate ran on those monitors and before any of their pages had a label. They were scored once, and nothing of the gate was changed after it. The old gate had run on them in the first result, which covered all 1,900 monitors, but nothing was read off it for them. The rules are in `docs/plans/recall.md`, with one change that was made before the pages in question were judged. That change narrowed the search for lost news, in part because of what ungated pull had found on the first reference.
- The 200 monitors were drawn at random from those that no fit and no reference had used. The pages are the same for all monitors, so the fit has seen the pages but not the monitors.
- The pool comes from push with a looser gate and not from ungated pull, which would have cost $24. It judged every page with a similarity of 0.78 or more and a cross-encoder score of 0.75 or more, so news on other pages is not counted. **It uses the same two models as the gate, so 0.93 is an upper estimate.** In these runs no judge read the 49,928 pages that passed its similarity cut and scored below 0.75. On the fitting monitors, 1 of 2,000 such pages with a similarity of 0.79 or more was wanted. For pages with a similarity from 0.70 to 0.78 and a score of 0.75 or more, 3,424 were judged there and none was wanted, which leaves room for some. Ungated pull, which ranks by words as well, had 39,215 pages below 0.79 judged on the first reference without an alert.

**The two results before it**

- The ranker and the threshold were chosen on 250 monitors outside the reference, on the same pages. `configs/reference_monitors.txt` lists the reference, and `percolate calibrate` and `percolate rankers` refuse it. The rules for the choice are in `docs/plans/ranker.md`.
- The gate was committed (`9dd28d8`) before it was scored on the reference. **It was changed once after that**, from half to full precision, because half precision made a score depend on the other pages in its batch. The threshold was fitted again on the same 250 monitors and committed (`7fbf713`) before the second scoring. Recall and precision did not change.
- The reference had been scored before with the old gate and with the similarity gate.
- In the first result, push's limit of monitors per change was lifted after a first pass, because gated pull has none (no alert changed). The counting of news and the choice of control pages were corrected as well.
- The 350 monitors are about typical: with the old gate they get 45 alerts per 100 monitors, and all 1,900 get 52. The 100 reference monitors are not: they get 15.
