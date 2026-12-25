# Results

| Result | Gate | Push finds, of the 16 pieces of news that any path found | Judge cost, 350 monitors | Judge cost, 1,900 monitors |
|---|---|---|---|---|
| [`e1.md`](e1.md) | ms-marco-MiniLM, fitted on 19 dev monitors of the tiny fixture | 9 (0.56 [0.33, 0.80]) | $0.76 | $3.64 |
| [`new_gate/e1.md`](new_gate/e1.md) | gte-reranker-modernbert, fitted on 250 other news monitors (D-033) | 14 (0.88 [0.71, 1.00]) | $2.11 | not run. $10 by the factor 2.8, $11 by the number of monitors |

Recall is pooled over the 100 reference monitors: news that every path missed is not in it. Costs are for 48 hours on 9.3% of the feed, with hourly pull. The $0.76 is the part of the first run (`news48`) that belongs to the 350 monitors. Push and gated pull share the gate, so recall and judge cost are the same for both. A model wrote all labels, and no person has checked them.

**The new gate finds more and costs more.** The judge costs 2.8 times as much on the same 350 monitors (3.3 times on the 100 reference monitors alone), and push sends 372 alerts instead of 158.

**Part of the gain is a looser threshold, and part a better model.** The new gate passes 987 pages of the reference monitors, the old one 236. With 987 pages the old model would keep 12 pieces of news. To keep 14, the old model needs 1,633 pages and the new one 928. To keep 15, they need 3,027 and 2,715, so for the hardest page the new model is hardly better.

**What is missing to 95%:** two pieces of news. One page is below the similarity cut of 0.80, one below the threshold. The old gate had found the second one, so the new gate gains six pieces and loses one. The 14th piece passes only narrowly (score 1.394, the lowest that passes is 1.372).

## How the comparison was kept fair

- The ranker and the threshold were chosen on 250 monitors outside the reference, on the same pages. `configs/reference_monitors.txt` lists the reference, and `percolate calibrate` and `percolate rankers` refuse it. The rules for the choice are in `docs/plans/ranker.md`.
- The gate was committed (`9dd28d8`) before it was scored on the reference. **It was changed once after that**, from half to full precision, because half precision made a score depend on the other pages in its batch. The threshold was fitted again on the same 250 monitors and committed (`7fbf713`) before the second scoring. Recall and precision did not change.
- The reference had been scored before with the old gate and with the similarity gate.
- In the first result, push's limit of monitors per change was lifted after a first pass, because gated pull has none (no alert changed). The counting of news and the choice of control pages were corrected as well.
- The 350 monitors are about typical: with the old gate they get 45 alerts per 100 monitors, and all 1,900 get 52. The 100 reference monitors are not: they get 15.
