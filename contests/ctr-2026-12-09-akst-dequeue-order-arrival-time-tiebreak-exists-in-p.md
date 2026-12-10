---
type: contest
status: open
kind: fact
severity: contested
subject: AKST dequeue order: arrival-time tiebreak exists in pinned StateService
targets:
  - repo:state-service
  - card:knowledge/communication/akst.md
  - card:knowledge/tables/e5-task.md
asserted_by: harness (e5-feature, changeset fb-retry-keeps-queue-position)
asserted_at: 2026-12-09
harness_said: >
  communication/akst.md 'Dequeue' section: 'The real ORDER BY is [filters-affinity CASE,] t.deadline, t.priority ... created_date_time appears in no branch, so there is no arrival-order tiebreaker', citing e5.state:StateService:1.2.8; tables/e5-task.md carries the same reconstruction (not re-read this session)
human_says: >
  At the StateService versions actually pinned (1.2.9 by akst-service, 1.2.10 by platform-core) the dequeue ORDER BY is [filters-affinity CASE,] deadline, priority, created_date_time - there IS an arrival-order tiebreaker (added in d015817 'order get task query by created date and time (#63)').
evidence_offered: state-service tag v1.2.10 src/main/java/e5/stateservice/service/TaskProcessor.java:153,157-164,167; akst-service/build.gradle:35; platform-core/build.gradle:243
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

# AKST dequeue order: arrival-time tiebreak exists in pinned StateService

**The harness said:** communication/akst.md 'Dequeue' section: 'The real ORDER BY is [filters-affinity CASE,] t.deadline, t.priority ... created_date_time appears in no branch, so there is no arrival-order tiebreaker', citing e5.state:StateService:1.2.8; tables/e5-task.md carries the same reconstruction (not re-read this session)

**harness (e5-feature, changeset fb-retry-keeps-queue-position) says:** At the StateService versions actually pinned (1.2.9 by akst-service, 1.2.10 by platform-core) the dequeue ORDER BY is [filters-affinity CASE,] deadline, priority, created_date_time - there IS an arrival-order tiebreaker (added in d015817 'order get task query by created date and time (#63)').

**Evidence offered:** state-service tag v1.2.10 src/main/java/e5/stateservice/service/TaskProcessor.java:153,157-164,167; akst-service/build.gradle:35; platform-core/build.gradle:243

This is recorded as a dispute, not as a correction to the facts. It surfaces on every answer touching the targets above until someone adjudicates it against the code. See `contests/README.md` for how that works.
