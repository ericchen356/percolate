# Component map

One entry per component. Each session that changes a component updates its entry. Keep each entry short: this is a map, not documentation.

Format:

```
## <module path>
- Role: <one line>
- Run alone: <CLI command>
- Config keys: <keys in configs/default.yaml>
- Ledger events: <event types it writes>
- Tests: <test files>
- Traps: <what goes wrong here, and how you notice>
- Status: stub | fake-backed | real
```

Every stage has a real implementation. The fakes serve the tests.

# Built

## src/percolate/types.py, config.py
- Role: contracts between stages; config schema
- Config keys: all of `configs/default.yaml`. `configs/fakes.yaml` is an overlay that makes every stage a fake (`replay --fakes`, and all tests).
- Ledger events: none
- Tests: `test_contracts.py`
- Traps: Track branches must not change them (`scripts/contract_guard.sh`). Unknown config keys are an error, and every judge model needs a price.
- Status: real

## src/percolate/clock.py
- Role: `SimClock` for decisions, `LiveStopwatch` / `FixedStopwatch` for durations
- Config keys: `latency`
- Ledger events: none
- Tests: `test_clock_ids.py`, `test_architecture.py`
- Traps: Measured time must never reach a decision, or two replays could differ (D-008).
- Status: real

## src/percolate/ids.py
- Role: every sha256 ID, digest and cache key
- Ledger events: none
- Tests: `test_clock_ids.py`
- Traps: IDs are pinned in a test. Changing the scheme invalidates saved runs and labels. The page hash covers title and text (D-021). The cache key takes the whole request body (D-020).
- Status: real

## src/percolate/ledger.py
- Role: record types and operation counts
- Ledger events: defines all 12
- Tests: `test_contracts.py`
- Traps: A new operation name needs a price or an entry in the uncharged list in `eval/cost_model.py`.
- Status: real

## src/percolate/fakes.py
- Role: deterministic stand-in for every stage
- Config keys: `components`, thresholds of each stage
- Ledger events: none
- Tests: `test_contracts.py`, `test_pipeline.py`
- Traps: Rewording is a strict expected failure, because the clusterer compares words. It fails the suite once fixed, so remove the marker then. The clusterer is used in real runs too: keep it fast.
- Status: real

## src/percolate/stream/replay.py
- Role: reads recorded pages and monitors in event-time order
- Run alone: `percolate replay --path both`
- Config keys: `paths.fixtures`
- Ledger events: none
- Tests: `test_fixture.py`
- Traps: File order breaks ties, so keep `pages.jsonl` sorted.
- Status: real

## src/percolate/stream/diff.py
- Role: new paragraphs only; drops typo fixes, dates, counters and bylines
- Run alone: `percolate replay --path push`, then look for `event_dropped`
- Config keys: `diff`
- Ledger events: none (ingest logs `no_new_text`)
- Tests: `test_diff.py`
- Traps: Doubtful changes are kept on purpose. Known gap: a swap of two real words one edit apart ("casual" and "causal", "passed" and "paused") counts as a typo fix and is dropped. Date and byline blocks are dropped from edits only; a new page keeps its full text.
- Status: real

## src/percolate/stream/ingest.py
- Role: shared front half: page -> diff -> change -> vectors -> story
- Config keys: `embed`, `stories`
- Ledger events: `event_ingested`, `event_dropped`, `story_assigned`
- Tests: `test_pipeline.py`
- Traps: An edit carries only its new paragraph. The clusterer keeps it in the story of its page, or the edit would start a new story and lose the facts already sent. If only the headline changed, the headline becomes the new text (D-021).
- Status: real

## src/percolate/gate.py
- Role: the cut before the judge, for push and gated pull (D-013): better score of the query and the nearest example, calibrated, against tau (D-027)
- Config keys: `rerank`. `configs/gate_similarity.yaml` is the overlay without the cross-encoder.
- Ledger events: `candidate_scored`
- Tests: `test_pipeline.py`, `test_rerank.py`
- Traps: tau belongs to one fit and one scorer. Change them together with `percolate calibrate --write`; a test compares them.
- Status: real

