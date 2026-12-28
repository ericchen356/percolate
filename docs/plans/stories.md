# Plan: real story clustering

Status: **approved by Eric, 2026-12-28**, with following the recommendations.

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

This first look was made before the measurement was in the repo. The tables under "Results on the fitting monitors" replace it. E5 at 0.91 joins 45% of the pairs with 94% precision, at 0.88 it is 60% with 80%. So E5 alone will not reach "about 0 duplicates" with a strict threshold.

## Rules fixed before any result

1. **Fitting:** the labelled pages of the 250 fitting monitors. **One look:** those of the 200 reference monitors. Their recall is known, but nothing about their stories was used.
2. **The error that counts is over-merging:** a joined pair of different events can lose an alert. A threshold must lose no more than 1% of the news that is found today, counted after the judge. Of those, the one with the fewest repeated alerts wins.
3. Both paths use the same stories, as now (D-012). A story never depends on the path, the monitor or the clock.
4. The report gives repeated alerts per path. An alert about a later development counts as a repeat only if the labeller says that it adds nothing. That needs a new label.

## Amendment to rule 2, before any label on later pages existed

The runs at 0.86, 0.88 and 0.90 had shown that the judge does not always tell two events apart when it gets the facts of another one: 18, 14 and 7 of 186 pieces of news were lost, counted by the labeller's groups. Reading the seven showed two kinds. Some were real losses (a second meeting at the same summit). In others the user had been told already: the EU-India trade deal was lost by the count, while the alerts sent before held the signing, filed by the labeller under another event.

So rule 4's question also decides about lost news. For every wanted page that was held back, the labeller gets what this monitor was told before in the same story or about the same event, and says whether the page adds something. It does not learn whether the page was sent. **A piece of news is lost if no alert tells it any more, by the groups, and one of its held-back pages would have added something.** So the change can only lower the count by groups, never raise it. News that is still told counts as kept, even if a later page about it was wrongly held back. The limit stays at 1%, which is one piece of 186. The count by groups alone and the held-back pages are reported next to it. Two stricter thresholds, 0.92 and 0.94, are added.

This was changed after seeing results on the fitting monitors, so it is a choice made on them, like the threshold. It was committed together with the results and the threshold (`1118def`), so only file times show that it came before the first label on a later page. The reference was still untouched.

**The sentence in bold was corrected after the look at the reference**, when an audit found that it did not say what the code counts. As committed in `1118def` it read "A piece of news is lost if one of its held-back pages would have added something", without the condition that no alert tells the news any more. Read that way, 0.92 loses 9 pieces and 0.94 at least 3, so neither passes. What the code counts did not change.

## Slices

| # | Slice | Check | Spend |
|---|---|---|---|
| 1 | Measure: pairwise precision and recall of a clusterer against the labels, as a command | Reproduces the table above | none |
| 2 | `push/stories.py`: MinHash for near-copies, then the nearest story within 48 hours by embedding | Unit tests; the tiny fixture keeps its recall | none |
| 3 | Compare the signals: E5, the gate's cross-encoder read page against page, both with shared names and numbers | The command of slice 1, on the fitting monitors | none |
| 4 | Fit the threshold by rule 2, and replay both paths | Invariants; news lost is at most 1% | under $1 |
| 5 | Label later developments, one look at the reference, E5 | Verifier, reviewer, eval-auditor | about $2 |

## Results on the fitting monitors

**Signals** (3,929 pairs of wanted pages of one monitor, 910 about the same event; combinations by logistic regression, tested on other monitors than fitted):

| Signal | AUC | Average precision |
|---|---|---|
| E5 similarity | 0.90 | 0.80 |
| gte cross-encoder, page against page | 0.81 | 0.60 |
| Shared names | 0.80 | 0.61 |
| Shared numbers | 0.56 | 0.28 |
| E5 with the cross-encoder | 0.89 | 0.77 |
| E5 with names and numbers | 0.90 | 0.75 |

Nothing clearly adds to E5, so it is the only signal. With every monitor weighing the same, E5 has an AUC of 0.96 and the best combination 0.97.

| Way to join a story, cut | Joins, of 910 pairs about one event | Share of its joins that are right | Largest story |
|---|---|---|---|
| stand-in | 1 | 1 of 1 | |
| nearest earlier page, 0.94 | 279 | 99% | 71 pages |
| **nearest earlier page, 0.92** | 399 | 95% | 75 |
| nearest earlier page, 0.90 | 489 | 83% | 126 |
| nearest earlier page, 0.88 | 553 | 78% | 181 |
| nearest earlier page, 0.86 | 663 | 49% | 255 |
| nearest story centre, 0.92 | 423 | 91% | 74 |
| nearest story centre, 0.90 | 511 | 82% | 170 |
| nearest story centre, 0.88 | 637 | 52% | 197 |
| nearest story centre, 0.86 | 792 | 37% | 1,496 |

The two ways are about level where joins are mostly right. The nearest page is simpler. `scripts/story_signals.py` prints both tables.

**Threshold.** The same gate, push alone, the stand-in as the base:

| Cut | News found | Gone by the labeller's groups | Lost by the amended rule | Correct alerts | About news already told |
|---|---|---|---|---|---|
| stand-in | 186 | | | 351 | 165 |
| 0.94 | 186 | 0 | 0 | 299 | 113 |
| **0.92** | 184 | 2 | **0** | 279 | 95 |
| 0.90 | 179 | 7 | 5 | 249 | 70 |
| 0.88 | 172 | 14 | not asked | 229 | 57 |
| 0.86 | 168 | 18 | not asked | 215 | 47 |

- **0.92 is chosen (D-035).** By the rule as first written, with the count by groups, it would have been 0.94.
- At 0.90 only the pages of news that was gone were asked about, and at 0.94 nothing was gone. 0.88 and 0.86 were not asked about, because 0.90 already fails. So the runs were compared on all alerts about news already told, and not on those that add nothing.
- **0.92 is not free of loss.** Of 73 labelled wanted pages held back, 12 would have added something, on 9 pieces of news that were told by another page. Of the 95 later alerts, the labeller finds something new in 57 and nothing in 38.
- Both pieces that are gone at 0.92 are meetings with a company's head at a summit that the user had been told about.
- On the dev monitors of the tiny fixture, recall stays at 32 of 33 and duplicate alerts fall from 6 to 3.
- Judge calls do not fall: only near-copies skip the judge, and the stand-in already found the same 699 of them.
- MinHash is not used. The word sequences of a page are compared exactly through an inverted index, which takes about 1 ms per page together with the similarity.

## The look at the reference (fixed before the run)

Push and gated pull run once on the 200 reference monitors with 0.92. The base is `runs/news1000`, which has the same gate and the stand-in. Reported are news found, gone and lost, repeats, and held-back pages that had news, for both paths. Nothing is changed after it.

## Result on the reference

One run, nothing changed after it. All 86 pieces of news are still found. Alerts about news already told fall from 55 to 34, and those that add nothing from 27 to 13. At least 7 pages held back would have added something. The full table is in `docs/results/stories.md`. Spend: about $3.25.

## Risks

- **Monitors with many similar events**, such as travelling heads of state: the pages look alike and the events differ. They hold much of the news, so the result is also reported with every monitor weighing the same.
- **Story IDs change**, so sent facts change, and some judge calls are new. Most requests have no sent facts and stay in the cache.
- Clusters drift when a story grows. A page is compared with the pages of a story and not only with its centre, if slice 3 shows that this matters.

## Not in this plan

The router, live feeds and the crossover sweep.
