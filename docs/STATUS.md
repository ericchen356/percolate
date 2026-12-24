# Status

- **Milestone:** M1 Pull path is closed. Plan: `docs/plans/M1.md`. M0 is closed.
- **Done:** slices 1-6 up to `bb293ee`; `judge-check` `918fce9`; Windows support `1b04ec6`; judge on and prompt frozen as `judge-1` `c0008b6`; generator and warm-up `b166961`; measurements `af8a356`; review fixes `58bd595`. All of it is on `main`, and pushed up to `53daac4`.
- **In progress:** the plan for the push path and E1, `docs/plans/M2.md`. It waits for approval. No code yet.
- **Next:** once approved, log D-024 to D-029, then slice 1 (contracts) on `main`. The tracks start after slice 4.
- **How to verify:** `/prove`. Last result PASS: `check.sh` ALL PASSED, invariants PASS, the same 278 alert IDs in four runs, no live calls. Verifier, reviewer and eval-auditor pass, the auditor on its second round.
- **Checkouts:** the main session works on `main` in the main checkout. In M2 each track gets its own worktree on `track/<name>` (`docs/AGENT_WORKFLOW.md` §7), once the M2 plan is approved and its contracts are on `main`.
- **Machines:** a cached replay takes about 100 s on the Windows machine and needs Git Bash. The judge cache is in `.cache/` and is not in git: a machine without it pays about $1.60 for a full run (use `--warm-up`). The key goes in `.env`; the first one expires on 2027-01-22.

## Open questions for Eric

- Approve the plan: spend of up to $40, D-024 to D-029, contract changes, two tracks or one session.
- Check the 156 fixture labels before the calibrator is fitted (slice 9).

## Contract requests

None.

## Known limits, by deadline

**Before tuning in M2**
- `compare` prints no dev recall, so there is nothing safe to tune against yet.
- Held-out results have been seen once (recall: pull 0.98, push and gated pull 0.68). Do not change `judge-1` because of them.
- `percolate judge` accepts held-out monitors without a warning. `judge-check` refuses them.
- Four true checks send an alert even at low confidence, and only 0.4 to 0.7 escalates. It happened once in 6,402 (confidence 0.35).

**Before any E1 or E2 number**
- A person checks the fixture labels row by row. They were accepted as drafted.
- Pages already seen fill the 40 search slots: in the median later run on push-type monitors, 39 of 40. Pages over the cap can drop out of the results unjudged (69 pairs on push-type monitors, no labelled dev loss). Favours push, and grows with the corpus.
- Pages over the cap in pull's final run are lost (84 pairs on all monitors, none on push-type ones). Favours push.
- BM25 searches the query only, not the examples. On dev monitors, adding them raised recall@10 from 0.93 to 1.00 and changed nothing at 20 or 40. Test it at 2k monitors. Favours push.
- Pull's last run is free, including gate and judge work on changes inside the window. On a two-day replay this makes a daily break-even price about 10 times too high. Favours pull.
- Pull is not charged for embedding changes; push is, and the time counts in its latency. Index upkeep is neither charged nor timed on either path. Favours pull.
- Near-copies count towards pull's cap of 10 although they need no judge call. Slightly favours push.
- One search carries four query vectors for the price of one. Favours pull.
- The warm-up judges push first, while connections open, so push's judge latency is too high (for answers of 180-260 tokens, a median of 2.7 s at the start and 1.5 s later). Favours pull. Do not quote it.
- After a warm-up the ledger says every verdict was cached. Record live and cached calls per path.
- An alert on a later update does not count for an earlier one. Unlisted pairs count as wrong. There is no paired interval for push against pull. The ANN price does not grow with the number of monitors.
- Source delay is known only for invented pages. Do not quote it.
- Rebuilding BM25 on every page is too slow for the 2k slice.

**M3**
- `mark_event` runs before judging, so a crash in the live pipeline could lose an alert. An alert cites one article only.
- asyncio needs a localhost socket on Windows, which the test socket block forbids. That test is skipped there.

**Unverified:** feeds other than CC-NEWS, and the cross-encoder model.