## src/percolate/decide.py
- Role: shared back half: near-copy skip -> sent facts -> judge -> alert (D-012)
- Config keys: `state`, `judge`
- Ledger events: `judge_skipped`, `judged`, `alert_sent`, `alert_suppressed`
- Tests: `test_decide.py`
- Traps: Changes of one story are judged one after another, because each needs the facts the previous one sent. A failed or refused verdict does not mark the copy group as judged.
- Status: real

## src/percolate/monitors/state.py
- Role: events ingested, copy groups judged and facts sent, per path, in SQLite
- Run alone: `percolate replay --path pull`
- Config keys: `state`
- Ledger events: none
- Tests: `test_state.py` (the same tests run on the fake)
- Traps: A replay keeps the store in memory, because it must start empty. The TTL hides old facts but not the alert ID, so exactly the same alert is never sent twice.
- Status: real

## src/percolate/monitors/generate.py
- Role: writes monitors from news headlines with an LLM: query, 3-5 example headlines, all four types
- Run alone: `percolate generate-monitors <seeds.jsonl> <out.jsonl> --created-at <ISO time> [--count 20]`
- Config keys: `generate`, `judge.concurrency`, `judge.max_spend_usd`
- Ledger events: none
- Tests: `test_generate.py`
- Traps: Seeds must be older than `--created-at`, and a replay refuses monitors created after it starts, so no monitor has seen the test pages. Seeds come from `make_tiny_fixture.py fetch --files ... --out ...`. About one seed in ten is not news, so pass spare ones. One monitor costs about $0.004, so 2k cost about $8.
- Status: real

## src/percolate/push/embed.py
- Role: text to normalised vectors with E5, for push and pull (D-017)
- Run alone: `percolate search "<query>"`
- Config keys: `embed`
- Ledger events: none
- Tests: `test_embed.py`; `uv run pytest -m live tests/test_embed.py` loads the real model, offline once cached
- Traps: Similarities of unrelated texts start at about 0.65, so a threshold from another model means nothing here. torch is imported on first use; keep it out of module level, or every CLI command waits for it. FAISS aborts in the same process (D-022).
- Status: real

## src/percolate/judge/ (judge, prompt, cache)
- Role: the one judge for every path: four checks, JSON output, escalation. `cache.py` makes the API calls, stores them and enforces the spending limit; the generator uses it too.
- Run alone: `percolate judge <monitor> <page key> [--sent "<fact>"]`
- Config keys: `judge`, `prices.judge_per_mtok`, `paths.cache`
- Ledger events: none (decide logs `judged`)
- Tests: `test_judge.py`, on the real SDK with a scripted transport
- Traps: Any change to the prompt, schema or settings changes every cache key, and the next full run is paid for again (D-020). An API error stops the run; it must never turn into a "no alert" verdict. Latency is that of the last attempt, without retries (D-023).
- Status: real

## src/percolate/eval/judge_check.py
- Role: scores the judge on the labelled rows of dev monitors, to tune its prompt
- Run alone: `percolate judge-check [--effort low|medium|high] [--monitor <id>] [--all]`
- Config keys: `judge`, `eval.dev_fraction`
- Ledger events: none
- Tests: `test_judge_check.py`
- Traps: It refuses held-out monitors (D-009). A later article counts as wanted only if the judge missed the news in the earlier ones.
- Status: real

## src/percolate/push/pipeline.py, monitor_index.py
- Role: each change looks up monitors in an exact index over query and example vectors
- Run alone: `percolate replay --path push`
- Config keys: `match`
- Ledger events: `monitors_matched`
- Tests: `test_pipeline.py`, `test_monitor_index.py`
- Traps: Only push-type monitors are indexed. The others are logged as routed to pull and do not run on the push path until there is a router. `top_k` can cut off monitors of a hot story: `monitors_matched` holds the hits, so check how often the limit is reached.
- Status: real

