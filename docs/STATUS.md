# Status

- **Milestone:** M2 Push path and E1. Plan with all results: `docs/plans/M2.md`. M0 and M1 are closed.
- **Done:** pull fixes `79bc82c`; monitor index, cross-encoder, calibrator, stored results `5235122`; fit on dev monitors `6c5b8df`, `35e3f2c`; blind labels and report `154eace`, `a7fe9e3`; no limit of 50 monitors per change `4c042e4`; first result `2d63f67`, corrected `4368e7a`, `3fb5d33`. All on `main`. Pushed only up to `53daac4`.
- **Result:** `docs/results/e1.md`. Push alerts in 1.5 s against 31 min and makes the same judge calls as gated pull ($3.69 for 1,900 monitors, 48 hours, 9.3% of the feed). Gated pull pays for 90,960 searches on top: $45 at the assumed $0.50 per 1,000, nothing at measured compute (D-032). The gate that both share keeps 9 of 16 pieces of news (labelled by a model, not checked by a person), so **the recall target of 95% is missed**.
- **In progress:** nothing. Nothing blocking from the verifier on `4368e7a`, or from the reviewer and the eval-auditor on `3fb5d33`. After that only wording and one skipped-page case in the cost estimate changed (`28f2907`), covered by `check.sh`.
- **Next:**
  1. A better ranker behind the similarity cut. Keeping 15 of the 16 with a lower threshold would make the judge an estimated 5 to 8 times dearer (plan, "The large run").
  2. A fitting set of generated monitors, apart from the 100 reference monitors.
  3. Then story clustering, the router and the crossover sweep.
- **How to verify:** `/prove`. Last result: `check.sh` ALL PASSED (359 tests); invariants PASS on `runs/tiny_ce`, `runs/tiny_e5`, `runs/news48`, `runs/news48_similarity`; a cached replay gives the same alert IDs with no live calls.
- **Machine state that is not in git:** the judge cache and model results in `.cache/percolate`, the news slice in `data/raw/news48`, the CUDA environment in `.cache/venv-gpu` (the large runs start from it), all of `runs/`. Rebuilding everything costs about $27. The API key expires on 2027-01-22.

## Open questions for Eric

- **How to raise recall.** Options: (a) a larger cross-encoder on the GPU, no API cost; (b) more than 60 words per page; (c) a small LLM as the gate. Recommended: (a) first, measured on new monitors. New labels need about 500 monitors, about $12 of judge calls, and a rerun of the comparison about $5.
- **Check the 156 fixture labels:** `runs/label_check_dev.md` and `runs/label_check_heldout.md`. Until then every result says that they are as drafted.
- Push `main` to the remote?

## Contract requests

None.

## Known limits, by deadline

**Before tuning the gate again**
- Held-out results of the tiny fixture have been read twice, and the 100 reference monitors of the large run once, with four misses read one by one (all from its dev side). Fit on other monitors, and report on these 100 only once more.
- 16 pieces of news give a wide interval. More reference monitors cost about $0.12 each (ungated pull).

**Before the crossover sweep**
- `match.top_k` must stay at least the number of monitors, or gated pull pays for more cross-encoder pairs than push (D-031).
- An alert on a later update does not count for an earlier one. Unlisted pairs of the tiny fixture count as wrong.
- One search carries up to six query texts for the price of one. Favours pull.

**M3**
- Stories come from word overlap, which splits events. Duplicate alerts cannot be reported before real clustering.
- `mark_event` runs before judging, so a crash in the live pipeline could lose an alert. An alert cites one article only.
- asyncio needs a localhost socket on Windows, which the test socket block forbids. That test is skipped there.

**Unverified:** feeds other than CC-NEWS.
