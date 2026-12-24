# Status

- **Milestone:** M0 Harness. Plan: `docs/plans/M0.md`. Built and reviewed. It closes when Eric approves the fixture labels.
- **Done:** tooling `52890d2`; contracts, clock, IDs, architecture tests `2623000`; config, ledger, fakes `a71ce88`; paths and replay `1b9205a`; scoring and cost `e148d60`; CLI `3bce9eb`; fixture `47f3b28`; review fixes `3cb956a` and the commit after it. Verifier, reviewer and eval-auditor pass, each on its second round. Every stage is a fake, so no number from M0 is a result.
- **In progress:** `tests/fixtures/tiny/labels.jsonl` is a draft and is not committed.
- **Next:**
  1. Eric reviews the labels. Then commit them.
  2. M1 Pull path: plan with `/milestone M1` in a fresh session.
- **How to verify:** `/prove`. Last result PASS: `check.sh` ALL PASSED, invariants PASS, two replays with identical alert IDs, replay in about 2 s.

## Open questions for Eric

- Labels: approve, or list changes. The close calls are cc-332 and cc-187 (labelled stale), cc-174 (Exxon becomes operator of a block, labelled "not a sale") and cc-293 (a minister defends the India-US deal, labelled as the same news as the signing).
- D-018: pull also gets the example headlines and push's similarity cut. D-019: the judge is told when a change is an edit. Both were chosen during the build. Keep them?

## Contract requests

None.

## Known limits, by deadline

**M1**
- `ids.cache_key` does not cover `judge.effort` or `judge.timely_days`. Both must be in the prompt version or the input before the first cached call.
- `judge.thinking` (D-014) and a `diff` section are missing from the config.
- A headline-only change is dropped and logged as `duplicate`, because the ID covers the text only.

**Before tuning in M2**
- Adding a monitor can move others between dev and held-out. Freeze the split.
- `compare` prints no dev recall, so there is nothing safe to tune against yet.

**Before any E1 or E2 number**
- Pull's last run is free, including gate and judge work on changes inside the window. On a two-day replay this makes a daily break-even price about 10 times too high. Favours pull.
- Pull gets one run after the last event, so pages over the cap at that point are lost. Pages already seen also use up the 40 search slots. Both favour push on busy monitors.
- Near-copies count towards pull's cap of 10 although they need no judge call. Slightly favours push.
- One search carries four query vectors for the price of one. Favours pull.
- An alert on a later update does not count for an earlier one. Unlisted pairs count as wrong. There is no paired interval for push against pull. The ANN price does not grow with the number of monitors.
- Source delay is known only for invented pages. Do not quote it.

**M3**
- `mark_event` runs before judging, so a crash in the live pipeline could lose an alert.
- An alert cites one article only.

**Unverified:** feeds other than CC-NEWS, and the embedding models.
