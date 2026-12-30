# E2: what a search and a lookup cost when their indexes grow

Gated pull searches an index of pages, push looks up an index of monitors. `percolate sweep` needs the price of both. Until now the search was priced from an index of 9,677 pages, a tenth of the feed, and the lookup from the comparison of vectors alone. Here both were timed on the same machine, with one thread and the code of the replays.

## Result

**For an operator who runs the search index, neither path saves money for the same work.** The searches and lookups are at most about 0.1% of the total, because the judge is 97% of it. Pull that reads less costs less and finds less: at the full rate, hourly pull with today's limits costs 27% to 36% less than push and misses 7 of its 86 pieces of news, with 86 results and a cap of 21 it costs 13% less and misses 1, and pull that finds the same news costs 1% to 3% less ([`intervals.md`](intervals.md)). So cost is no reason for push here. Its delay is one.

**Which path needs less compute depends on how often a monitor searches.** If both paths pay for the embeddings of the pages, and with a look-back of 48 hours, push needs less if pull searches more often than about every 10 hours. If only push pays for them, it also needs enough monitors (table below). With a faster lookup, push would win at longer intervals too: up to 14 hours at the 1.8 us measured for 1,000 monitors, and at every interval at the 0.77 us of a lookup that returns only the best of 100,000. From an interval of 1 day on, the look-back is two intervals, so pull reads each page twice however rarely it searches.

**For a buyer of searches, the price list decides.** For 40 results, the lowest list price with a known rule is about $5 per 1,000 searches. The $0.50 assumed here is below every list price whose rule was found, which favours pull. Serper may be near it.

## Time by size of the index

Pages and monitors of `data/raw/news48-ref2`, median of 5 rounds, on an i5-13400. Each round repeats the same 10 monitors or pages. A second run gave the same within 7%, and within 12% at 1,000 monitors.

| Pages in the index | One search of pull | For each page |
|---|---|---|
| 10,000 | 5.9 ms | 0.59 us |
| 30,000 | 16 ms | 0.54 us |
| 100,000 | 52 ms | 0.52 us |

| Monitors in the index | One lookup of push, every monitor returned | For each monitor | The best 500 returned | For each monitor |
|---|---|---|---|---|
| 1,000 | 1.8 ms | 1.8 us | 1.3 ms | 1.3 us |
| 10,000 | 23 ms | 2.3 us | 9.0 ms | 0.90 us |
| 100,000 | 264 ms | 2.6 us | 77 ms | 0.77 us |

- **A search grows in a straight line.** A lookup grows a little faster: 100 times the monitors take 147 times as long. Its price is 2.7 us for each monitor, which fits 10,000 to 100,000 monitors and is too high for fewer. More than 100,000 were not timed.
- With the 104,000 pages that the full feed brings in the look-back of 48 hours, a search takes about 56 ms. That is $0.00078 per 1,000 searches on the $0.05 per hour vCPU, 13 times the $0.00006 used before.
- **Most of a large lookup is not the search.** The runs return every monitor, so that none is lost (D-031), and build a result for each, though fewer than 2% of them pass the similarity cut. A lookup that drops the others first should come close to the last two columns. That is not built, so push is charged for the slow one, 2.7 us.

## From how many monitors push needs less compute

From `percolate sweep runs/news1000`, 1,000 monitors and 48 hours. Both paths need the embeddings of the same pages.

| Pull every | Both pay for the embeddings | Only push pays for them |
|---|---|---|
| 15 minutes | 1 | 107 |
| 1 hour ! | 1 or 2 | 465 |
| 6 hours ! | about 10 | 6,524 (extrapolated) |
| 1 day ! | never | never |

! Not equal work at the full rate: with today's limits pull cannot read the pages that push reads. These cells compare compute, not equal services.

- The command prints 1 in the whole first column, because the price of a lookup leaves out its fixed part, about 0.02 ms. The table has it.
- The first column fits an operator who runs both on the same pages. The second fits one who has a search index already and adds push to it without reusing its vectors.
- **These numbers do not depend on the amount of news.** With more pages, a search reads more and push looks up more often, by the same factor.
- At 1 day the result hangs on the slow lookup. With the 0.77 us of the fast one, push would need less there too, from somewhere between 1,000 and 10,000 monitors on.
- The total hardly moves. For 1,000 monitors and searches every 15 minutes both paths cost $113 at the full rate (10.7 times the news of the slice), and push saves 0.1%. The run behind the $113 used the stand-in for stories, so it is no final cost. The crossovers do not depend on that, because the judge costs both paths the same.

