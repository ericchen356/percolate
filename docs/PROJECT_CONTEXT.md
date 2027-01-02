# Percolate — Full Project Context

> **Purpose of this document.** This is the full design of **Percolate**: the motivation, the case study (Exa Monitors), prior work, the system design with every trade-off, the evaluation plan, the demo plan and the milestones. Read it fully before you write code. When this document makes a design decision, follow it unless the user changes it. When something is still open, it is listed in §17 ("Open questions and risks").
>
> All facts about Exa come from Exa's public blog and docs as of **December 2026**. Re-check any live endpoint, price or number before you depend on it.

---

## Table of contents

1. Goal and working rules
2. Design pattern
3. Exa: the context that matters
4. The problem
5. The idea: Percolate
6. What Percolate is NOT
7. Prior work and how we position against it
8. Ideas we explored and rejected (do not re-propose these)
9. Requirements and back-of-the-envelope estimates
10. Architecture overview
11. Component design, decisions and trade-offs
12. Data model and interfaces
13. Repo layout and module specs
14. Data sources and feed adapters
15. The pull baseline (must be fair)
16. Evaluation plan
17. Open questions and risks
18. Demo plan
19. Milestones and scope levels
20. Scaling discussion (not for the MVP)
21. Summary
22. Engineering conventions
23. Learning resources
24. Glossary

---

## 1. Goal and working rules

- **Goal:** take an existing kind of system, add one mechanism that removes a real limit of it, and prove the result with an honest evaluation. It does not need to be a brand-new research idea.
- **Framing:** general terms, with Exa Monitors as the motivating case study.
- **When a design detail is unknown:** make a reasonable assumption, state it, keep it consistent, and give the reason.

---

## 2. Design pattern

1. Take a **known idea**: prospective search, also called pub/sub.
2. Find **one blocker**: scheduled monitors do work even when nothing changed.
3. Add **one mechanism** that removes it: reverse the index, and solve the hard parts (recall, dedup, economics).
4. Draw a clear **architecture diagram** and give **honest guarantees**.

---

## 3. Exa: the context that matters

Exa is a search engine for AI agents. It runs its own crawler and index (130B+ web pages, plus 211M businesses, 3.2M podcast episodes and 1.27B product listings, according to the Monitors v2 post). It returns results in forms that agents can use directly: page text, highlights and structured data.

### 3.1 Exa Monitors v2 (the product Percolate improves)
From the "Introducing Monitors v2" post (Oct 2026):
- A monitor = **a query + a schedule + a webhook**. It is "web search on a schedule". Exa delivers only what is new.
- **Each run has three stages:**
  1. **Retrieve:** a fast search across the full Exa index, with a time window matched to the cadence. It looks back **two schedule periods or two days, whichever is longer**. It takes **10 candidates on a first run and 40 once the monitor has history**.
  2. **Judge:** pages this monitor already saw are dropped. **At most 10** go on. Each must pass **four checks: relevance, source legitimacy, new information (compared with updates already sent), and event timing**.
  3. **Compose:** a short summary, or JSON that matches the user's `outputSchema`, with sources and a confidence for each field.
- Delivered by webhook. Metadata can route each update to the right user or workspace.
- **Price:** $2 per 1k runs, down from $15 (more than 7x cheaper).
- **Exa's own demo:** 6 monitors over a 6-hour time-lapse. The agent receives 8 updates with new results, and **18 runs have nothing new**. This is our key evidence of waste. Note that it is an illustration, not a production statistic.
- Use cases they name: prices and stock, news, competitors, people moves, settling prediction markets, portfolio intelligence, sales triggers, adverse media (compliance).
- Exa compares it with Google Alerts: Alerts sends email digests, while Monitors call your agent directly.

### 3.2 Websets monitors
- Websets (entity tables built from the web) have monitors too. **Today the API only supports `behavior.type = "search"`**, which finds new items. A legacy "refresh" behavior (re-fetch contents, re-run enrichments for existing rows) was **removed**. Existing rows are not updated automatically.

