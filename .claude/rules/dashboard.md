---
paths:
  - "dashboard/**"
---
- Next.js app. It reads alerts and ledger events from a small read-only API (or a JSONL tail). No pipeline logic in the UI.
- The demo must also work from a recorded run (replay mode), with no API key and no network.
- Push and pull columns use the same alert card component, so the comparison looks fair.
