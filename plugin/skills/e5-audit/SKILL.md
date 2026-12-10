---
name: e5-audit
description: Audit one E5 platform component for production readiness, risks or correctness - "review workflow-manager", "is X ready for prod", "what is wrong with Y". Read-only. Use instead of exploring the repo by hand, so the audit covers every surface the graph knows and says what it did not read.
---

# E5 component audit

Read-only: no edits, no change set. The output is a findings list where every finding cites
code you read, and a coverage list that says what was not read.

## 1. Build the worklist from the graph (no code yet)

1. `kb_component(name)`, every page (`next_page`). This is the list of surfaces: entry points,
   RPCs served and called, Kafka sends and listens, tables, config keys, deploy files.
2. `kb_freshness`. If the repo is not at the indexed release, say so first.
3. Write the worklist: one line per entry point, per outbound RPC, per Kafka site, per deploy
   file, and per `gaps` item. Nothing is dropped from this list silently.

## 2. Read each item

- An entry point: `kb_trace` it, then read the handler and what it reaches in
  `platform/<system>/<area>/<repo>`. Follow the trace across the RPC or channel into the other
  repo when the finding depends on what the other side does.
- A Kafka site: read both ends named by its channel. A key in no channel, or a topic named at
  run time, is recorded as **unverified**, not guessed.
- A config key: `kb_contract(key)` shows who reads it and which files set it. A key that is
  read and set nowhere, or set under a different spelling, is a finding.
- Deploy files: read the Dockerfile, the values or config files and the pipeline stage. Then
  run `python3 tools/scan.py <repo folder>` and report what each scanner said, including any
  that was "NOT RUN".
- An item you decide not to read is marked **waived** with the reason.

## 3. Report

- **Findings**, most severe first. Each: what is wrong, `path:line` you read, what it causes,
  and how sure you are. A finding sourced only from a page or a search hit is not a finding;
  read the code or move it to "to confirm".
- **Coverage**: the worklist with read / waived / unverified against every line.
- **Not covered by the graph**: the `gaps` you could not close.

Never state a Kafka topic value as a fact; never infer a rationale no document gives.