## src/percolate/push/rerank.py, calibrate.py
- Role: cross-encoder scores, and the fitted curve that turns a score into a probability
- Run alone: `percolate calibrate <run> [--scorer similarity] [--min-score 0.79] [--write]` fits it, for the run's similarity cut or a stricter one, (`eval/fit.py`)
- Config keys: `rerank`
- Ledger events: none (the gate logs)
- Tests: `test_rerank.py`, `test_fit.py`; `uv run pytest -m live tests/test_rerank.py` loads the real model
- Traps: The model returns raw logits. An artifact in `configs/calibration/` is refused if model, revision, scorer, `prompt`, `reads` or `min_score` differ from the config. The current one was fitted on `runs/news48_fit_wide` (`configs/fit_news.yaml` and `configs/fit_below_cut.yaml`) with its blind labels (D-034). That run left out pages below a raw score of 0.75, so it cannot fit the similarity scorer or compare rankers. Never fit on held-out monitors or on the 300 reference monitors: `calibrate` and `rankers` refuse those in `configs/reference_monitors.txt`, and `report` refuses a threshold that was fitted on a monitor it scores. Do not use `dtype: bfloat16` for a gate: its scores depend on the batch.
- Status: real

## src/percolate/push/store.py
- Role: keeps embeddings and cross-encoder scores on disk with their duration (D-028)
- Config keys: `paths.cache`
- Ledger events: none
- Tests: `test_rerank.py`, `test_embed.py`
- Traps: A stored result replays its first duration. A duration measured on a busy machine stays until `.cache/percolate/models.sqlite` is deleted.
- Status: real

## src/percolate/push/stories.py
- Role: groups changes by event, for every path (D-035): near-copies by their words and numbers, then the nearest earlier change by embedding. `overlap.py` holds the word sets.
- Run alone: `percolate stories <run>... --labels <blind-labelled run> [--ask]` compares groupings (`eval/stories.py`). `scripts/story_signals.py` compares signals and ways of joining on the labelled pairs.
- Config keys: `stories`. `configs/fit_stories.yaml` is the overlay of the runs that the threshold was chosen on.
- Ledger events: none (`ingest` logs `story_assigned`)
- Tests: `test_stories.py`, `test_story_eval.py`
- Traps: Joining different events loses news, because the judge often calls a page old news if it sees facts of a similar event. Only the first vector counts (title and lead). Near-copies are found by Latin words and digits only, and pages whose text is only site boilerplate look like copies of each other (22 of 873 skips on the reference). Changes must arrive in time order, or a late one can join a story from its future. `--ask` costs about $0.006 per page.
- Status: real

## src/percolate/pull/cron.py
- Role: each monitor searches on a schedule
- Run alone: `percolate replay --path pull` or `pull_gated`
- Config keys: `pull`, `match.min_score`
- Ledger events: `search_run`, `judge_skipped` (over the cap)
- Tests: `test_pipeline.py`, `test_contracts.py`
- Traps: Runs after the last page exist so that late news is found. Only their searches are uncharged (D-025), and the last run has no cap. A search skips settled pages. The searcher tracks near-copies itself and never asks the sent-state, so candidates do not depend on verdicts (D-024). When push gains a filter or a richer query, pull needs it too (D-018).
- Status: real

## src/percolate/pull/doc_index.py, bm25.py, arrays.py
- Role: hybrid search over the changes seen so far: BM25 and dense, fused by rank
- Run alone: `percolate search "<query>" [--example "..."] [--at <time>] [-k N]`
- Config keys: `pull.rrf_k`, `pull.fusion_depth`
- Ledger events: none (cron logs `search_run`)
- Tests: `test_doc_index.py`, `test_bm25.py`
- Traps: `bm25s` cannot add documents, so `bm25.py` is a growing index with the same scores; a test compares the two. Dense search always returns something, so a hit does not mean the page is relevant.
- Status: real

## src/percolate/runner.py
- Role: builds the stages, replays each path separately
- Run alone: `percolate replay --path both [--warm-up] [--overlay <file>]`
- Config keys: `components`, `pull.ungated_sample`
- Ledger events: `run_started`, `monitor_routed`
- Tests: `test_pipeline.py`
- Traps: Paths never share a component instance. `both` means push, pull and pull_gated. `replay --warm-up` first makes the judge calls in parallel and throws the decisions away; use it for a cold run, and leave it out when the cache is full. It works because candidates never depend on a verdict. Keep it that way.
- Status: real

