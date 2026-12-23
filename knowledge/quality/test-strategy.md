---
type: quality
name: Test strategy for a platform change
provenance: owner statements (sessions 2026-12-17 and 2026-12-21); repo inventory and the container run in test-tooling.md
status: DRAFT, awaiting owner review
verified: 2026-12-21
---

# Test strategy

## Why the levels are what they are

The platform's services talk over Kafka, gRPC and a shared task envelope
([philosophy](../constitution/philosophy.md) rules 1 and 2). A change is most often broken
**between** repos, not inside one: the sender changes a message and a consumer no longer
understands it. No repo has tests that cross a service boundary. So the strategy tests each
repo alone first, then the links between the changed repos, then the feature as its user
sees it.

## The levels

| Level | Proves | How | Runs |
|---|---|---|---|
| 0. Case design | the functional story answers every case a user can raise | cases derived from the story and the functional story + UX only ([test-case-design](test-case-design.md)) | story cases and questions before anything is designed; the case list before the functional story gate; the HLD comes after |
| 1. Repo, unit | the change works; nothing else in the repo broke | the repo's own suite on the commit the change started from (baseline), then on the change | while that repo is being developed |
| 2. Repo, in a container | the built service behaves, against real Kafka and Postgres | the container suite pointed at the worktree | when the repo's code is finished |
| 3. Between repos | every consumer still understands what the changed repo sends | the container suite with every changed service started together; contract checks | after all repos of the feature are finished |
| 4. Whole feature | the feature does what the story asks, for each user | the feature cases run end to end; in an environment where one is available | after level 3 |
| 5. Regression | nothing that worked before is broken | the existing regression pack | before shipping |

A repo is not finished until levels 1 and 2 pass for it. Levels 3 to 5 run once per feature,
because they need every repo's change to exist. Running them earlier only produces failures
caused by the half that is not written yet.

**A feature that touches two repos:** each repo goes through levels 1 and 2 on its own, in
merge order (the contract owner first). Then level 3 runs once per link between them, and
levels 4 and 5 once.

**Several features in flight:** each has its own change set and its own QA run. They never
share one, so one feature's failure cannot block or hide another's.

## What "passed" means at each level

- **Level 1:** the suite ran, and no test fails on the change that passed on the baseline. A
  test that already failed on the baseline is an old failure: report it, do not fix it under
  this change. Fewer tests on the change than on the baseline is a failure (a test was
  deleted or disabled). `./e5 qa check` enforces all three.
- **Every new test fails on the baseline.** A test that passes without the change proves
  nothing. Run each new test against the baseline once and record that it failed. The
  exception is a compatibility case (`TestType: compatibility`): it must pass on both.
- **Levels 2 to 5:** every case in the approved case list is `passed`, or is listed as
  `manual` or `not run` with the reason. Nothing is dropped silently.
- **The whole stage:** the user accepts the result. Only then does `qa.md` get
  `status: passed`, and only then can the change set be pushed.

## What cannot be automated today

Say this plainly in every QA result; do not present a partial run as complete.

- No service runs fully on a developer machine: Temporal, AWS and Kubernetes are missing.
  Level 4 needs a running environment for anything that crosses those.
- The container suite covers `interface`, `workflow-manager`, `deployment-mgmt`,
  `akst-service` and `workflow-api`. A change to another service has no level 2 or 3 until
  the service is added there.
- File endpoints need S3; the container suite does not provide one.

A case that needs one of these is written anyway and marked `manual`, with the steps a person
follows. It stays on the list.

## The defect loop

When a case fails:

1. **Classify it.** One of: **feature defect** (the change is wrong), **wrong test** (the
   test does not match the approved design), **environment** (the tooling failed, the product
   was not exercised), **old failure** (fails on the baseline too), **design flaw** (the code
   does what the design says and the design is wrong).
2. **Write the defect** in the QA team's format: `ID, Summary, Severity, Status,
   BlocksScenario, Steps, Expected, Actual`, plus the evidence (the output, the log line), the
   likely cause with `file:line`, and the proposed change with the files it touches.
3. **Ask before changing anything.** The user approves the proposed fix, redirects it, or
   accepts the defect as known.
4. **Fix, then rerun** the failed case and every level the fix could affect. A fix in a repo
   reruns levels 1 and 2 for that repo and everything above them.
5. **Three rounds on the same defect, then stop** and escalate to the user with what was
   tried.

A **design flaw** does not get a code patch. A flaw in the functional story or UX goes back
to that gate: the story and the case list are revised and approved again. A flaw in the HLD
goes back to the HLD gate and changes no functional case. Development resumes from there.
A **wrong test** is fixed in the test, never by changing the product to satisfy it.

## Where the results live

| File in `.e5/changesets/<id>/` | Holds |
|---|---|
| `questions.md` | every question, functional and technical, with its answer, who gave it and when |
| `functional-story.md` | the story with the answers worked in, the UX, and the team's approvals |
| `test-cases.md` | the approved functional case list and its coverage tables |
| `design.md` | the HLD, the remaining UX and the developer's technical cases |
| `qa/<repo>.baseline.json`, `qa/<repo>.change.json` | level 1 results, written by `./e5 qa run` |
| `qa.md` | the result per level and per case, the defects and their rounds, and `status:` |
