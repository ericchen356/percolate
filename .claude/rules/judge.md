---
paths:
  - "src/percolate/judge/**"
---
- One Judge for both paths. Its config (model, prompt version, thresholds) has a hash that goes into every verdict's ledger event.
- Structured output parsed into the Verdict model (pydantic). On a parse failure, retry once, then log and return a "no alert" verdict with reason "parse_error".
- Temperature 0. Cache on disk keyed by sha256 of (model, prompt version, input) through src/percolate/ids.py.
- Bump the prompt version when the prompt text changes, so old cache entries are not reused.
- Tests use FakeJudge from src/percolate/fakes.py. Never call the API in tests.
