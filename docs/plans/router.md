# Plan: the router (E6)

Status: **proposed, waits for Eric's approval.** Nothing is built and nothing was spent.

## Goal

A new monitor is sent to push or to scheduled pull by what it asks for, and not by a type that someone wrote into the fixture. E6 shows what goes wrong without this. Context doc §11.6, §16.3 (E6); D-012, D-014, D-020.

## Where it stands

`runner.py` reads `Monitor.mtype`, which the fixture carries. Push leaves out every monitor that is not of type `push`, and nothing runs those next to it: the pull paths are the rival, not the other half of the system.

`runs/news48` ran gated pull on all types (2,000 monitors, 48 hours of sampled news, the first gate):

| Type | Monitors | Judge calls per monitor | Alerts per monitor | Busiest four, judge calls |
|---|---|---|---|---|
| push | 1,900 | 2.5 | 0.52 | 87, 70, 65, 54 |
| broad | 33 | 6.8 | 4.61 | 74, 45, 16, 14 |
| aggregate | 34 | 1.5 | 0.06 | 11, 7, 6, 5 |
| negative | 33 | 0.9 | 0.00 | 6, 5, 3, 2 |

This questions the design in two places:

1. **Broad monitors may not need pull.** They cost 2.7 times as much to judge as a push monitor, and the busiest push monitors cost more than the busiest broad one. The trouble may be the number of alerts, and a schedule does not solve that by itself.
2. **Pull as built does not answer the other two types either.** It asks the judge whether one page matters to the monitor. No page says "there was no news for a week", and no single page holds a count. Sending them to pull is right only if pull gets something that answers them.

So E6 as planned ("aggregate and negative monitors on push compared with pull") would show two paths that both fail. The plan measures this before it builds more.

## Rules fixed before any result

1. The router sees the query and the example headlines. It never sees `mtype`, the news or what a path found.
2. The type that the generator was asked for is only a first yardstick, because a model of the same family wrote the query. The errors, and a random sample of the rest, go to Eric as a short list to check.
3. The prompt is written on dev monitors only. One look at the others: those of the news slice that no prompt was tried on.
4. The two errors do not weigh the same. A push monitor sent to pull is told later. An aggregate or negative monitor sent to push is never answered. Both are reported, and the prompt is chosen to make the second rare: at most 2 of 67 on the news slice.
5. An answer that cannot be used sends the monitor to pull, and the ledger says so.
6. The comparison of push and pull does not change. It stays on push-type monitors.

## Slices

| # | Slice | Check | Spend |
|---|---|---|---|
| 1 | `push/router.py`: one structured call to the small model per monitor, cached (D-020). `percolate route <fixture>` prints the types and the errors | Unit tests on a stub; the tiny fixture; then one look at 100 monitors of the other types and 300 push monitors | under $0.50 |
| 2 | E6, first part: the 100 monitors that are not push, on push and on gated pull with today's gate. Cost, alerts per day and how many are answered, by type | Invariants; table by type | under $1.50 |
| 3 | The system as one: the runner sends each monitor where the router says, and `explain` says why | The tiny fixture; push-type monitors get the same alerts as before | none |
| 4 | **Only if slice 2 shows the gap, and after a new approval:** pull answers the other two types. Negative: at the end of the period, an alert if no page passed the judge. Aggregate: one call per period over the pages that did | Traps in the tiny fixture for both | to be priced after slice 2 |

The small model costs about $0.0001 to $0.0002 per monitor, so the router adds well under a dollar for 2,000 monitors. Most of the spend is the judge in slice 2. The four types and the config of the router need a change of `config.py` (model, effort, prompt version), and slice 3 may need a field in the ledger.

**Spend asked for:** up to $2. About $5.50 of the approved $58 is left, but the last $5 were approved for ungated pull, so using the rest for this needs a yes.

## Questions for Eric

1. **Should broad monitors go to push if slice 2 confirms that they are affordable there?** Recommended: yes, and say so in the design. It would leave pull with only the two types that need a schedule.
2. **Should slice 4 be part of the project?** Recommended: decide after slice 2. Without it the README has to say that the router keeps these monitors off push, but that nothing answers them yet.

## Risks

- 34 aggregate, 33 negative and 33 broad monitors are few. The results are counts, with intervals, and not rates to two digits.
- Generated queries are clearer than those of people ("Alert me if a week goes by without ..."). The router will look better here than in use.
- A window of 48 hours is shorter than most periods that negative monitors name, such as a week or a month. They can be routed here, but hardly answered.

## Not in this plan

A cheaper step before the judge, live feeds, changes of the gate, and a per-monitor threshold.
