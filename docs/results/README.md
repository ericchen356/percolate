# Results

**Current result: [`lower_cut/e1.md`](lower_cut/e1.md).** Push finds 86 of the 92 pieces of news on 200 fresh monitors, 0.93 [0.88, 0.98], and alerts in 1.8 s at the median. The target is 95%, so it is narrowly missed. Gated pull finds the same news, in 31 minutes. For 1,000 monitors and 48 hours, push costs $10.6 and gated pull $34.5 at an assumed $0.50 per 1,000 searches, on 9.3% of the feed. At the full rate it is $113 against $137. At the measured compute of a search, both cost the same.

| Result | Gate | Push finds | Scored on | Judge cost, the same 350 monitors |
|---|---|---|---|---|
| [`e1.md`](e1.md) | ms-marco-MiniLM, fitted on 19 dev monitors of the tiny fixture | 9 of 16 (0.56 [0.33, 0.80]) | first reference, 100 monitors | $0.76 |
| [`new_gate/e1.md`](new_gate/e1.md) | gte-reranker-modernbert, fitted on 250 news monitors (D-033) | 14 of 16 (0.88 [0.71, 1.00]) | first reference | $2.11 |
| [`lower_cut/e1.md`](lower_cut/e1.md) | the same, with the similarity cut at 0.79 instead of 0.80 (D-034) | **86 of 92 (0.93 [0.88, 0.98])** | second reference, 200 monitors | $3.74 |

- **The rows do not share a yardstick.** The first reference counts news that ungated pull or the gated paths found, the second news that push with a loose gate or the gated paths found. On the first reference, the last gate finds 15 of 16, but its misses were known by then.
- Recall is pooled: news that every path missed is not in it. Costs are for 48 hours on 9.3% of the feed, with hourly pull. Push and gated pull share the gate, so recall and judge cost are the same for both.
- A model wrote all labels, and no person has checked them.

**More recall costs more, on both paths.** From the first gate to the last, the judge costs 4.9 times as much on the same 350 monitors. The judge is 97% of push's cost.

**What is missing to 95%:** two pieces of news of 92. Three of the six misses are below the similarity cut and three below the threshold. Keeping 95% by a looser threshold would pass 9,547 pages instead of 6,934, and cost $13 instead of $10.6.

**What the second gate gained over the first**, on the first reference: it passes 987 pages, the old one 236. With 987 pages the old model would keep 12 pieces of news. To keep 14, the old model needs 1,633 pages and the new one 928. So part of the gain was a looser threshold, and part a better model.

## How the comparison was kept fair

**The current result**

- The rules, the similarity cut, the threshold, the 200 monitors and the pool were fixed and committed (`8320943`) before any run on those monitors. They were scored once, and nothing was changed after it. The rules are in `docs/plans/recall.md`, with one change to them that was made before the pages in question were judged.
- The 200 monitors were drawn at random from those that no fit and no reference had used. The pages are the same for all monitors, so the fit has seen the pages but not the monitors.
- The pool comes from push with a looser gate and not from ungated pull, which would have cost $24. It judged every page with a similarity of 0.78 or more and a cross-encoder score of 0.75 or more, so news on other pages is not counted. It shares its models with the gate. In samples of the fitting monitors, no wanted page was found from 0.70 to 0.78, and ungated pull had 39,215 pages below 0.79 judged on the first reference without an alert.

**The two results before it**

- The ranker and the threshold were chosen on 250 monitors outside the reference, on the same pages. `configs/reference_monitors.txt` lists the reference, and `percolate calibrate` and `percolate rankers` refuse it. The rules for the choice are in `docs/plans/ranker.md`.
- The gate was committed (`9dd28d8`) before it was scored on the reference. **It was changed once after that**, from half to full precision, because half precision made a score depend on the other pages in its batch. The threshold was fitted again on the same 250 monitors and committed (`7fbf713`) before the second scoring. Recall and precision did not change.
- The reference had been scored before with the old gate and with the similarity gate.
- In the first result, push's limit of monitors per change was lifted after a first pass, because gated pull has none (no alert changed). The counting of news and the choice of control pages were corrected as well.
- The 350 monitors are about typical: with the old gate they get 45 alerts per 100 monitors, and all 1,900 get 52. The 100 reference monitors are not: they get 15.