## What search services charge

List prices, read on 2026-12-30 from the pages of the services. Prices per 1,000 searches, without the full text of the pages.

| Service | 40 results | 86 results | 215 results | A longer list costs more |
|---|---|---|---|---|
| [You.com](https://you.com/docs/pricing) | $5 | $5 | at most 100 | no |
| [Linkup](https://www.linkup.so/pricing), standard | $5 * | $5 * | limit not found | not stated |
| [Brave](https://brave.com/search/api/), 20 per request | $10 | $25 | at most 200 | yes, by request |
| [Firecrawl](https://www.firecrawl.dev/pricing), Hobby plan | $10 | $23 | $56 | yes |
| [SerpApi](https://serpapi.com/pricing), Starter plan | $25 * | $25 * | limit not found | no |
| [Parallel](https://docs.parallel.ai/getting-started/pricing), fast | $31 * | $77 * | limit not found | yes |
| [Exa Monitors](https://exa.ai/pricing) | $32 * | $78 * | limit not found | yes |
| [Exa](https://exa.ai/pricing) search, lite | $34 | $80 | at most 100 | yes |

\* If one response can hold that many, which the pages do not say.

- The table has the entry plans. In Firecrawl's Scale plan ($599 for 1 million credits, billed yearly) 40 results cost $4.79. Linkup also lists $1 for a search of the web as of a past date, which is no use for a monitor, and $0.25 for custom deployments.
- [Serper](https://serper.dev) lists $0.30 to $1 per 1,000 credits in bundles. How many results a credit buys was not found, so it may be near $0.50. Tavily and Perplexity return at most 20 results.
- **At $5 per 1,000 searches, hourly pull with today's limits costs $63 for the 200 monitors of `intervals.md`, against $20.7 for push**, and misses 7 of the 86 pieces of news. Where the price is flat up to 100 results, as at You.com, pull with 86 results and a cap of 21 costs $66 and misses 1. At the assumed $0.50 the two cost $19.9 and $22.9.
- **Whether a longer list costs more depends on the service.** Where it does not, the 11% more for 86 results at $0.50 holds as it is. The list of 215 results, with which hourly pull finds all of the news, is over the limit of three of these services, and only Firecrawl states a price that covers it.
- Paging and extra results are computed from the stated rules. That each page of Brave is billed as a request is an inference. Large customers may pay less.
- These services search the whole web, and some return the text of a page or remove repeats. Pull here gets 48 hours of news, and its text for free. So this shows the level of the prices, and is no offer for the same service. The $2 of Exa Monitors for 1,000 runs may include judging (D-007), which pull pays for separately here.

## What limits this result

- **Indexes larger than the slice hold copies** of its 9,677 pages and 200 monitors under other IDs. An exact search reads every row whatever it holds, and copies keep the share of pages that contain a word. 9,676 different pages took 5.8 ms, and half of them twice 5.8 ms (5.7 and 5.9 in the second run). For monitors the verifier tried this with random vectors: 383 ms for copies and 392 ms for different ones, at 100,000.
- Both are exact searches in numpy and Python. An approximate index or a search engine would be faster on both sides, by factors that were not measured.
- Adding pages or monitors to an index is not timed. Pull has the larger index to keep, so this favours pull.
- The index is full from the start, as in a service that has run for 48 hours. In the replays it fills up, which is why their searches took 3.7 to 4.4 ms on average. A full index is right for a steady service, and makes searches dearer than in the replays.
- A search skips 928 pages that the monitor has settled, the mean of the runs. With longer lists or shorter intervals it is more (3,800 at 15 minutes), and the search slower. Favours pull a little.
- **The garbage collector does not visit the indexes. This helps only push.** Otherwise a lookup took 73 to 75 ms at 10,000 monitors and 356 to 359 ms at 100,000, and searches did not change. A service in Python would have to do the same (one call), or push would need more compute at 6 hours too, at about 10,000 monitors.
- The vCPU price is an assumption, the same for both.
- The chart of [`lower_cut/e1.md`](lower_cut/e1.md) marks $0.00006 as measured in its panel for the whole feed as well. There it should be 13 times as much, which adds $0.03 to $113.

`percolate timing runs/ref2_stories` measures the times in 70 seconds. It needs the stored embeddings, and makes no API call.
