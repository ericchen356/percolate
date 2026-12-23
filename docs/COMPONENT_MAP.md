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

## src/percolate/clock.py
- Status: not built

## src/percolate/ids.py
- Status: not built

## src/percolate/ledger.py
- Status: not built

## src/percolate/stream/replay.py
- Status: not built

## src/percolate/stream/diff.py
- Status: not built

## src/percolate/monitors/generate.py
- Status: not built

## src/percolate/monitors/state.py
- Status: not built

## src/percolate/pull/doc_index.py
- Status: not built

## src/percolate/pull/cron.py
- Status: not built

## src/percolate/judge/judge.py
- Status: not built

## src/percolate/push/embed.py
- Status: not built

## src/percolate/push/monitor_index.py
- Status: not built

## src/percolate/push/rerank.py
- Status: not built

## src/percolate/push/calibrate.py
- Status: not built

## src/percolate/push/stories.py
- Status: not built

## src/percolate/push/router.py
- Status: not built

## src/percolate/push/pipeline.py
- Status: not built

## src/percolate/eval/ (pool, metrics, cost_model, sweep, report)
- Status: not built

## src/percolate/stream/adapters/ (wikipedia_sse, gdelt, rss, hn, testsite)
- Status: not built

## dashboard/
- Status: not built
