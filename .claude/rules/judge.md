---
paths:
  - "src/percolate/judge/**"
---
- One Judge for both paths. Its config (model, prompt version, thresholds) has a hash that goes into every verdict's ledger event.
- Structured output parsed into the Verdict model (pydantic). On a parse failure, retry once, then log and return a "no alert" verdict with reason "parse_error".
- Send no temperature, top_p or top_k: the judge models return a 400 (D-014). Handle `refusal` and `schema_enforcement_failed` stop reasons as well as parse failures. Cache on disk keyed by the whole request body, through src/percolate/ids.py (D-020).
- Bump the prompt version when the prompt text changes, so that runs can be told apart. Every change means paying for a full run again.
- Tests use FakeJudge from src/percolate/fakes.py, or the real SDK with a scripted transport. Never call the API in tests.
