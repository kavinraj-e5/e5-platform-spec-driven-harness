---
name: e5-implement
user-invocable: false
description: Internal (invoked by e5-feature at its code stage). Use when executing an approved E5 platform plan across multiple repos with isolated worktrees and per-repo subagents. Normally invoked by e5-feature at its code stage rather than chosen by the user; requires an approved plan and the PreToolUse gate enforces that.
---

# E5 multi-repo implementation

Requires an approved plan (`approved: true`). The PreToolUse gate enforces this.

## Per repo, in merge order

```
e5 workspace add <changeset> <repo>     # bare-mirror cache + git worktree
```

Before the first edit in a repo, run `./e5 qa run <changeset> <repo> --baseline`.

Dispatch **one subagent per repository**. Give it: the spec section for that repo, the service
card, the worktree path, and only the **level 1** cases from `test-cases.md` that the LLD assigns
to that repo. The level 2 to 5 cases stay with `e5-qa`: code written without seeing them is
tested by them, not fitted to them.
Tell it to run tests with `./e5 qa run <changeset> <repo>` (never a guessed build command),
and that each new test must fail on the baseline. When it reports done, invoke **`e5-qa`**
mode `repo` for that repo; the repo is finished only when that passes. Require a bounded report back — a diff summary and test results,
never file dumps. This is the single largest token lever in the design; the orchestrator must
never hold five repos at once.

## Order matters

Contract owner → stub regeneration → consumers. Getting this wrong means a consumer compiles
against a proto that has not shipped.

## Before each PR

- `./e5 qa check <changeset>` exits 0 (the push is blocked until it does)

- `python3 tools/check_routing.py` if a task type changed — it compares both switches
- `buf breaking --against '.git#branch=release/vX.Y.Z'` for proto changes
- `atlas migrate lint` for migrations
- `./e5 check` (every gate), after `./e5 sync all --no-fetch` if the change moved code the knowledge describes

## When you touch one of these files, check this before the edit

| File | Check |
|---|---|
| `Dockerfile*` | base image and tag pinned; no secret in `ARG`/`ENV`; `ENTRYPOINT` unchanged unless the plan says so; `kb_component` -> `deploy_unit` shows every unit built from it |
| Helm `values*.yaml`, `*.j2`, pipeline `*.groovy` | every env var the code reads (`kb_component` -> `config_key`) is still set; replicas, probes and resources are deliberate; no topic value hardcoded |
| `.env*`, `application*.yml`, `*.properties` | no credential committed; a renamed key is renamed at every read site (`kb_contract <key>`) and in every deploy file |
| a migration (`*.sql`, Liquibase/Flyway) | additive first (no drop or rename in the same release as the code that stops using it); `kb_impact <table>` lists every reader and writer |
| `*.proto`, `*.graphqls` | field numbers never reused; `kb_contract` -> `called_by` lists every consumer that must regenerate |
| a Kafka send or listen site | the key is declared in `catalog/channels.yaml`; `python3 gates/channels.py` passes |
| a task type, name or command | `kb_flow <value>` shows every sender and handler; `python3 gates/flows.py` passes |

## Inherited failure modes to design around

These are recorded in `disagreements/` and will be blamed on your feature:
the gRPC and Kafka legs of a task dispatch are **not transactional**; a completion arriving while
interface is down is **lost** (`auto-offset-reset: latest`, no replay); a `PICKED` task whose
worker dies is **unrecoverable** (no lease, no reaper, cancel guarded to `CREATED`).
