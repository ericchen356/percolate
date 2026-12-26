# Status

- **Milestone:** M2 Push path and E1. Plans with all results: `docs/plans/M2.md`, `docs/plans/ranker.md`, `docs/plans/recall.md`. M0 and M1 are closed.
- **Done:** pull fixes `79bc82c`; monitor index, cross-encoder, calibrator, stored results `5235122`; fit on dev monitors `6c5b8df`, `35e3f2c`; blind labels and report `154eace`, `a7fe9e3`; no limit of 50 monitors per change `4c042e4`; first result `2d63f67`, corrected `4368e7a`, `3fb5d33`. All on `main`. Pushed only up to `53daac4`.
- **Result:** `docs/results/README.md`. Push finds 86 of the 92 pieces of news on 200 fresh monitors, 0.93 [0.88, 0.98] (D-034, `docs/plans/recall.md`). The target of 95% is **narrowly missed**. It is an upper estimate, because the pool uses the gate's models. Gated pull finds the same. Precision 0.84, but 55 of the 141 correct alerts repeat news already sent. A model wrote the labels, and no person has checked them. Push alerts in 1.8 s at the median, hourly pull in 31 min. 1,000 monitors and 48 hours cost $10.6 against $34.5 for gated pull at the assumed $0.50 per 1,000 searches, on 9.3% of the feed, and $113 against $137 at the full rate (D-030). At the measured compute of a search both cost the same (D-032).
- **In progress:** nothing. Reviewer and verifier pass on `e6df96d`, eval-auditor on `f691e8e`. Afterwards only their small remarks were taken in, covered by `check.sh`.
- **Next:**
  1. Story clustering, planned in `docs/plans/stories.md` and waiting for Eric's approval. The stand-in put 1 of 907 pairs of alerts about the same event into one story.
  2. The judge is 97% of push's cost. A cheaper step before it would lower the cost of both paths more than another change of the gate.
  3. The router, then the crossover sweep.
- **How to verify:** `/prove`. Last result: `check.sh` ALL PASSED (371 tests); invariants PASS on `runs/news1000`, `runs/pool_ref2`, `runs/news48_fit_wide`, `runs/tiny_cut79`.
- **Machine state that is not in git:** the judge cache and model results in `.cache/percolate`, the news slices in `data/raw/news48*`, the CUDA environment in `.cache/venv-gpu` (the large runs start from it), all of `runs/`. Rebuilding everything costs about $48. The first replay of the tiny fixture with the new model takes 4 minutes on the CPU, later ones read the stored scores. The API key expires on 2027-01-22.

## Open questions for Eric

- **Spend.** About $47.90 of the approved $53 is used.
- **Check labels.** The gate rests on blind labels of 250 monitors (`runs/news48_fit_wide/blind_labels.jsonl`), and the result on those of 200 (`runs/news1000/blind_labels.jsonl`, 288 pages). The 156 fixture labels (`runs/label_check_dev.md`, `runs/label_check_heldout.md`) matter less than before, but are still unchecked.
- Push `main` to the remote?

## Contract requests

None.

## Known limits, by deadline

**Before tuning the gate again**
- Both references are used up. The first 100 monitors have been scored with four gates, and the misses on the second 200 are known. Another change of the gate needs a third set (`scripts/draw_reference.py`, about $0.04 per monitor with `configs/pool.yaml` and labels). 1,350 unused monitors are left, of which 450 were in the large run without labels.
- Held-out results of the tiny fixture have been read twice, not with the current gate.
- The labeller groups the same pages a little differently when a monitor has more of them, which moves a count of news by a few percent.

**Before the crossover sweep**
- `match.top_k` must stay at least the number of monitors, or gated pull pays for more cross-encoder pairs than push (D-031).
- An alert on a later update does not count for an earlier one. Unlisted pairs of the tiny fixture count as wrong.
- One search carries up to six query texts for the price of one. Favours pull.

**M3**
- Stories come from word overlap, which splits events. Duplicate alerts cannot be reported before real clustering.
- `mark_event` runs before judging, so a crash in the live pipeline could lose an alert. An alert cites one article only.
- asyncio needs a localhost socket on Windows, which the test socket block forbids. That test is skipped there.

**Unverified:** feeds other than CC-NEWS.
