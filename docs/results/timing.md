# E2: what a search and a lookup cost when their indexes grow

Gated pull searches an index of pages, push looks up an index of monitors. `percolate sweep` needs the price of both. Until now the search was priced from an index of 9,677 pages, a tenth of the feed, and the lookup from the comparison of vectors alone. Here both were timed on the same machine, with one thread and the code of the replays.

## Result

**For an operator who runs the search index, neither path saves money.** The searches and lookups are at most about 0.1% of the total, because the judge is 97% of it. Which path needs less compute depends only on how often a monitor searches: with the code as it is, push needs less if pull searches more often than about every 10 hours. The reasons for push are then its delay and the news it finds ([`intervals.md`](intervals.md)).

**For a buyer of searches, the price list decides.** For 40 results, the lowest list price with a known rule is $5 per 1,000 searches, ten times the $0.50 assumed here. The assumption favours pull.

## Time by size of the index

Median of 5 rounds of 10 calls, on an i5-13400. A second run gave the same within 7%, and within 12% at 1,000 monitors.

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

- **Both grow in a straight line**, as exact searches do. With the 104,000 pages that the full feed brings in the look-back of 48 hours, a search takes about 56 ms. That is $0.00078 per 1,000 searches on the $0.05 per hour vCPU, 13 times the $0.00006 used before.
- **Most of a large lookup is not the search.** The runs return every monitor, so that none is lost (D-031), and build a result for each, though 1.6% of them pass the similarity cut. A lookup that drops the others first should come close to the last two columns. That is not built, so push is charged for the slow one, 2.7 us.

## From how many monitors push needs less compute

From `percolate sweep runs/news1000`, 48 hours. Both paths need the embeddings of the same pages.

| Pull every | Both pay for the embeddings | Only push pays for them |
|---|---|---|
| 15 minutes | 1 | 107 |
| 1 hour | 1 | 465 |
| 6 hours | 1 | 6,524 (extrapolated) |
| 1 day | never | never |

- The first column fits an operator who runs both on the same pages. The second fits one who has a search index already and adds push to it without reusing its vectors.
- **These numbers do not depend on the amount of news.** With more pages, a search reads more and push looks up more often, by the same factor.
- At 1 day the result hangs on the slow lookup. With the 0.77 us of the fast one, push would need less there too.
- The table assumes that pull reads the pages that push reads. At the full rate and with today's limits it cannot from 1 hour on. So these cells compare compute, not equal services.
- The total hardly moves. For 1,000 monitors and searches every 15 minutes both paths cost $113 at the full rate, and push saves 0.1%.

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

- [Serper](https://serper.dev) lists $0.30 to $1 per 1,000 credits in bundles. How many results a credit buys was not found, so it is the one service that may be near $0.50. Tavily and Perplexity return at most 20 results.
- **At $5 per 1,000 searches, hourly pull with today's limits costs $63 for the 200 monitors of `intervals.md`, against $20.7 for push**, and still misses 7 of the 86 pieces of news. At the assumed $0.50 it was $19.9.
- **Whether a longer list costs more depends on the service.** Where it does not, the 11% more for 86 results at $0.50 holds as it is. The list of 215 results, with which hourly pull finds all of the news, is over the limit of three of these services, and only Firecrawl states a price that covers it.
- Paging and extra results are computed from the stated rules. That each page of Brave is billed as a request is an inference. Large customers may pay less.
- These services search the whole web, and some return the text of a page or remove repeats. Pull here gets 48 hours of news, and its text for free. So this shows the level of the prices, and is no offer for the same service.

## What limits this result

- **Indexes larger than the slice hold copies** of its 9,677 pages and 200 monitors under other IDs. An exact search reads every row whatever it holds, and copies keep the share of pages that contain a word. 9,676 different pages took 5.8 ms, and half of them twice 5.8 ms (5.7 and 5.9 in the second run).
- Both are exact searches in numpy and Python. An approximate index or a search engine would be faster on both sides, by factors that were not measured.
- Adding pages or monitors to an index is not timed. Pull has the larger index to keep, so this favours pull.
- The index is full from the start, as in a service that has run for 48 hours. In the replays it fills up, which is why their searches took 3.7 to 4.4 ms on average.
- A search skips 928 pages that the monitor has settled, the mean of the runs. With longer lists it would be more.
- The garbage collector does not visit the test indexes, or a lookup takes up to three times as long at random. A service in Python would have to do the same.
- The vCPU price is an assumption, the same for both.

`percolate timing runs/ref2_stories` measures the times in 70 seconds. It needs the stored embeddings, and makes no API call.