### 3.3 Other Exa systems worth knowing (for design inspiration)
- **Canon** (search pipeline orchestrator): a search request is a typed **DAG** of nodes. The runtime is **pull-based** (a node runs only when a later node needs it). It has automatic parallelism, **racing** of indexes with **cancellation** of the losers, **memoization** of shared nodes (diamond dependencies), durable retry from the failed node, a **full trace** of every invocation, and **totality** (every outcome must be handled). The post asks: "why did query x at date y fail to return URL z?" It also says a DAG cannot express loops or reactive event loops.
- **exa-d:** a declarative data system with "compute missing or invalid columns". Crawlers detect changes, reprocess pages and regenerate embeddings before queries arrive. Exa says they crawl and parse tens of billions of pages and refresh them often (every minute for some).
- **Latency tiers:** Exa Lite p50 ≈ 134 ms, Auto p50 ≈ 843 ms, Deep 4–12 s, plus Agent and Agent Ultra (multi-step research).
- **Highlights / Dynamic Highlights:** the most relevant tokens across all results, chosen in one forward pass. About 95% fewer tokens than full page text. Generally available as the default since Dec 16, 2026.
- **Exa Decisions** (with TypeSafe AI's "Jev" model): typed answers with calibrated probabilities (yes/no, choice, score) over the search results. Workflows branch on the probabilities.
- **Snapshot:** search the web as it was on a past date.
- **Vector DB:** Matryoshka embeddings + binary quantization, float query against binary docs with lookup tables, IVF-style clustering with filters.
- **ATLAS benchmark:** wide search tasks. No agent under $1 per task gets row F1 above 0.5. Even strong agents miss about a third of the golden entities.
- **Exa 3.0:** the index "grows around what our customers search for", which supports the stretch idea in §19 where monitors guide crawl priority.

---

## 4. The problem

**Scheduled (pull) monitors waste work and add delay.**

1. **Cost grows with monitors × frequency, not with how much the web changes.** Each monitor runs a full search every interval, even when nothing relevant happened. Most runs find nothing (Exa's demo: 18 of 26).
2. **Latency is bounded by the schedule.** An hourly monitor can be up to 60 minutes late.
3. **Duplicate judging.** Many monitors watch the same story, and each judges every article about it separately.
4. **Staggering does not fix it.** Spreading runs over the hour smooths load spikes, but the number of runs, the share of empty runs and the latency stay the same.

As agents create monitors at large scale (cheap at $2 per 1k runs), $M \cdot T/\Delta$ grows fast and the waste grows with it.

**Important clarification:** the monitor never discovers changes on the web, today or in Percolate. **The crawler discovers changes** (it re-fetches pages, compares hashes, stores new versions, re-embeds). A monitor only decides whether a change matters to **one** customer. Pull and push are both bounded by crawl freshness.

---

## 5. The idea: Percolate

### 5.1 Reversing the index
- **A normal index** maps words or embeddings to **documents**. Each new **query** searches the documents. This suits new queries over documents that stay.
- **Monitors are the opposite:** the queries stay for weeks, and documents keep arriving.
- **Percolate stores the standing queries in an index.** Each new or changed **page** becomes the "query": *which monitors is this page relevant to?*
- Analogy: a librarian keeps a list of every patron's interests. When a new book arrives, the librarian checks the list and phones only the patrons who care, so nobody has to phone the library every hour.

### 5.2 The push flow
```
1. CRAWLER     re-fetches a page, compares hashes → changed
               → stores the new version, computes the diff (new text only)
2. REVERSED    embed the diff → look up the nearest monitor queries
   INDEX       → candidates: monitors A and D (of 100,000)
3. MONITOR     for each candidate, run the 4 checks on the diff:
   CHECKS      relevant? legitimate source? new information (not already sent)? recent?
               → A passes, D fails (D already sent this story)
4. WEBHOOK     send the alert to monitor A's customer agent
```
The monitor does **not** change the site or the index. It only decides **whether to notify**. The customer's agent decides what to do with the alert.

### 5.3 Crawler compared with monitor
| | Crawler | Monitor |
|---|---|---|
| What it is | The system that fetches pages and stores copies | A standing query + webhook created by a customer |
| How many | One for the whole web | Many, one per topic a customer watches |
| Its question | "Did this page change?" | "Does this change matter to my customer?" |
| Output | New or updated pages in the index | An alert to the customer's agent |

### 5.4 Name and framing
- **Name:** **Percolate** (repo `percolate`). The name comes from the Elasticsearch percolator, the classic "store the queries, run the documents through them" design: each change percolates through the standing monitors. The name says the lineage openly. Percolate is the **semantic** version (embeddings, calibrated thresholds, story dedup, an LLM judge), which the keyword percolator cannot do. If asked "isn't this the ES percolator?", the answer is: same inversion of roles, but semantic matching at 100k topics, novelty and dedup, and a measured cost crossover against scheduled pull.
- **README nickname:** "The Librarian".
- **Tagline:** *"Percolate: monitors that wait for the web, not the clock."*
- **General framing:** "push-based semantic monitoring for agents". It works with any document stream and any embedding model. Exa Monitors is the case study.

### 5.5 The cost model
$$C_{\text{pull}} \approx M \cdot \frac{T}{\Delta} \cdot c_{\text{search}} \qquad C_{\text{push}} \approx D \cdot c_{\text{lookup}} + H \cdot c_{\text{judge}}$$
- $M$ = monitors, $T/\Delta$ = runs per monitor (time ÷ interval), $D$ = crawled changes, $H$ = candidate (page, monitor) pairs that reach the judge.
- Pull latency ≤ $\Delta$. Push latency ≈ crawl delay + pipeline time.
- Push costs something for **every** change, even with no match, so push wins only when $M \cdot T/\Delta$ is large compared with $D$. **Finding this crossover is a core result.**

---

## 6. What Percolate is NOT

### 6.1 Not a change-detection webhook
| | Change webhook (Visualping, changedetection.io) | Scheduled monitor (today) | **Percolate** |
|---|---|---|---|
| Watches | A URL you name | A topic | A topic |
| Needs the URL in advance? | Yes | No | No |
| Trigger | That page's bytes change | A timer | Any crawled change **near the topic** |
| Understands meaning? | No | Yes | Yes |
| Filters noise (typos, ads, repeats)? | No | Yes | Yes |
| Scales to 100k topics × millions of changes? | It does not try to | Yes, with many empty runs | Yes, and work follows the changes |

Percolate is a **semantic router** between a firehose of changes and many topic subscriptions. Without it, routing would need $D \times M$ checks (for example $10^6 \times 10^5 = 10^{11}$ per hour). With it, each change needs one nearest-neighbor lookup, and the judge runs only on $H \ll D \times M$ pairs. "Webhook" only describes the final delivery, which both pull and push use.

### 6.2 Not any of these (do not build them)
| Do not build | Use instead |
|---|---|
| A crawler | Replay of CC-NEWS + Wikipedia edits, plus small live feed adapters |
| A search engine | `bm25s` + FAISS for the pull baseline |
| A vector database | FAISS (or hnswlib) |
| A CPU/GPU scheduler | Batched embedding with sentence-transformers. The only "scheduler" is the **simulated cron** in the pull baseline (~30 lines). |
| A distributed system, Kubernetes or Kafka | One machine, one Python process, `asyncio` queues |
| Your own LLM | A cheap LLM API for the judge |

It is **not a full-stack app**. About 10% is the dashboard. The rest is a streaming matching engine (~40%), streaming state (~20%) and the experiment (~30%).

---

## 7. Prior work and how we position against it

| Work | What it did | How Percolate differs |
|---|---|---|
| **Prospective search** (Irmak and Suel, USENIX 2006, "Efficient query subscription processing for prospective search engines") | Builds an inverted index over **keyword** subscriptions. Each new document queries it. Matches thousands of documents per second against millions of subscriptions. | Semantic (embeddings + cross-encoder + LLM judge), not keyword. Adds novelty against already-sent information and story dedup. |
| **Elasticsearch percolator** | Stores queries and matches incoming documents against them (keyword or structured) | Same difference |
| **Neural Router** (May 2026, arXiv 2605.25701) | LLM as the semantic-matching engine of a content-based pub/sub broker. Clusters and compresses subscriptions. | Not web-scale agent monitors. No per-monitor novelty state, no story dedup across monitors, no measured crossover against scheduled search. |
| **Governance-aware vector subscriptions** (Mar 2026, arXiv 2603.20833) | Semantic subscriptions with policy predicates for multi-agent systems | Focus is access control, not cost, latency or recall |
| Google Alerts / Exa Monitors v2 | Scheduled pull, digest-style or webhook | Percolate flips the trigger to push |

**Honest position:** the core idea (reverse the index) is old. **The contributions are:**
1. **The crossover:** measuring when push beats pull, as a function of monitors, schedule and crawl volume.
2. **Recall parity:** push must decide per page with an **absolute threshold** (no ranking against other pages). Calibration and a cascade are needed to reach ≥ 95% of pull's recall. **This is the hardest and most interesting part.**
3. **Streaming story dedup + novelty:** one story is judged once and fanned out. Only new facts alert.
4. **A hybrid router:** aggregate or negative monitors stay on pull.

**Why companies build pull first**:
1. Pull is simple: a saved search + a timer, reusing the existing search API.
2. **Pull has better recall per run:** it uses the full search stack (query enrichment, hybrid retrieval, rerankers) and ranks pages **against each other**. Push must decide **one page at a time**, and a bad threshold fails silently.
3. Some monitors need many pages at once (counts, aggregates).
4. The economics only recently favor push (many agent-created monitors, cheap runs).
5. Streaming state (dedup, novelty) is harder than per-run state.

We do not know Exa's internals. They may already do part of this. Their public posts only describe scheduled runs.

---

## 8. Ideas we explored and rejected (do not re-propose these)

| Idea | Why rejected |
|---|---|
| **Incremental Websets** (lineage per cell, recompute only cells whose source span changed, like Excel or IVM) | Interesting, but less of an infra fit. Exa's Websets only append rows today. Kept as a possible future extension. |
| **Engine-side speculative search with lossless partial hits** (reuse URL-level work for near-miss queries) | Taken by **SWAN** (Dec 2026, "Speculate Wide, Answer Narrow"): a wider tool result can serve a narrower call exactly. |
| **Speculative search tiers** (Lite as draft, Auto/Deep as verifier, with rollback) | A crowded area (SpecHop, AOSpec, many others). Kept as a backup. |
| **M1: counterfactual "rerunnable user" labels** for rankers or highlights | Training retrievers from agent trajectories already exists (Agentic-R, NIE, "Learning to Retrieve from Agent Trajectories"). Only the replay-intervention angle was new, and that is thin. |
| **M2: index-time compute allocation** (embed popular pages deeper) | Adaptive-compute retrieval is active (elastic encoders from Jimmy Lin's group at Waterloo). Needs more compute. |
| **Completeness estimation** (capture-recapture for find-all tasks) | Chao1/ACE for web entities already exists (arXiv 2602.24262). |
| **Corpus-size extrapolation with extreme-value theory** | Taken by "Web Scale on a Budget: Tail-Aware Retrieval Evaluation" (Oct 2026) |
| **RL search-tool caching** | Taken by TVCache and CacheRL |
| **Embedding-model migration, memory drift/provenance, prompt-injection firewall, set-level retrieval, temporal retrieval, forecasting RL with snapshots, quantization-aware training** | All crowded in 2026 |
| **G1: automatic why-not debugger for search DAGs (Canon)** | A strong alternative (fault-injection evaluation). Not chosen, but could be a second project. |
| **G2: learned per-query plan selection** | Crowded (Adaptive Re-Ranking SIGIR'26, Mixpeek) |

---

## 9. Requirements and back-of-the-envelope estimates

### Functional
1. Create, update and delete monitors: natural-language query + webhook URL (+ optional schedule for pull-routed monitors).
2. For each crawled change, alert every monitor for which the change is relevant, legitimate, actually new and recent.
3. Never send the same story twice to one monitor (unless it adds new facts).

### Non-functional
- **Latency:** alert within ~1 minute of the event entering the pipeline.
- **Recall:** ≥ 95% of the pull baseline's recall (on pooled ground truth).
- **Cost:** much cheaper than pull at large $M \cdot T/\Delta$. Find the crossover.
- **Reliability:** no lost alerts, no duplicate alerts (at-least-once + idempotency).

### Estimates (production thought experiment)
| Quantity | Assumption | Result |
|---|---|---|
| Changes $D$ | 1M/hour | ≈ 280/s |
| Monitors $M$ | 100k | — |
| Monitor index | 384-d float32 ≈ 1.5 KB each | 150 MB (fits in RAM) |
| Binary-quantized | 48 B each | ≈ 5 MB |
| With 5 vectors per monitor | — | ≈ 750 MB float or 25 MB binary |
| Lookup | ~1 ms | 280/s is easy on one core |
| Embedding | small model batched on 1 GPU: ~1–2k passages/s | 1 GPU is enough |
| Judge calls if 3 candidates/change | — | 840/s, **far too many** |

**Key insight:** matching is cheap, and **the LLM judge is the cost**. The design must bring candidates down to about **0.05–0.1 per change** through the cascade and story dedup. Most changes should match no monitor at all.

---

## 10. Architecture overview

Rows of the diagram (`docs/percolate-architecture.png`, generated by `scripts/make_diagram.py`):

- **stream:** crawler (new + edited pages) → diff (new text only · version hash). The top-right "monitor's agent" box receives alerts.
- **match:** embed (once per page, not per monitor) → monitor index (page → nearest standing queries) → cascade (cross-encoder · calibrated cut) → router (push or pull, per monitor).
- **judge** (dashed group, "once per story, fanned out to every matching monitor"):
  - push row: story cluster (near-copies + embeddings) → monitor state (already sent? per monitor) → LLM judge (relevant · legit · new · recent) → fan out (one verdict → N monitors)
  - pull row: scheduled search fallback (aggregate monitors · same judge)
- **deliver:** alert (story · sources · confidence) → webhook (only on real change, ~1 min after crawl) → back to the monitor's agent. Cost, latency and recall go into a ledger.

```
ingest → diff/filter → embed → monitor index → cascade → router → story dedup → state check → judge → fan-out → deliver
                                                           └→ (aggregate/negative/broad monitors) → pull path → same judge
```

---

## 11. Component design, decisions and trade-offs

### 11.1 Ingestion and the event model
- Each feed adapter emits `{event_id, url, source, time_seen, old_hash, new_hash, new_text, title}` with `event_id = hash(url + new_hash)`.
- **Decision: at-least-once delivery + idempotency.** Duplicate events get the same `event_id` and are dropped.
  - Exactly-once: clean, but very hard. At-most-once: can lose events. **Chosen: at-least-once + idempotency.** Every stage must tolerate repeats.
- **Decision:** use push sources where possible (Wikipedia SSE, GitHub webhooks). Use cheap polling with `ETag` / `If-Modified-Since` for RSS.

### 11.2 Diff and change filtering
- Remove boilerplate (nav, ads, footer) with `trafilatura`. Split into paragraph blocks and hash each block. New text = blocks with new hashes. If nothing meaningful is new, stop.
- **Trade-off: sensitivity against noise.** Too sensitive means timestamps and ads become events (judge cost). Too coarse means a one-sentence real update is missed.
- **Decision:** paragraph-level hashing. The page hash covers the title and the text, so a headline-only change counts (D-021). Ignore blocks under ~20 words that look like dates, counters or bylines.

### 11.3 What to embed
| Option | Recall | Cost |
|---|---|---|
| Whole page, one vector | Poor on long pages | Lowest |
| Every chunk | Best | Many lookups |
| **Title + lead + changed chunks, at most 3 vectors (chosen)** | Good | Bounded |
- For a new page, title + lead carry the topic. For an edit, only the changed chunks matter.

### 11.4 The monitor index
- **The asymmetry problem:** monitors are short, pages are long.
- **Decision 1:** an asymmetric embedding model with "query:" / "passage:" prefixes (E5 or BGE style, small, 384-d). Example: `intfloat/e5-small-v2` or `BAAI/bge-small-en-v1.5`. Check the current best small model at build time.
- **Decision 2: monitor expansion.** At creation, an LLM writes 3–5 example headlines the monitor should match (HyDE style). Index the query + the examples. A page needs to be near **any** of a monitor's vectors (max over vectors). This gives much better recall for a 5x index size, which is still small.
- **Decision 3: exact first, approximate later.** Flat (exact, numpy on normalized vectors, D-022) for the MVP, because correctness comes first and a few ms at 500k vectors is fine. Move to HNSW above ~1M vectors. (IVF + quantization is for billions, which is Exa's document index, not ours.)
- **Updates:** adds are supported. Deletes use tombstones (skip in results) with a periodic rebuild.

### 11.5 The cascade and thresholds
```
stage 1: ANN with a loose cosine threshold, top 500 at most (D-031)   (cheap, high recall)
stage 2: cross-encoder on (page, query) and (page, nearest example), higher score counts (D-027)
stage 3: LLM judge                                      (expensive, final)
```
- **Decision: calibrate scores into probabilities.** Fit isotonic regression on pooled labels (§16), so the cross-encoder score becomes $\hat{p}(\text{relevant})$. One rule everywhere: judge if $\hat{p} > \tau$.
- **Set $\tau$ from the recall target:** pick the **highest** $\tau$ that keeps recall ≥ 95% of what a much looser gate finds (D-034; first: of ungated pull). Higher $\tau$ means fewer judge calls but lower recall.
- Example cross-encoder: `cross-encoder/ms-marco-MiniLM-L-6-v2`. Check current options at build time.
- Optional later: per-monitor threshold adaptation from feedback (start with one global calibrated $\tau$).

### 11.6 The router (push or pull, per monitor)
- These stay on **scheduled pull**:
  - **aggregates:** "How many US colleges announced closure this year?"
  - **negatives / absence:** "Tell me if there is no news about X for a week."
  - **very broad topics:** "Any AI news" (would match too many pages)
- **Decision:** an LLM labels the monitor type at creation (`push | aggregate | negative | broad`). Non-push types use the pull path. Pro: correct for all types. Con: two code paths.
- About 5% of generated monitors should be aggregate/negative/broad, to test the router.

### 11.7 Story deduplication
- **Problem:** one event produces many articles. Without dedup, you judge it many times and may alert many times.
- **Decision: two tiers.**
  1. **Shared three-word sequences** for near-copies (republished wire stories), compared exactly through an inverted index (D-035). MinHash + LSH is the approximate version for a larger scale.
  2. **Embedding clustering** within a **48-hour window** for the same event in different words (online assignment: join the story of the nearest earlier page if similarity > threshold, otherwise start a new story).
- **Trade-off:** over-merge (different events joined, so a real alert is missed) against under-merge (duplicate judging and alerts).
- **Decision:** a strict merge threshold + a **novelty check**. A later article in an existing story alerts a monitor only if it adds facts not in the facts digest already sent to that monitor (for example "Nvidia responds" after "Nvidia downgraded").

### 11.8 Per-monitor state
- SQLite for the MVP (Postgres in production).
- `sent(monitor_id, story_id, facts_digest, sent_at)` with a **30-day TTL**.
- **Trade-off:** memory against accuracy. Storing every fact is precise but grows forever. A short facts digest + TTL is the chosen option. The risk (a story resurfacing after 30 days alerts again) is acceptable.

### 11.9 The judge
- A small, cheap LLM with **structured JSON output**:
```json
{"relevant": true, "legitimate": true, "new_info": true, "timely": true,
 "confidence": 0.86, "facts": ["Passage Research cut NVDA target to $200 from $244"], "reason": "..."}
```
- **Cache** by the whole request: model, prompt, settings and full input (D-020). The input includes the article text and the facts already sent, so a new article in an old story is judged again (D-010).
- **Skip near-copies:** if the article is a near-copy of one already judged for the same (story, monitor), do not call the judge (D-011).
- **One monitor per call**, so a verdict never depends on which other monitors share the call (D-011).
- **Escalate:** if `confidence` is between e.g. 0.4 and 0.7, re-judge with a larger model.
- **Trade-off:** cost against accuracy. Small-first with escalation gives most of the accuracy at a fraction of the cost.
- The **same judge** (same prompt, same model) is used by the pull baseline. That is required for fairness.

### 11.10 Fan-out and delivery
- One judged story → many monitors via a delivery queue.
- **Idempotency key per alert:** `hash(monitor_id + story_id + facts_digest)`.
- **Retries** with exponential backoff, then a dead-letter queue after N failures.
- **Optional digests:** a monitor can choose "batch my alerts every 10 minutes".
- **Trade-off:** latency against efficiency (instant = many small requests, digest = fewer requests, more delay).
- In experiments, "delivery" = write to an alerts log. Real HTTP webhooks are only for the demo.

### 11.11 Observability and replay
- A **ledger** (JSONL) records every decision, like Canon's trace: `event_id → matched monitors + scores → cascade decision → story_id → judge verdict → alert`. This answers "why did monitor X miss page Y?"
- **Replay mode:** record events once, rerun the pipeline deterministically on a **simulated clock** (event time, not wall time). This gives reproducible experiments and a demo that does not depend on that day's news.

---

## 12. Data model and interfaces

```python
# Event (from adapters)
@dataclass(frozen=True)
class ChangeEvent:
    event_id: str        # sha256(url + new_hash)
    url: str
    source: str          # "ccnews" | "wikipedia" | "gdelt" | "rss" | "hn" | "testsite"
    time_seen: datetime  # event time (when the "crawler" saw it)
    published: datetime | None
    title: str
    new_text: str        # diff for edits, full main text for new pages
    old_hash: str | None
    new_hash: str
    is_update: bool

# Monitor
@dataclass
class Monitor:
    monitor_id: str
    query: str                   # natural-language topic
    examples: list[str]          # 3–5 LLM-written example headlines
    mtype: str                   # "push" | "aggregate" | "negative" | "broad"
    schedule: timedelta | None   # for pull-routed monitors and for the pull baseline
    webhook: str | None
    created_at: datetime

# Candidate after the cascade
@dataclass
class Candidate:
    event_id: str
    monitor_id: str
    ann_score: float
    ce_score: float
    p_relevant: float            # calibrated

# Story
@dataclass
class Story:
    story_id: str
    first_seen: datetime
    member_event_ids: list[str]
    centroid: np.ndarray
    summary: str

# Verdict
@dataclass
class Verdict:
    story_id: str
    monitor_id: str
    relevant: bool
    legitimate: bool
    new_info: bool
    timely: bool
    confidence: float
    facts: list[str]
    reason: str
    model: str

# Alert
@dataclass
class Alert:
    alert_id: str                # sha256(monitor_id + story_id + facts_digest)
    monitor_id: str
    story_id: str
    path: str                    # "push" | "pull"
    event_time: datetime         # when the triggering event entered
    alert_time: datetime         # simulated time of the alert
    sources: list[str]
    summary: str
```

SQLite tables: `monitors`, `monitor_vectors` (or keep vectors in FAISS with an id map), `stories`, `story_members`, `sent`, `judge_cache`, `alerts`, `ledger` (or JSONL).

---

## 13. Repo layout and module specs

```
percolate/
  CLAUDE.md
  README.md
  pyproject.toml                 # uv-managed, Python 3.11+
  configs/
    default.yaml                 # thresholds, model names, windows, paths
  docs/
    PROJECT_CONTEXT.md           # this file
    percolate-architecture.png
    percolate-architecture.svg
  scripts/
    make_diagram.py              # regenerates the architecture diagram
  src/percolate/
    decide.py                    # shared back half: near-copy skip → sent facts → judge → alert
    gate.py                      # shared cross-encoder + calibration + tau
    runner.py                    # builds the stages and replays each path
    stream/
      ingest.py                  # shared front half: diff → embed → story
      replay.py                  # read CC-NEWS (+ Wikipedia revisions) → time-ordered ChangeEvents; record/replay
      diff.py                    # boilerplate removal, block hashing, new text only
      adapters/
        wikipedia_sse.py         # live Wikipedia recentchange stream + revision diff fetch
        gdelt.py                 # GDELT article list (minute files / 15-min RSS) → fetch + extract
        rss.py                   # RSS/Atom poller with ETag / If-Modified-Since
        hn.py                    # Hacker News API
        testsite.py              # watch our own GitHub Pages site (webhook or 2 s poll)
    monitors/
      generate.py                # LLM → monitors.jsonl (10k), with examples + type labels
      state.py                   # SQLite: sent facts, TTL
    push/
      embed.py                   # batched sentence-transformers, query/passage prefixes
      monitor_index.py           # FAISS index over monitor vectors, id map, tombstones
      rerank.py                  # cross-encoder stage
      calibrate.py               # isotonic regression: score → p(relevant); tau selection
      stories.py                 # near-copies + online embedding clustering
      router.py                  # monitor type → push or pull
      pipeline.py                # asyncio stages: event → diff → embed → match → cascade → story → state → judge → alert
    judge/
      judge.py                   # 4 checks, structured output, cache, batching, escalation
    pull/
      doc_index.py               # bm25s + FAISS over the stream, with time filters, RRF fusion
      cron.py                    # simulated schedule: each monitor runs every interval
    eval/
      pool.py                    # pooled ground truth for ~200 sampled monitors
      metrics.py                 # recall, precision, latency, duplicate alerts
      cost_model.py              # count operations → cost
      sweep.py                   # crossover: monitors 1k–100k × interval (15 min – 1 day)
      report.py                  # charts + tables for the README
    ledger.py                    # JSONL decision log
    config.py
  dashboard/                     # Next.js: live stream, Push vs Pull columns, counters, countdown
  tests/
```

### Module contracts (inputs → outputs)
| Module | Input | Output |
|---|---|---|
| `stream/replay` | CC-NEWS + Wikipedia files | time-ordered `ChangeEvent`s |
| `stream/diff` | old + new page versions | new text only (or `None` if nothing meaningful) |
| `push/embed` | texts | normalized vectors (batched) |
| `push/monitor_index` | a page vector | top-$k$ `(monitor_id, score)` (max over each monitor's vectors) |
| `push/rerank` + `calibrate` | (page, monitor) pairs | `Candidate`s with `p_relevant` |
| `push/stories` | events | `story_id` (+ whether it adds new facts) |
| `push/router` | a monitor | "push" or "pull" |
| `judge/judge` | (story, monitor, sent facts) | `Verdict` |
| `pull/cron` + `doc_index` | the simulated clock + monitors | scheduled searches → candidates → same judge |
| `eval/*` | alerts from both paths + ledger | tables and charts |

Libraries: `sentence-transformers`, `faiss-cpu`, `bm25s`, `trafilatura`, `httpx`, `sseclient`-style SSE client (or `httpx-sse`), `scikit-learn` (isotonic), `numpy`, `pandas`, `pydantic`, `sqlite3`, `asyncio`, one LLM SDK, `matplotlib`/`plotly` for charts, Next.js for the dashboard.

Size target: about 3–4k lines of Python, plus a small dashboard.

---

## 14. Data sources and feed adapters

| Source | Gives | How | Delay |
|---|---|---|---|
| **CC-NEWS** (Common Crawl News) | Full news article text with crawl timestamps | Offline files. **Main replay corpus:** ~2 weeks, 0.5–1M articles. | n/a (replay) |
| **Wikipedia EventStreams** | Every edit live, with revision IDs | SSE stream (`stream.wikimedia.org`, `recentchange`). Fetch the diff with the MediaWiki API using the old and new revision IDs. Requires a descriptive User-Agent. **Verify the current endpoint at build time.** | Seconds |
| **Wikipedia revision history** | Real edits with diffs, offline | For the replay corpus's "updated pages" | n/a |
| **GDELT** | URLs of new articles worldwide | The GDELT article list gives a JSON-NL file each minute and an RSS feed with a rolling 15-minute window. Fetch each URL and extract text. | ~15–30 min behind publication |
| **RSS/Atom** of chosen sites | New posts and changes | Poll every minute with `ETag` / `If-Modified-Since` | ~1 min |
| **Hacker News API** | New stories, live | Public Firebase API | Seconds |
| **Our own test site** (GitHub Pages, fake company "Acme AI") | Changes we make on stage | GitHub webhook on push, or a 2-second poll | Seconds |

Architecture of the adapters:
```
[testsite] [Wikipedia SSE] [GDELT] [RSS poller] [HN]
      \          |            |          |       /
       └── adapters: fetch → extract text → hash → diff ──┘
                               │
                       event queue (asyncio)
                               │
               Percolate pipeline (push) ──► dashboard
                               │
               pull baseline (same events, scheduled)
```
Each adapter is ~100 lines. The pipeline does not care which source an event came from.

**Rules:** a clear User-Agent, follow robots.txt, a per-domain rate limit.

**Optional Exa touches:**
- Fetch clean page text through Exa's `/contents` endpoint instead of our own extractor.
- Create a few **real Exa Monitors** on the same topics, as a live pull baseline, and compare alert times on the same real stories.

---

## 15. The pull baseline (must be fair)

Pull must get every advantage, or the results are not credible:
- The same event corpus, indexed as it arrives (a document is searchable from its `time_seen`).
- Hybrid search: BM25 (`bm25s`) + dense (same embedder, exact search in numpy, D-022) + RRF fusion. BM25 also searches the example headlines. A search skips pages that the monitor has already settled, and near-copies do not use the cap (D-024).
- Exa-like run logic: look back **max(2 schedule periods, 2 days)**, take **10 candidates on the first run and 40 later**, drop already-seen pages, at most 10 to the judge.
- The **same judge**, the same story dedup and the same sent-state.
- **The only differences between the paths:** the trigger (timer or change) and the candidate step (search or reversed index).
- **Two variants (D-013):** `pull` as described above, and `pull_gated`, which adds push's similarity cut, cross-encoder and tau before the judge. The headline cost and crossover use `pull_gated`. Both search with the monitor's example headlines, and the cap of 10 applies after the gate (D-018). On large slices ungated `pull` runs for a sample of monitors, as a recall reference only (D-029). Since D-034, push with a looser gate is the reference there. The cost of ungated `pull` is quoted only from a replay on all monitors of a comparison (D-037).
- **What is charged (D-025):** all work on a change inside the window, also when it happens in a later run. Only searches after the window are free.

---

## 16. Evaluation plan

### 16.1 Ground truth by pooling (TREC style)
1. Sample ~200 monitors (stratified by topic type and expected frequency).
2. Pool candidates from: push (all stages, loose), pull (all runs), and a wide BM25 + dense search (top 500 per monitor over the window).
3. Label every pooled (story/page, monitor) pair with a **strong** LLM judge (and spot-check ~200 by hand).
4. Treat the labeled pool as approximate ground truth. State this limit in the write-up.
5. Split the labels by monitor. Tune calibration and $\tau$ on the dev monitors, and report recall and precision on the held-out monitors only (D-009). $\tau$ keeps 95% of ungated pull's dev recall, counted after the judge (D-027). On the news slice it keeps 95% of what push finds with a much looser gate, and recall is scored on fresh monitors against such a pool (D-033, D-034). That pool leaves out the BM25 and dense candidates of step 2, so recall is an upper estimate.

Cost estimate: ~100k pair labels with a cheap strong model, well under $100.

### 16.2 Metrics
- **Cost:** count operations (searches, lookups, embeddings, cross-encoder calls, judge calls) and price them with `cost_model.py`, using the unit prices in `configs/default.yaml` (D-007). Do not pay real Exa prices. A monitor lookup is priced per vector compared, and pull's index upkeep is shown as a second line (D-026). On a thinned slice, show the cost at the full change rate too (D-030).
- **Latency:** report two numbers separately:
  - **source delay:** publication → event enters the pipeline (not our system; GDELT alone is 15–30 min);
  - **pipeline latency:** event enters → alert (our system; push ≈ seconds, pull ≈ up to one interval). It is simulated event time plus measured stage durations, without queueing (D-008) or rate-limit waits (D-023).
- **Recall and precision** against the pool, for push, pull and their union.
- **Duplicate alerts** per story per monitor.
- **Judge calls per change** (target 0.05–0.1).

### 16.3 Experiments
| # | Experiment | Output |
|---|---|---|
| E1 | Push vs pull at 2k–10k monitors, hourly | Cost, latency and recall table (**the first chart to get**) |
| E2 | Crossover sweep: monitors 1k → 100k × interval 15 min / 1 h / 6 h / 1 day × pull search price | Cost curves, crossover marked per search price, break-even search price |
| E3 | Threshold sweep: $\tau$ against recall and judge calls | Recall–cost curve; chosen $\tau$ |
| E4 | Ablations: no monitor expansion; no cross-encoder; no calibration; no story dedup | What each part contributes |
| E5 | Story dedup: judge calls and duplicate alerts with and without it | Savings ("1 story, 23 sources, judged once") |
| E6 | Router: aggregate/negative monitors on push compared with pull | Why the hybrid is needed |
| E7 (optional) | Throughput: pages/s at 1k → 1M monitors (flat compared with HNSW, float compared with binary) | Scaling behavior |

### 16.4 Success criteria
- Push is clearly cheaper above the crossover, with the crossover clearly shown.
- Push pipeline latency ≈ seconds, against pull ≈ up to one interval.
- Push recall ≥ 95% on pooled ground truth (of pull's recall, or of the pool of D-034).
- Duplicate alerts ≈ 0 with dedup.

---

## 17. Open questions and risks

1. **Recall with absolute thresholds** is the biggest risk. Mitigations: monitor expansion, a cross-encoder stage, calibration, a loose stage-1 threshold.
2. **Monitor expansion quality:** bad example headlines can hurt precision. Measure it with ablation E4.
3. **Judge reliability:** LLM judges can be inconsistent. Mitigations: fixed prompts, structured output, a disk cache for repeatability (D-014), spot-checks against hand labels.
4. **Ground-truth bias:** pooling only finds what some system found. State the limit. Add the wide search to the pool to reduce it.
5. **GDELT text fetching:** some sites block or paywall. Use CC-NEWS for the main experiments and GDELT only for the live demo.
6. **Event-time correctness:** use the simulated clock for both paths. Never mix wall time into the metrics.
7. **Monitor generation realism:** generated monitors may be easier or harder than real ones. Use Exa's published examples as style seeds.
8. **Unknown:** whether Exa already does something like this internally. Present the project as a design and a measured trade-off.

---

## 18. Demo plan

### Scene 1: "Change a page, watch it fire" (~30 s) — the main moment
Designed so it does **not** look like a change webhook:
1. Show a monitor: *"Acme AI raises funding."* **The monitor never names a URL.**
2. Edit a page on our fake "Acme AI" GitHub Pages site that the monitor has never heard of: *"Acme closes a $20M round led by Sequoia"* (a **paraphrase**, no word "funding").
3. Dashboard, two columns:
   - **Push:** change detected → matched 1 of 10,000 monitors (**9,999 skipped**) → judge passed → **alert in ~2 s**.
   - **Pull:** "next run in 54:12", counting down.
4. **Typo fix** → change detected, no new information → **no alert**.
5. Post the same news on a second test page → **one alert only** ("1 story, 2 sources").

Honest note to say aloud: Exa's crawler would produce the change event. In the demo, a small watcher plays the crawler for our own site. Everything after the change event is the real system.

### Scene 2: "The live web" (~1 min)
Wikipedia + GDELT + RSS + HN feeds into thousands of monitors. Show the incoming ticker, alerts on real events, and live counters: pages/s, judge calls, **scheduled searches avoided**, stories merged.

### Scene 3: "The numbers"
E1/E2 charts: cost against monitors with the crossover marked, latency, recall compared with pull.

### Demo safety
- **Replay mode** with a recorded 10 minutes of events, using the same dashboard, so the demo never depends on that day's news.
- Record a **GIF** of Scenes 1–2 for the README.

Demo pieces: adapters (~400 lines), event queue + record/replay (~150 lines), a Next.js dashboard (Push and Pull columns, ticker, counters, countdown), and the fake test site (minutes).

---

## 19. Milestones and scope levels

| Level | Contents | Time |
|---|---|---|
| **MVP** | CC-NEWS replay, 2k monitors, push path without story dedup, pull baseline, cost and latency comparison (E1), small recall check | ~2 weeks |
| **Full** | + Wikipedia diffs, story dedup, pooled ground truth, crossover curves (E2–E6), router, dashboard | ~4 weeks |
| **Stretch** | + Rust matcher hot path (binary vectors, SIMD), throughput (E7), crawl-priority feedback from monitors, live comparison with real Exa Monitors | +1–2 weeks |

**Build order (full scope):**
1. **Week 1:** replay harness with simulated clock (`stream/replay`, `diff`), monitor generator, pull baseline (`doc_index`, `cron`), judge with cache.
2. **Week 2:** push path (`embed`, `monitor_index`, `rerank`, `state`, `pipeline`). **First push-vs-pull cost and latency chart (E1).**
3. **Week 3:** diffs for updated pages, story dedup, calibration and $\tau$ selection, router, pooled ground truth, sweeps (E2–E6).
4. **Week 4:** live adapters, dashboard, demo scenes, README ( the question, the mechanism, the guarantees, the results, the limits), GIF.

**Stretch ideas:**
- **Monitors guide the crawler:** if 500 monitors watch Nvidia, recrawl Nvidia's investor-relations page and top financial sites more often. Monitor interest becomes a crawl-priority signal. (This fits Exa's "index grows around what customers search for".)
- A Rust matcher with binary-quantized monitor vectors and SIMD Hamming/dot products (like Exa's vector DB post).
- Micro-batching of embeddings and judge calls; backpressure under bursts.

---

## 20. Scaling discussion (not for the MVP)

| Question | Answer |
|---|---|
| The monitor index outgrows one machine | **Shard by monitor ID** first: every event searches all shards, then results merge. Even load, simple rebalancing. Alternative: shard by embedding cluster (each event searches the nearest few shards, less work, but hot topics overload a shard and rebalancing is hard). |
| Too many changes per second | Partition the change stream (Kafka style) **by URL hash**, so all versions of one page go to one worker in order (keeps diffs correct). Stateless matching workers. |
| A hot story matches 50k monitors | Judge once per (story, monitor batch), fan out asynchronously, batch webhooks |
| A webhook endpoint is down | Retry queue, exponential backoff, idempotency key, dead-letter queue |
| A worker crashes | State lives in the database. Restart from the stream offset. Idempotency keys prevent double alerts. |
| A burst overloads the judge | Queue the events, degrade gracefully (raise $\tau$ for a short time, delay digests), never drop events |

Mapping to Exa: the change feed would come from exa-d's "page changed → recompute derived columns" event. Percolate adds one step to that event.

---

## 21. Summary

- **One sentence:** "Scheduled monitors are repeated searches, so cost grows with monitors × frequency and most runs find nothing. Percolate reverses the index: each crawled change looks up the monitors it matters to, so work follows the web's changes, and alerts arrive in seconds instead of at the next run."
- **Not a webhook:** a webhook watches a URL you name. A monitor watches a topic on any page.
- **The hard part:** recall with per-page absolute thresholds, plus streaming story dedup with novelty.

---

## 22. Engineering conventions

- Python 3.11+, managed with `uv`. Type hints everywhere. `pydantic` or `dataclasses` for the models in §12.
- `pytest` for tests. **No network in unit tests.** Use recorded fixtures (small JSONL slices of events).
- Deterministic: fixed seeds, cached judge calls (D-014), a **simulated clock** for all experiment time.
- All thresholds, model names, windows and paths live in `configs/default.yaml`.
- The ledger is JSONL, one line per decision, with `event_id` / `story_id` / `monitor_id` keys.
- Cache every LLM call on disk, keyed by a hash of the whole request (D-020).
- Keep the MVP on one machine. **Do not add Kafka, Kubernetes, Redis or a vector DB server** unless the user asks.
- When a design choice is open, pick one, write it in `docs/DECISIONS.md` with a one-line reason, and keep it consistent.
- Prefer small, testable modules matching §13. Each stage should run on its own (CLI entry points) and inside the async pipeline.

---

## 23. Learning resources

**Project-specific:**
- *Introduction to Information Retrieval* (Manning, Raghavan, Schütze): chapters 1, 2, 6, 8.
- *Mining of Massive Datasets* (Leskovec, Rajaraman, Ullman): chapter 3 (MinHash, LSH).
- Irmak and Suel, USENIX 2006, prospective search. The Elasticsearch percolator docs.
- The FAISS wiki; the HNSW paper (Malkov and Yashunin); Sentence-Transformers docs; the scikit-learn calibration guide.
- Exa's posts: Monitors v2, Canon ("Composing a Search Engine"), exa-d, the web-scale vector DB.

---

## 24. Glossary

- **Monitor:** a standing natural-language query + a webhook. It alerts when relevant new information appears.
- **Pull:** a monitor runs a search on a schedule.
- **Push:** a change event triggers the matching monitors.
- **Reversed (inverted) index / prospective search:** an index over the queries, searched by each new document.
- **Crawler:** the system that fetches pages, detects changes (hash comparison) and stores versions.
- **Diff:** the new or changed text between two page versions.
- **Cascade:** cheap → medium → expensive filters in sequence (ANN → cross-encoder → LLM judge).
- **Calibration:** mapping a raw score to a probability (isotonic regression).
- **$\tau$:** the calibrated probability threshold for sending a candidate to the judge.
- **Monitor expansion:** LLM-written example headlines indexed with the monitor query.
- **Story:** a cluster of articles about the same event.
- **Novelty check:** whether an article adds facts not already sent to a monitor.
- **Router:** decides push or pull per monitor type.
- **Pooling:** building ground truth from the union of several systems' candidates.
- **Crossover:** the point where push cost falls below pull cost.
- **Ledger:** the JSONL log of every pipeline decision.
- **Simulated clock:** event-time-driven time for replay and experiments.
- **Canon / exa-d / Monitors v2 / Websets / Snapshot / Decisions / Highlights:** Exa systems described in §3.
