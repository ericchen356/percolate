# Plan: real story clustering

Status: **proposed, 2026-12-26.** Not approved yet.

## Goal

A monitor is told once about an event, and again only when there is something new. Context doc §11.7, §16.2, §16.3 (E5), §16.4 ("duplicate alerts about 0"); D-011, D-012, D-017.

## Why now

The word-overlap stand-in hardly works on news. On the 250 fitting monitors (`runs/news48_fit_wide`), the blind labels hold 907 pairs of alerted pages about the same event, and the stand-in put **one** of them into one story. 377 correct alerts tell 192 pieces of news. The facts already sent are looked up by story, so the judge never learns that the user knows the event.

Pairs of pages that alerted are a skewed sample: a pair that the stand-in did join often gives one alert only. So the 1 of 907 is a lower bound. Four monitors hold 713 of the 907 pairs, and the one about travelling heads of state holds 259.

First look at the signal, on 3,906 pairs from the same monitor:

| Same event, told by | AUC | Average precision |
|---|---|---|
| E5 similarity of the pages | 0.90 | 0.80 |
| Shared words | 0.83 | 0.64 |

E5 at 0.91 joins 45% of the pairs with 94% precision, at 0.88 it is 60% with 80%. So E5 alone will not reach "about 0 duplicates" with a strict threshold.

## Rules fixed before any result

1. **Fitting:** the labelled pages of the 250 fitting monitors. **One look:** those of the 200 reference monitors. Their recall is known, but nothing about their stories was used.
2. **The error that counts is over-merging:** a joined pair of different events can lose an alert. A threshold must lose no more than 1% of the news that is found today, counted after the judge. Of those, the one with the fewest repeated alerts wins.
3. Both paths use the same stories, as now (D-012). A story never depends on the path, the monitor or the clock.
4. The report gives repeated alerts per path. An alert about a later development counts as a repeat only if the labeller says that it adds nothing. That needs a new label.

## Slices

| # | Slice | Check | Spend |
|---|---|---|---|
| 1 | Measure: pairwise precision and recall of a clusterer against the labels, as a command | Reproduces the table above | none |
| 2 | `push/stories.py`: MinHash for near-copies, then the nearest story within 48 hours by embedding | Unit tests; the tiny fixture keeps its recall | none |
| 3 | Compare the signals: E5, the gate's cross-encoder read page against page, both with shared names and numbers | The command of slice 1, on the fitting monitors | none |
| 4 | Fit the threshold by rule 2, and replay both paths | Invariants; news lost is at most 1% | under $1 |
| 5 | Label later developments, one look at the reference, E5 | Verifier, reviewer, eval-auditor | about $2 |

## Risks

- **Monitors with many similar events**, such as travelling heads of state: the pages look alike and the events differ. They hold much of the news, so the result is also reported with every monitor weighing the same.
- **Story IDs change**, so sent facts change, and some judge calls are new. Most requests have no sent facts and stay in the cache.
- Clusters drift when a story grows. A page is compared with the pages of a story and not only with its centre, if slice 3 shows that this matters.

## Not in this plan

The router, live feeds and the crossover sweep.
