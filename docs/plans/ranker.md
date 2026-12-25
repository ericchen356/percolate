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
