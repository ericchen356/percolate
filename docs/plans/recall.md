# Plan: what the similarity cut loses, and a better reference

Status: **in progress.** Eric approved about $20 more on 2026-12-26, for a total of about $53, for the three steps under "Next" in `docs/plans/ranker.md`.

## Goal

Push and gated pull find 14 of 16 pieces of news. The target is 95%. Two things stand in the way: nobody knows what `match.min_score` 0.80 loses, and 16 pieces on a quiet sample are too few to tell. Context doc §11.4, §11.5, §16.1, §16.4; D-027, D-029, D-033.

Known before the start: of the 163 pieces of news on the 250 fitting monitors, 34 have their best page between 0.80 and 0.81. The count does not fall towards the cut, so news below it is likely.

## Rules fixed before any result

1. **Where to look.** The 250 fitting monitors, never the reference. All pages between 0.77 and 0.80 are read by the gate's cross-encoder.
2. **What is judged.** Every page between 0.77 and 0.80 with a raw score of 0.75 or more. No known piece of news scores lower, and today's cut is 1.372. Random samples of the rest are judged as well: pages in the band that score lower, and pages below 0.77.
3. **Truth.** Alerted pages get blind labels, as before. The news on all 250 monitors is counted again together, so that news already found above 0.80 does not count twice.
4. **Choice.** For the similarity cuts 0.80, 0.79, 0.78 and 0.77, the threshold is fitted to keep 95% of all news now known. The pair that costs least wins, with cross-encoder pairs and judge calls at the prices in `configs/default.yaml`. If less than 5% of the news lies below 0.80, the cut stays.
5. **New reference.** Fresh monitors, drawn by a seeded hash from those that are neither in the old reference nor in the fitting set. Their size is fixed before they are run.
6. **One look.** The gate is committed first, then scored once on the new reference. The old reference is reported next to it, and marked as seen before.

Changed after the cross-encoder had read the pages between 0.79 and 0.80, and before any of them was judged:

- **Rule 2 now judges every page only between 0.79 and 0.80.** About 8,000 pages per step of 0.01 score 0.75 or more, so the whole range down to 0.77 would cost about $11. From 0.70 to 0.79, random pages are read, and those that score 0.75 or more are judged. The cut in rule 4 is then chosen from 0.80 and 0.79, and a lower one is only considered if the samples show at least 5% of the news there.
- What supports this: ungated pull had 39,215 pages below 0.79 judged for the 100 old reference monitors, and none became an alert. Between 0.79 and 0.80 it was 1 of 6,632.

## Slices

| # | Slice | Check | Spend |
|---|---|---|---|
| 1 | News below the cut on the fitting monitors | The run judges every page above 0.80 again from the cache, with the same verdicts | about $2 |
| 2 | Fit similarity cut and threshold together | `check.sh`; the artifact's tau equals the config's | none |
| 3 | New reference monitors, one look | Invariants, verifier, reviewer, eval-auditor | $5 to $10 |
| 4 | The large run on 1,900 monitors with the final gate | Same, and the chart | about $9 |
