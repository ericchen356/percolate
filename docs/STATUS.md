# Status

- **Milestone:** M2 Push path and E1. Plans with all results: `docs/plans/M2.md`, then `docs/plans/ranker.md`. M0 and M1 are closed.
- **Done:** pull fixes `79bc82c`; monitor index, cross-encoder, calibrator, stored results `5235122`; fit on dev monitors `6c5b8df`, `35e3f2c`; blind labels and report `154eace`, `a7fe9e3`; no limit of 50 monitors per change `4c042e4`; first result `2d63f67`, corrected `4368e7a`, `3fb5d33`. All on `main`. Pushed only up to `53daac4`.
- **Result:** `docs/results/README.md`. With the new gate (D-033, `docs/plans/ranker.md`) push and gated pull find 14 of the 16 pieces of news that any path found on 100 monitors, 0.88 [0.71, 1.00]. The old gate found 9. The target of 95% is **still missed**. A model wrote the labels, and no person has checked them. The judge costs 2.8 times as much as before on both paths. Push alerts in 1.6 s at the median, hourly pull in 31 min. Cost for 350 monitors and 48 hours at the assumed $0.50 per 1,000 searches: $2.15 against $10.5 for gated pull on the sample of 9.3% of the feed, $23.1 against $31.5 at the full rate (D-030). At the measured compute of a search both cost the same (D-032).
- **In progress:** nothing. Verifier, reviewer and eval-auditor report nothing blocking on `b2eeb5e`. Afterwards only their small remarks were taken in, covered by `check.sh`.
- **Next:**
  1. What the similarity cut of 0.80 loses: judge a sample of pages below it, on monitors outside the reference.
  2. More reference monitors. The 100 are unusually quiet (15 alerts with the old gate, 52 on average), so 16 pieces of news are too few to show 95%.
  3. The large run on 1,900 monitors with the new gate, about $9.
  4. Then story clustering, the router and the crossover sweep.
- **How to verify:** `/prove`. Last result: `check.sh` ALL PASSED (368 tests); invariants PASS on `runs/news350_full`, `runs/news48_fit_gte32`, `runs/tiny_full`.
- **Machine state that is not in git:** the judge cache and model results in `.cache/percolate`, the news slices in `data/raw/news48*`, the CUDA environment in `.cache/venv-gpu` (the large runs start from it), all of `runs/`. Rebuilding everything costs about $33. The first replay of the tiny fixture with the new model takes 4 minutes on the CPU, later ones read the stored scores. The API key expires on 2027-01-22.

## Open questions for Eric

- **Spend past $40?** About $33.20 is used. Items 1 to 3 above need about $20 together: about $2, $5 to $10 and $9.
- **Check labels.** The gate now rests on blind labels of 250 monitors (`runs/news48_fit/blind_labels.jsonl`). The 156 fixture labels (`runs/label_check_dev.md`, `runs/label_check_heldout.md`) matter less than before, but are still unchecked.
- Push `main` to the remote?

## Contract requests

None.

## Known limits, by deadline

**Before tuning the gate again**
- Held-out results of the tiny fixture have been read twice (not with the new gate). The 100 reference monitors have been scored with the old gate, the similarity gate and twice with the new one, and their misses are known. Another change of the gate needs new reference monitors.
- 16 pieces of news give a wide interval. More reference monitors cost about $0.12 each (ungated pull), or about $0.03 each if push judges every page above the similarity cut instead.

**Before the crossover sweep**
- `match.top_k` must stay at least the number of monitors, or gated pull pays for more cross-encoder pairs than push (D-031).
- An alert on a later update does not count for an earlier one. Unlisted pairs of the tiny fixture count as wrong.
- One search carries up to six query texts for the price of one. Favours pull.

**M3**
- Stories come from word overlap, which splits events. Duplicate alerts cannot be reported before real clustering.
- `mark_event` runs before judging, so a crash in the live pipeline could lose an alert. An alert cites one article only.
- asyncio needs a localhost socket on Windows, which the test socket block forbids. That test is skipped there.

**Unverified:** feeds other than CC-NEWS.
