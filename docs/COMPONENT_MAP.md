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

M0 is built with a fake for every model, index and store. The fakes compare words, so no M0 number is a result.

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
- Traps: Two gaps are strict expected failures: rewording (M3) and same words on another topic (M2). They fail the suite once fixed, so remove the marker then.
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
- Traps: An edit carries only its new paragraph. The clusterer has to compare it with its own page by containment, or the edit starts a new story and loses the facts already sent. M3's real clusterer needs the same rule. If only the headline changed, the headline becomes the new text (D-021).
- Status: real, on fake stages

## src/percolate/gate.py
- Role: cross-encoder, calibration and tau, for push and gated pull (D-013)
- Config keys: `rerank`
- Ledger events: `candidate_scored`
- Tests: `test_pipeline.py`
- Traps: tau is a placeholder until M2 chooses it on dev monitors.
- Status: real, on fake stages

## src/percolate/decide.py
- Role: shared back half: near-copy skip -> sent facts -> judge -> alert (D-012)
- Config keys: `state`, `judge`
- Ledger events: `judge_skipped`, `judged`, `alert_sent`, `alert_suppressed`
- Tests: `test_decide.py`
- Traps: Changes of one story are judged one after another, because each needs the facts the previous one sent. A failed or refused verdict does not mark the copy group as judged.
- Status: real, on fake stages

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

## src/percolate/push/pipeline.py
- Role: each change looks up monitors
- Run alone: `percolate replay --path push`
- Config keys: `match`
- Ledger events: `monitors_matched`
- Tests: `test_pipeline.py`
- Traps: Only push-type monitors are indexed. The others are logged as routed to pull and do not run on the push path until the M3 router.
- Status: real, on fake stages

## src/percolate/pull/cron.py
- Role: each monitor searches on a schedule
- Run alone: `percolate replay --path pull` or `pull_gated`
- Config keys: `pull`, `match.min_score`
- Ledger events: `search_run`, `judge_skipped` (over the cap)
- Tests: `test_pipeline.py`, `test_contracts.py`
- Traps: Runs after the last page exist so that late news is found. Their operations are marked uncharged, or pull would pay for time that push does not cover. When push gains a filter or a richer query, pull needs it too (D-018).
- Status: real, on fake stages

## src/percolate/pull/doc_index.py
- Role: hybrid search over the changes seen so far: BM25 and dense, fused by rank
- Run alone: `percolate search "<query>" [--example "..."] [--at <time>] [-k N]`
- Config keys: `pull.rrf_k`, `pull.fusion_depth`
- Ledger events: none (cron logs `search_run`)
- Tests: `test_doc_index.py`
- Traps: `add` rebuilds the BM25 index and copies the vectors. That is fine for the fixture and too slow for the M2 slice. Dense search always returns something, so a hit does not mean the page is relevant.
- Status: real

## src/percolate/runner.py
- Role: builds the stages, replays each path separately
- Run alone: `percolate replay --path both [--warm-up]`
- Config keys: `components`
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
- Role: held-out recall and precision, cost, the push-vs-pull table
- Run alone: `percolate compare <run> [--search-price X] [--misses]`, `percolate freeze-split`
- Config keys: `eval`, `prices`
- Ledger events: none
- Tests: `test_eval.py`
- Traps: Prices are applied after the run, so a new price needs no replay. Only push-type monitors are compared, recall uses held-out monitors only, and `--misses` shows dev monitors only. The split of a fixture is frozen in its `split.json`: run `freeze-split` after adding a monitor, and never delete the file.
- Status: real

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
| push/monitor_index.py | M2 |
| push/rerank.py | M2 |
| push/calibrate.py | M2 |
| push/stories.py | M3 |
| push/router.py | M3 |
| eval/report.py | M2 |
| eval/pool.py, eval/sweep.py | M3 |
| stream/adapters/ | M3 |
| dashboard/ | M4 |
