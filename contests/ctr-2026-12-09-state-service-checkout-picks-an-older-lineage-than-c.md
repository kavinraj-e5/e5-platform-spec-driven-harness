---
type: contest
status: open
kind: fact
severity: contested
subject: state-service checkout picks an older lineage than consumers pin
targets:
  - repo:state-service
asserted_by: harness (e5-feature, changeset fb-retry-keeps-queue-position)
asserted_at: 2026-12-09
harness_said: >
  ./e5 checkouts status: 'state-service ok platform/communication/state-service @ release/v1.3.0'; kb_dependencies(state-service) reports latest_in_line 1.3.0
human_says: >
  The harness checks out state-service at release/v1.3.0 (HEAD b0aeb4d, same commit as release/v1.2.8). It does not contain v1.2.9/v1.2.10 (git merge-base --is-ancestor v1.2.10 release/v1.3.0 is false). Choosing the highest-numbered release branch picked a stale lineage, so every fact extracted from state-service (incl. TaskProcessor#buildQuery) describes code older than what akst-service (1.2.9) and platform-core (1.2.10) run. The checkout should follow the newest version consumers pin, or the newest tag, when the highest release branch is not a descendant of it.
evidence_offered: platform/communication/state-service: git log -1 release/v1.3.0 = b0aeb4d (also release/v1.2.8); git merge-base --is-ancestor v1.2.10 release/v1.3.0 -> false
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

# state-service checkout picks an older lineage than consumers pin

**The harness said:** ./e5 checkouts status: 'state-service ok platform/communication/state-service @ release/v1.3.0'; kb_dependencies(state-service) reports latest_in_line 1.3.0

**harness (e5-feature, changeset fb-retry-keeps-queue-position) says:** The harness checks out state-service at release/v1.3.0 (HEAD b0aeb4d, same commit as release/v1.2.8). It does not contain v1.2.9/v1.2.10 (git merge-base --is-ancestor v1.2.10 release/v1.3.0 is false). Choosing the highest-numbered release branch picked a stale lineage, so every fact extracted from state-service (incl. TaskProcessor#buildQuery) describes code older than what akst-service (1.2.9) and platform-core (1.2.10) run. The checkout should follow the newest version consumers pin, or the newest tag, when the highest release branch is not a descendant of it.

**Evidence offered:** platform/communication/state-service: git log -1 release/v1.3.0 = b0aeb4d (also release/v1.2.8); git merge-base --is-ancestor v1.2.10 release/v1.3.0 -> false

This is recorded as a dispute, not as a correction to the facts. It surfaces on every answer touching the targets above until someone adjudicates it against the code. See `contests/README.md` for how that works.
