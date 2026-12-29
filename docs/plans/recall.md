# Plan: what the similarity cut loses, and a better reference

Status: **built, 2026-12-26.** Eric approved about $20 more on 2026-12-26, for a total of about $53, for the three steps under "Next" in `docs/plans/ranker.md`.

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
- What supports this comes in part from the first reference, against rule 1: ungated pull had 39,215 pages below 0.79 judged for the 100 old reference monitors, and none became an alert. Between 0.79 and 0.80 it was 1 of 6,632.

## Slices

| # | Slice | Check | Spend |
|---|---|---|---|
| 1 | News below the cut on the fitting monitors | The run judges every page above 0.80 again from the cache, with the same verdicts | about $2 |
| 2 | Fit similarity cut and threshold together | `check.sh`; the artifact's tau equals the config's | none |
| 3 | New reference monitors, one look | Invariants, verifier, reviewer, eval-auditor | $5 to $10 |
| 4 | The large run on 1,900 monitors with the final gate | Same, and the chart | about $9 |

## Slice 1: what lies below 0.80

Run `news48_fit_wide` (`configs/fit_news.yaml` and `configs/fit_below_cut.yaml`): every page from 0.79 with a score of 0.75 or more was judged. $1.94 for the judge, $0.76 for the labels.

- 452 alerts instead of 379, and 192 pieces of news instead of 163. **21 of them (11%) have their best page below 0.80.** The other 8 come from the labeller, which groups the same pages a little differently when more pages are in the list. So a count of news has an error of a few percent from the grouping alone.
- 7 of the 21 belong to one monitor about travelling heads of state.

Random samples of what that run left out (`scripts/sample_below_cut.py`, $1.30):

| Pages | Judged, of about | Wanted | Estimate for all |
|---|---|---|---|
| 0.79 to 0.80 and above, score below 0.75 | 2,000 of 21,505 | 1, about known news | 11 pages |
| 0.78 to 0.79, score 0.75 and above | 1,441 of 12,949 | 5, of which 4 about known news | 45 pages, 9 new pieces |
| 0.77 to 0.78, score 0.75 and above | 1,103 of 18,830 | 0 | 0 (95% bound: 51 pages) |
| 0.75 to 0.77, score 0.75 and above | 1,668 of 63,278 | 0 | 0 (95% bound: 114 pages) |
| 0.70 to 0.75, score 0.75 and above | 653 of 212,159 | 0 | 0 (95% bound: 970 pages) |

About 9 more pieces between 0.78 and 0.79 are 4.7% of the news, below the 5% of rule 4, so a cut under 0.79 is not considered. The estimate rests on one page, and one more would have passed the 5%. The samples do not show that the ranges further down are empty. Pages below 0.79 that score under 0.75 were not judged at all. Whether a page is about known news was read off its title and the list of news of its monitor.

## Slice 2: the new gate

- With the cut at 0.80, no threshold keeps 95% of the 192 pieces. With 0.79, tau 0.005 keeps 186 and passes 8,085 of 39,342 pages. With each monitor left out in turn: 182 pieces (94.8%), 7,639 pages.
- The judge costs $3.08 for these 250 monitors and 48 hours, summed over the recorded calls, against $1.81 for the gate before. Reading the pairs costs $0.07.
- Counting the 9 pieces that are probably below the cut, the gate keeps about 93% and not 97%.
- Other ways to combine the scores of query, example and similarity were tried, with the monitors split in ten parts. The best needed 7% fewer pages by news. That is no clear gain, so the higher score still counts alone.
- The gate on the similarity alone could not be fitted again, because this run chose its pages by the cross-encoder. It keeps its old cut of 0.80.

## The new reference, fixed before the new gate or a label touched it

1. **Monitors.** 200, drawn by `scripts/draw_reference.py` from the 1,550 push-type monitors in neither set, and listed in `configs/reference_monitors.txt`.
2. **Pool.** Push with a loose gate (`configs/pool.yaml`): the judge reads every page from 0.78 with a score of 0.75 or more, which is wider than the gate on both counts. News that push or gated pull finds is added. Ungated pull would cost $24 on 200 monitors. On the old reference it had 39,215 pages below 0.79 judged without one alert.
3. **Large run.** 1,000 monitors instead of 1,900, because the judge now costs about 1 cent per monitor: the new and the old reference, the fitting monitors and 450 others. Costs grow with the number of monitors on both paths, except push's embedding.
4. **Pass mark.** Push keeps at least 95% of the pool. The interval is reported next to it. Nothing changes after the look.

## Slice 3 and 4: the look at the new reference, and the large run

The gate was committed (`8320943`) before it ran on the new monitors, and before any of their pages had a label. The old gate had run on them in the very first result (`news48`, all 1,900 monitors). Nothing was read off that run for them. Runs `pool_ref2` ($5.43) and `news1000` ($3.72), labels $1.52. Report: `docs/results/lower_cut/e1.md`.

- **Push and gated pull find 86 of 92 pieces of news, 0.93 [0.88, 0.98]. The target of 95% is missed by two pieces.** The interval includes 95%. The fit had predicted about 93%.
- Of the six misses, three are below the similarity cut (0.785 to 0.789, with high cross-encoder scores of 1.75 to 2.03) and three below the threshold.
- Precision is 141 of 167 (0.84 [0.75, 0.92]). **55 of these 141 alerts repeat news that the monitor already had**, by the labeller's grouping.
- The judge turned down 25,267 pages of these monitors on stories without an alert. The labeller read 100 and wanted none. In these runs no judge read the 49,928 pages from 0.78 that scored below 0.75. In the sample of the fitting monitors, 1 of 2,000 such pages from 0.79 was wanted, which would be about 25 pages here (95% range 1 to 139), some about known news.
- On the first reference, whose misses were known, push now finds 15 of 16. All its alerts already had labels.
- On the 350 monitors of the run before, the judge costs $3.74 instead of $2.11, and push sends 456 alerts instead of 372.
- 1,000 monitors cost $10.6 with push and $34.5 with gated pull at $0.50 per 1,000 searches, and $113 against $137 at the full change rate, if a search then returns 10.7 times as many pages (`docs/results/intervals.md`). The judge is 97% of push's cost.
- Push sent 167 alerts for the 200 monitors, where the average of all 1,000 is 213 per 200. Without the fitting monitors, which are busier, it is 171, so the new reference is typical.

**Spend of this plan: $14.7.** Fitting run $1.94 and labels $0.76, samples $1.30, pool $5.43, large run $3.72, labels $1.52. Total so far about $47.90 of $53.

## Next

1. **No further tuning on these monitors.** Another change of the gate needs a third reference.
2. The judge is nearly all of the cost, and on the fitting monitors the gate passes 43 pages for each piece of news it keeps. A cheaper judge step would lower the cost of both paths more than any change of the gate.