## src/percolate/rundir.py
- Role: saves and loads a run: alerts, ledger, summary, config
- Ledger events: none
- Tests: `test_levers.py`
- Status: real

## src/percolate/invariants.py
- Role: properties every run must have
- Run alone: `percolate invariants <run>`
- Ledger events: none
- Tests: `test_levers.py`
- Traps: Each check has a test that breaks a run on purpose. Add one with every new check.
- Status: real

## src/percolate/explain.py
- Role: why something matched or did not
- Run alone: `percolate explain <id> [--monitor <id>] --run <run>`
- Ledger events: none
- Tests: `test_levers.py`
- Traps: If it cannot answer, a ledger event is missing.
- Status: real

## src/percolate/doctor.py
- Role: checks the machine
- Run alone: `percolate doctor`
- Ledger events: none
- Tests: `test_levers.py`
- Traps: Reports whether the API key is set and never prints it.
- Status: real

## src/percolate/eval/ (labels, split, metrics, cost_model, compare)
- Role: recall and precision, cost, the push-vs-pull table
- Run alone: `percolate compare <run> [--search-price X] [--misses] [--heldout]`, `percolate freeze-split`
- Config keys: `eval`, `prices`
- Ledger events: none
- Tests: `test_eval.py`
- Traps: Prices are applied after the run, so a new price needs no replay. Only push-type monitors are compared. Recall is that of the dev monitors unless `--heldout` is given; do not use it while tuning. The split of a fixture is frozen in its `split.json`: run `freeze-split` after adding a monitor, and never delete the file. A path that ran a sample of the monitors gets no cost.
- Status: real

## src/percolate/eval/fit.py, label_sheet.py
- Role: fits the calibrator and chooses tau on dev monitors (D-027); writes the labels as text for a person to check
- Run alone: `percolate calibrate <run>`, `percolate rankers <run>` (compares the models in `configs/rankers.yaml`), `percolate label-sheet <run>`
- Config keys: `rerank.recall_target`
- Ledger events: none
- Tests: `test_fit.py`
- Traps: The run needs tau 0, or pairs below it have no verdict. The leave-one-out line shows how far the choice depends on one monitor.
- Status: real

## src/percolate/eval/blind.py, report.py
- Role: labels alerts with a stronger model that does not see the path; writes the E1 table and chart
- Run alone: `percolate blind-label <run>...`, `percolate report <run> [--pool <loose push run>] [--ablation <run>] [--out <folder>]`
- Config keys: `eval.blind`, `prices.search_sweep`
- Ledger events: none
- Tests: `test_report.py`
- Traps: Recall is pooled over the alerts of all paths, so it is an upper bound. With `--pool` it covers the monitors of that run, made with `configs/pool.yaml`, and counts its news too (D-034). Label all runs of one comparison in one call, or their pools differ. The limits in `report.LIMITS` are part of the result: update them with the pipeline.
- Status: real

## src/percolate/eval/sweep.py
- Role: cost of push and gated pull for any number of monitors, interval and search price, from the counts of one run, and the crossover (E2)
- Run alone: `percolate sweep <run> [--sampled]`
- Config keys: `eval.sweep`, `prices`
- Ledger events: none
- Tests: `test_sweep.py`
- Traps: It works at the full change rate unless told otherwise (D-030). It scales the searches with the interval and leaves the gate and the judge as they were. Cells marked `!` are those where the searches cannot return enough pages for that, so do not quote them. The mark is a best case: a cell without it still needs a replay to show equal recall (`percolate intervals`). `Monitor.schedule` is ignored. A new operation that is done once per page belongs in `SHARED`, or it grows with the monitors. The crossover at a low search price depends on whether pull pays to embed its index, so show both columns. Charging it makes no sense at the price of a bought search. The measured compute of a search and of a lookup come from `percolate timing`, and the search grows with the look-back and the change rate. `prices.search_compute` is for the small index of a slice. Only `report` uses it, also in the panel of its chart for the whole feed, where it is 13 times too low ($0.03 of $113).
- Status: real

