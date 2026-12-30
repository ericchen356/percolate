# Status

- **Milestone:** M3 Full, story clustering built. Plan and results: `docs/plans/stories.md`. M0, M1 and M2 (push path and E1: `docs/plans/M2.md`, `ranker.md`, `recall.md`) are closed.
- **Done:** all of the above on `main`, pushed up to `f0133ae`. Stories: `1118def` and the commits after it.
- **Result, push against pull:** `docs/results/README.md`. Push finds 86 of the 92 pieces of news on 200 reference monitors, 0.93 [0.88, 0.98] (D-034). The target of 95% is **narrowly missed**, and it is an upper estimate, because the pool uses the gate's models. Gated pull finds the same. Push alerts in 1.8 s at the median, hourly pull in 31 min. 1,000 monitors and 48 hours cost $10.6 against $34.5 for gated pull at the assumed $0.50 per 1,000 searches, on 9.3% of the feed, (at the full rate see "Result, crossover"). At the measured compute of a search both cost the same (D-032). These runs used the stand-in for stories.
- **Result, stories:** `docs/results/stories.md` (D-035). On the same monitors the same 86 pieces of news are found. Alerts that add nothing new fall from 27 of 167 to 13 of 147. At least 7 pages held back would have added something. The aim of about 0 duplicates is not reached.
- **Result, crossover:** the sweep of `docs/plans/crossover.md` is done (`percolate sweep`, `intervals`, `timing`, `crossover`).
  - `docs/results/crossover.md`, with the chart: the price of a search decides, and the number of monitors hardly matters. At the full rate, estimated from 200 monitors and 48 hours, push saves 19% on hourly pull that reads the same pages at $0.50 per 1,000 searches, 70% at $5 (such long lists are not sold there), and nothing for an operator of the index. With today's limits pull reads less: at $0.50, hourly pull costs 4% to 13% less than push and misses 7 of its 86 pieces of news, daily pull 82% less and misses 36.
  - `docs/results/intervals.md`: at the full rate, with today's limits and $0.50 per 1,000 searches, hourly gated pull costs 4% to 13% less than push and misses 7 of its 86 pieces of news. To find the same news it costs 22% to 90% more than push, or 11% more if it may miss one. The old $113 against $137 assumed searches that return 10.7 times as many pages, and says so now. The $10.6 against $34.5 on the sampled news stands.
  - `docs/results/timing.md`: for 40 results the lowest list price with a known rule is about $5 per 1,000 searches. There hourly pull costs $63 and misses 7 of 86, or $66 and misses 1, against $20.7. For an operator of the index both paths cost the same to within about 0.1% for the same work, pull that finds the same news 1% to 3% less, and hourly pull with today's limits, which misses 7, 27% to 36% less.
- **Next:**
  1. The judge is 97% of push's cost. A cheaper step before it would lower the cost of both paths more than another change of the gate.
  2. **Start here:** plan the router (`/milestone`). It needs an LLM call per new monitor, so a new spend amount first.
  3. One live adapter.
- **How to verify:** `/prove`. Last result: `check.sh` ALL PASSED (424 tests); invariants PASS on `runs/dev` and all `runs/x2_*`.
- **Machine state that is not in git:** the judge cache and model results in `.cache/percolate`, the news slices in `data/raw/news48*`, the CUDA environment in `.cache/venv-gpu` (the large runs start from it), all of `runs/`. Rebuilding everything costs about $51. The first replay of the tiny fixture with the new model takes 4 minutes on the CPU, later ones read the stored scores. The API key expires on 2027-01-22.

## Open questions for Eric

- **Spend.** About $51.25 of the approved $53 is used. The next steps need a new amount.
- **Check labels.** The gate rests on blind labels of 250 monitors (`runs/news48_fit_wide/blind_labels.jsonl`), and the result on those of 200 (`runs/news1000/blind_labels.jsonl`, 288 pages). Whether later pages add something is in `later_pages.jsonl` of `runs/news1000`, `runs/ref2_stories` and `runs/st_92`. The 156 fixture labels (`runs/label_check_dev.md`, `runs/label_check_heldout.md`) matter less than before, but are still unchecked.
- **A faster lookup?** Dropping monitors below the similarity cut before building results would make a lookup about three times faster at 100,000 monitors. It changes `MonitorIndex` in `types.py`. It moves the cost by less than 0.1%, so it can wait.
- **Ungated pull at the full rate, about $2.50 and new labels, or waive it.** It has no line in the crossover chart, which rule 1 of the plan asked for. `crossover.md` gives an estimate of its cost, marked as one, although D-029 quotes no cost from a sample. For an operator of the index it may cost about as much as push, and what it finds there is not known. A replay of it on the 200 reference monitors with `configs/pull_full_rate.yaml` would show both.
- Push the commits of slices 3 and 4 to the remote?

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
- Stories still split events: of 910 pairs of pages about one event, 399 share a story. A looser cut loses news, because the judge often calls a page old if it sees facts of a similar event. Telling the judge that the facts may be about another event could help, but any change of its prompt means paying for all calls again.
- Pages whose text is only site boilerplate count as near-copies, so the judge skips them: 22 of 873 skips on the reference. Pages without Latin letters would too.
- `docs/percolate-architecture.png` still says MinHash. Its script needs `rsvg-convert`, which this machine does not have.
- `mark_event` runs before judging, so a crash in the live pipeline could lose an alert. An alert cites one article only.
- asyncio needs a localhost socket on Windows, which the test socket block forbids. That test is skipped there.

**Unverified:** feeds other than CC-NEWS.
