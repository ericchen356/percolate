# E5: what grouping pages into stories does

A monitor should hear about an event once, and again only if there is something new. Pages are now grouped into stories by the similarity of their embeddings (D-035), and the judge sees the facts already sent about the story. Before, a word-overlap stand-in did the grouping.

Runs `ref2_stories` (new) and `news1000` (stand-in, the same monitors taken from it) on 200 push-type monitors that nothing was fitted on, over 9,677 page changes in 48 hours of CC-NEWS (a 9.3% sample). Same gate, judge and pages. Pull searches every 60 minutes.

| Push | Stand-in | Stories |
|---|---|---|
| Pieces of news found | 86 | **86** |
| Alerts | 167 | 147 |
| Alerts about wanted news | 141 | 120 |
| of these, about an event the monitor had been told about | 55 | 34 |
| their share, every monitor weighing alike | 17% | 12% |
| repeats: those that add nothing new for the user | 27 | **13** |
| Repeats, as a share of all alerts | 16% [9%, 22%] | 9% [3%, 14%] |
| Wanted pages held back that would have added something | not measured | at least 7 |
| Pages judged | 6,061 | 6,061 |
| Judge cost | $1.89 | $1.86 |

Gated pull sends the same alerts, finds the same news and holds back the same pages (at least 7 with something new), with 26 and 12 repeats: the labeller judged one alert differently, because pull had told the same news in another order. Intervals are 95% bootstrap intervals over monitors. The number of repeats falls by 14 [3, 30]: it falls for 6 monitors and rises for none.

- **No piece of news is lost, out of 86.** With so few, on 46 monitors, a loss of 4% or a little more cannot be excluded.
- **The aim of the design, about 0 duplicates, is not reached.** 5 of the 13 repeats left are on one monitor, about one trade agreement. A looser grouping sends fewer alerts about events already told, but on the fitting monitors it lost news: the judge often calls a page old news if it is shown facts about a similar event.
- **At least 7 of 21 pages held back had something new**, such as a sentence in a court case that the monitor knew about, or two more countries hit by an attack. Only pages that an earlier run had alerted on can count as wanted. 30 more pages that the judge turned down and 53 near-copies, in stories already alerted on, have no label. For the stand-in no such page has a label, so its loss is not known.
- **Grouping does not make the judge cheaper.** Only near-copies skip the judge, and the stand-in found the same ones.
- Earlier results said that 55 of 141 alerts repeat news. By this closer look, 28 of those 55 told something new.

## How it was measured

- The threshold (0.92) was chosen on 250 other monitors and committed (`1118def`) before the reference was run once. The rule for the choice was changed after the first results on those 250 monitors. By its first version the threshold would have been 0.94. The wording of the changed rule was corrected after the look at the reference, but not what the code counts. `docs/plans/stories.md` has the rule, the change and the table.
- The recall of these 200 monitors with the stand-in was known before, and so were the 55 alerts about events already told. Their pages are the same as those of the fitting monitors.
- News is what the blind labels of the first scoring call wanted, grouped by event. "Found" means that a page about the event was sent. Two alerts of the new run have no label and count neither as right nor as repeats.
- A repeat is only looked for within one event as the labeller grouped the pages. If it split an event, the second telling counts as new, so repeats are a lower bound in both columns.
- Whether a later page adds something was asked of the same model that wrote the other labels. It is also the model that the judge escalates to. It saw the monitor, what had been sent on the subject before, and the page, but not whether the page was sent. **No person has checked these labels.**

`percolate stories runs/news1000 runs/ref2_stories --labels runs/pool_ref2 --ask` prints the table and the intervals. The repeats per monitor and the pages without a label were counted separately, from `later_pages.jsonl` and the ledger.