## src/percolate/eval/timing.py
- Role: times a search of pull and a lookup of push over growing indexes, made of copies of a slice (E2)
- Run alone: `percolate timing <run>`, 70 seconds in the environment that made the run
- Config keys: `eval.timing`. Its results are typed into `prices.search_compute_per_page` and `prices.lookup_compute_per_monitor`.
- Ledger events: none
- Tests: `test_timing.py`
- Traps: Nothing else may run on the machine. One thread, because the price is that of one vCPU. Without `gc.freeze` the garbage collector searches the test indexes and a lookup takes up to three times as long. After a change of either index, measure again and update both prices.
- Status: real

## src/percolate/eval/intervals.py
- Role: what pull reads, finds and costs at other intervals, from a replay of each, against push of one base run (E2). Gated pull, or pull without the gate if the run has only that.
- Run alone: `percolate replay ... --path pull_gated|pull --interval <minutes>`, then `percolate intervals <base run> <run>... [--whole-feed <run>]... --labels <blind-labelled run>`
- Config keys: `prices`, `eval`. `configs/pull_full_rate.yaml` is the overlay for the full change rate.
- Ledger events: none
- Tests: `test_intervals.py`
- Traps: Only runs named with `--whole-feed` are priced at the full change rate. Nothing checks that their limits were divided by the right number. The limits in the overlay fit a slice of 9.3%, so another slice needs others. Pull that reads less costs less: never quote its cost without the news it finds. `scripts/check_full_rate.py` tests that dividing the news and the limits leaves pull the same share.
- Status: real

## src/percolate/eval/crossover.py, chart.py
- Role: the E2 chart: news found next to the cost at three prices of a search, the crossover and the saving. `chart.py` holds the colours and the frame that it shares with the E1 chart.
- Run alone: `percolate crossover <base run> <whole-feed replay>... --labels <blind-labelled run> --out <png>`, also prints the numbers as tables
- Config keys: `prices.search`, `prices.search_listed`, `prices.search_listed_results`, `prices.search_compute_per_page`, `eval.sweep`
- Ledger events: none
- Tests: `test_crossover.py`
- Traps: Replays of pull without the gate form a group of their own below the others, never the headline (D-013). Label all runs of the chart in one call, into a copy of the pool (`runs/pool_ref2_all`), because `blind-label` overwrites the labels in every folder it gets. Every replay is priced at the full change rate, so its limits have to be divided like the news (`configs/pull_full_rate.yaml`). The names of the rows multiply them back. The lower panels assume that pull reads what push reads, the upper ones do not. It refuses a replay with the limits of today, but cannot tell whether other limits were divided by the right number. `prices.search_listed_results` belongs to the service behind `prices.search_listed`: change both together.
- Status: real

## configs/slice.yaml, scripts/make_news_slice.py
- Role: the large run: 48 hours of CC-NEWS, thinned evenly, and 2,000 generated monitors in `data/raw/news48/` (not in git)
- Run alone: `percolate replay --fixture news48 --overlay configs/slice.yaml --warm-up --out runs/<name>`
- Tests: none; `sampling.json` beside the pages holds the share of the news that was fetched
- Traps: push's cost follows the change rate and a scheduled search does not, so always read the cost at the full rate too (D-030). The overlay puts the models on the GPU, which needs a CUDA build of torch: here that is a second environment, `.cache/venv-gpu`, and `percolate` is run from it.
- Status: data

## tests/fixtures/tiny/
- Role: 244 CC-NEWS leads, 49 invented page versions, 60 monitors, labels
- Run alone: `uv run --group fixture python scripts/make_tiny_fixture.py build`
- Ledger events: none
- Tests: `test_fixture.py`
- Traps: `fetch` needs the network and writes to `.cache/`. Labels were judged on the stored 60 words, not on the full article.
- Status: data

# Not built

| Module | Milestone |
|---|---|
| push/router.py | M3 |
| eval/pool.py | M3 |
| stream/adapters/ | M3 |
| dashboard/ | M4 |
