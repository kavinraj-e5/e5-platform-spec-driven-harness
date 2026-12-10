---
type: contest
status: open
kind: fact
severity: contested
subject: akst.md cites StateService 1.2.8; pins are 1.2.9 / 1.2.10
targets:
  - card:knowledge/communication/akst.md
asserted_by: harness (e5-feature, changeset fb-retry-keeps-queue-position)
asserted_at: 2026-12-09
harness_said: >
  communication/akst.md: 'Postgres via e5.state:StateService 1.2.8' and 'TaskProcessor.buildQuery lives in e5.state:StateService:1.2.8'
human_says: >
  AKST's StateService dependency is 1.2.10 in platform-core and 1.2.9 in akst-service, not 1.2.8.
evidence_offered: platform-core/build.gradle:243 (release/v1.10.3); akst-service/build.gradle:35 (release/v1.3.5)
verification:
  outcome:
  checked_at:
  note:
resolution:
  route:
  detail:
sources: []
verified: 2026-12-09
---

# akst.md cites StateService 1.2.8; pins are 1.2.9 / 1.2.10

**The harness said:** communication/akst.md: 'Postgres via e5.state:StateService 1.2.8' and 'TaskProcessor.buildQuery lives in e5.state:StateService:1.2.8'

**harness (e5-feature, changeset fb-retry-keeps-queue-position) says:** AKST's StateService dependency is 1.2.10 in platform-core and 1.2.9 in akst-service, not 1.2.8.

**Evidence offered:** platform-core/build.gradle:243 (release/v1.10.3); akst-service/build.gradle:35 (release/v1.3.5)

This is recorded as a dispute, not as a correction to the facts. It surfaces on every answer touching the targets above until someone adjudicates it against the code. See `contests/README.md` for how that works.
