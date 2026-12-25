# Results

| Result | Gate | Monitors | Recall of push, 100 reference monitors | Judge cost of push |
|---|---|---|---|---|
| [`e1.md`](e1.md) | ms-marco-MiniLM, fitted on the tiny fixture | 1,900 | 9 of 16 pieces of news (0.56 [0.33, 0.80]) | $3.64 |
| [`new_gate/e1.md`](new_gate/e1.md) | gte-reranker-modernbert, fitted on 250 other news monitors (D-033) | 350 | 14 of 16 (0.88 [0.71, 1.00]) | $2.14 |

Costs are for 48 hours on 9.3% of the feed. Push and gated pull share the gate, so both have the same recall and the same judge cost in each row. A model wrote all labels, and no person has checked them.

**The two rows cover different numbers of monitors.** On the same 350 monitors the old gate costs $0.76 for the judge and push sends 158 alerts. The new gate costs $2.14 and sends 372. The new gate has not been run on all 1,900 monitors. If its cost grows there by the same factor of 2.8, the judge would cost about $10 for each of the two gated paths.

**How the comparison was kept fair**

- The ranker and the threshold were chosen on 250 monitors that are not in the reference, on the same pages. The rules for the choice were written down first, one of them after the labels but before any ranker was scored (`docs/plans/ranker.md`).
- The gate was committed (`9dd28d8`) before the reference monitors were scored with it, and has not changed since. The reference had been scored once before, with the old gate.
- In the first result, push's limit of monitors per change was lifted after a first pass, because gated pull has none (no alert changed). The counting of news and the choice of control pages were corrected as well.
- The 350 monitors are about typical: with the old gate they get 45 alerts per 100 monitors, and all 1,900 get 52. The 100 reference monitors are not: they get 15.

**What is still missing to 95%:** two pieces of news. One page is below the similarity cut of 0.80, one below the threshold.
