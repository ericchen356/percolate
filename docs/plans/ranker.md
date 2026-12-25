# Plan: a better ranker for the gate

Status: **in progress, 2026-12-24.** Eric asked to keep working on the recommendations in `docs/STATUS.md`. The $40 ceiling stays, with about $13 left.

## Goal

The gate that push and gated pull share keeps 9 of 16 pieces of news (`docs/results/e1.md`). Find a cross-encoder that keeps 95% of the news for far fewer judged pages than 3,027 per 100 monitors. Context doc §11.5, §16.4; D-009, D-013, D-027.

## Rules fixed before any result

1. **Fitting set.** 250 push-type monitors of the news slice, drawn by a seeded hash from those outside the 100 reference monitors. The pages are the same, the monitors are not (D-009).
2. **Truth.** Push runs with tau 0, so the judge reads every page above the similarity cut. The blind labeller then labels the alerted pages and groups them by event. Wanted news is what it wants.
3. **Choice.** For each ranker: pages passed when 95% of the wanted news is kept, and average precision. The ranker with the fewest pages wins. Differences within the bootstrap interval over monitors go to the faster model.
4. **Threshold.** Fitted on all 250 monitors for the chosen ranker only, as in D-027.
5. **One look.** The chosen gate is scored once on the 100 reference monitors. Nothing changes after it, whatever it says.
6. **Price.** A slower model costs more per pair. Its price is scaled by its measured speed against today's model, on both paths.

Added after slice 1 and before any ranker was scored, because two football monitors hold 44 of the 163 pieces of news:

7. **Each monitor counts the same, too.** The choice is also made with every monitor's news weighing 1 in total. A ranker is only chosen if it beats today's on both measures. If two rankers win one measure each, the one that wins the monitor-weighted measure is taken.

## Slice 1: the fitting set

- 15,697 judge calls, 379 alerts, 321 of them wanted, 163 pieces of news on 67 of the 250 monitors. One of 100 near misses was wanted. Invariants pass. $3.83 for the judge and $2.81 for the labels.
- The two busiest monitors hold 44 of the 163 pieces of news.
- **The 100 reference monitors are unusually quiet.** Push sent 15 alerts for them. All 1,900 monitors average 52 per 100, and fewer than 1 in 100 random draws of 100 monitors have 15 or fewer. The recall of 9 of 16 therefore rests on a thin and untypical sample.

## Slices

| # | Slice | Check | Spend |
|---|---|---|---|
| 1 | Fitting monitors, run with tau 0, blind labels | Invariants; no reference monitor in the set | $4 to $8 |
| 2 | Compare rankers on the stored verdicts | Today's model reproduces its scores from the ledger | none |
| 3 | Fit the chosen one, set the config | `check.sh`; the artifact's tau equals the config's | none |
| 4 | One look at the reference monitors, update the result | Invariants, verifier, reviewer, eval-auditor | up to $4 |

## Slice 2: the comparison

`percolate rankers runs/news48_fit`: 17,061 pages, 163 pieces of news. Pages that must pass to keep 95% of the news:

| Ranker | Every piece of news alike | Every monitor alike | Pairs per second, RTX 3060 |
|---|---|---|---|
| **gte-reranker-modernbert-base** | **3,309** | 4,419 | 307 |
| Qwen3-Reranker-0.6B, with an instruction | 4,374 | **4,374** | 59 |
| bge-reranker-v2-m3 | 5,558 | 5,501 | 221 |
| mxbai-rerank-base-v2 | 5,679 | 6,337 | 99 |
| ettin-reranker-400m | 6,388 | 6,092 | 134 |
| ms-marco-MiniLM-L-6-v2 (the gate so far) | 6,659 | 5,571 | 651 |
| E5 similarity alone | 12,842 | 11,266 | |

- Reading query and all examples as one text was worse for the best three and is not used.
- gte and Qwen3 are level: Qwen3 needs 0.75 to 1.84 times the pages of gte by news, and 0.51 to 1.56 times by monitor (95% intervals). By rule 3 the faster model is taken. Against today's model, gte needs 0.50 [0.34, 0.81] of the pages by news and 0.79 [0.46, 1.29] by monitor, so the second gain alone could be chance.
- Twelve variants were compared on one set, which flatters the winner a little. The reference monitors are the test of that.

## Slice 3: the threshold

- tau 0.019 keeps 155 of 163 pieces of news and passes 3,309 of 17,061 pages. With each monitor left out of the fit in turn: 154 pieces, 3,333 pages.
- From recorded calls on these 250 monitors: the judge costs $1.81, against $0.65 with the old gate (76 pieces of news) and $4.63 without a gate.
- The similarity gate, fitted the same way, passes 14,195 pages. It hardly filters.
- News that the similarity cut of 0.80 loses is not in these counts.
