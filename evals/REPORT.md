# E5 harness: old versus new, test report

Run 2026-12-08, after `./e5 sync all` moved the index to the newest release branch of every
platform repo. All numbers come from the deterministic scorer `evals/run.py`; no model is involved.

## Result

| | old harness | new harness | change |
|---|---|---|---|
| **held-out questions** (154 facts, written separately, never used to tune the new harness) | 27 (18%) | **111 (72%)** | ×4.1 |
| **build-time questions** (483 facts) | 123 (25%) | **307 (64%)** | ×2.5 |
| finding the right place from plain words (held-out `locate`, 39 facts) | 0 (0%) | 36 (92%) | the old harness has no search |
| tokens returned, held-out, reading every page | ~197k | ~800k | ×4.1 |
| tokens returned, held-out, first page only | ~197k | ~279k, score 89 (58%) | ×1.4 for ×3.3 the facts |

Both harnesses were scored on the **same code** (the latest release of each repo) with the **same
questions** (`sha256sum -c evals/results/question-checksums.txt`: all OK) and the **same matcher**.

## How the test works

- **Questions.** 156 questions with 637 expected facts, each checked by hand in the code:
  - `surface`: what a component exposes and calls (RPCs, topics, tables, config)
  - `chain`: a path across repos, e.g. caller → RPC → server method → table, or producer →
    channel → consumer, or task sender → task type → handler
  - `deploy`: Helm, pipeline and env injection
  - `locate`: a request in plain words → the right component and file

  The held-out third (`evals/held-out.yaml`) was written by a separate reviewer and was never
  opened while the new harness was built.
- **Scoring.** Each question lists the tool calls an agent would make (`component`, `trace`,
  `contract`, `flow`, `impact`, `search`). The scorer calls each harness's own query functions,
  the ones its MCP server exposes, and checks every expected fact. Where a fact has a line number,
  the answer must show the right string within 5 lines of it. The old harness is also credited
  with every page its answers link to, because an agent would open them.
- **Old harness.** The frozen backup `e5-harness-v1-backup-2026-12-06`. For the latest-code run,
  a copy of it was given the fact files its own extractors (byte-identical code) produced in this
  sync. Its pages, tools and query code are unchanged.
- **New harness.** The `redesign` branch: one SQLite graph, per-surface extractors, cross-repo link
  stage, paged tools with `gaps`, word search plus optional search by meaning.

## By category (latest code)

| category | old | new (word + meaning search) | new (word search only) | new (first page only) |
|---|---|---|---|---|
| held-out `chain` (53) | 9 (17%) | 33 (62%) | 31 (58%) | 30 (57%) |
| held-out `deploy` (15) | 1 (7%) | 8 (53%) | 10 (67%) | 5 (33%) |
| held-out `locate` (39) | 0 (0%) | 36 (92%) | 32 (82%) | 32 (82%) |
| held-out `surface` (47) | 17 (36%) | 34 (72%) | 34 (72%) | 22 (47%) |
| build-time `chain` (183) | 48 (26%) | 118 (64%) | 115 (63%) | 105 (57%) |
| build-time `deploy` (89) | 2 (2%) | 52 (58%) | 54 (61%) | 32 (36%) |
| build-time `surface` (211) | 73 (35%) | 137 (65%) | 139 (66%) | 106 (50%) |

On held-out, search by meaning gains 6 facts over word search (4 `locate`, 2 `chain`) and loses 2 in
`deploy`: 4 more in total. On the build-time set the two are level (307 against 308). It stays
optional (`tools/requirements-search.txt`).

## By component (both sets together, latest code, new = word + meaning search)

| component | old | new |
|---|---|---|
| devops-pipeline | 0/33 (0%) | 24/33 (73%) |
| workflow-manager | 11/60 (18%) | 35/60 (58%) |
| task-manager | 21/54 (39%) | 43/54 (80%) |
| workflow-ops | 10/48 (21%) | 29/48 (60%) |
| deployment-mgmt | 9/39 (23%) | 27/39 (69%) |
| dynamic-scaling | 10/32 (31%) | 25/32 (78%) |
| event-processor | 8/24 (33%) | 22/24 (92%) |
| interface | 4/33 (12%) | 17/33 (52%) |
| monitoring-service | 5/19 (26%) | 16/19 (84%) |
| webhook-service | 6/22 (27%) | 17/22 (77%) |
| workflow-api | 0/29 (0%) | 11/29 (38%) |
| akst | 18/36 (50%) | 28/36 (78%) |
| fb-worker | 1/23 (4%) | 9/23 (39%) |
| audit-service | 3/19 (16%) | 10/19 (53%) |
| cds | 7/16 (44%) | 14/16 (88%) |
| event-store | 8/16 (50%) | 15/16 (94%) |
| task-reader | 6/16 (38%) | 13/16 (81%) |
| wf-engine | 7/18 (39%) | 10/18 (56%) |
| workflow-config | 0/12 (0%) | 4/12 (33%) |
| task-sdk-java | 3/12 (25%) | 6/12 (50%) |
| variant-scaffolding | 0/9 (0%) | 6/9 (67%) |
| task-sdk-python | 2/8 (25%) | 2/8 (25%) |
| state-service | 0/7 (0%) | 2/7 (29%) |
| credential-monitor | 1/6 (17%) | 6/6 (100%) |
| wf-trigger | 0/6 (0%) | 5/6 (83%) |
| non-rpa-worker-core | 0/6 (0%) | 4/6 (67%) |
| ui-synthesizer | 1/6 (17%) | 2/6 (33%) |
| wf-worker | 5/5 (100%) | 4/5 (80%) |
| wf-scaffolding | 1/5 (20%) | 1/5 (20%) |
| rpa-gateway | 1/5 (20%) | 2/5 (40%) |
| app-sdk | 1/4 (25%) | 1/4 (25%) |
| wf-aggregator | 1/4 (25%) | 3/4 (75%) |
| eventstore-client-sdk | 0/3 (0%) | 3/3 (100%) |
| rf-fb-worker-core | 0/2 (0%) | 2/2 (100%) |

The one component where the new harness scores lower is wf-worker (4 of 5 against 5 of 5). The
missed fact ("a token row is inserted before the send and marked dispatched after it") is in the
new answer. platform-core's latest change grew the `RPADelegator#delegate` trace to 88 items over 4
pages, so `insertToken` and `markTaskDispatched` land on different pages. The scorer needs all of a
fact's words on one page, so it is counted as missed. At the 2026-12-06 code the new harness found it.

## Does the gain survive a code change?

The questions were checked against the code of 2026-12-06. This sync moved 13 repos forward by 1 to
20 commits each. The same harnesses were scored on both trees:

| | at 2026-12-06 code | at latest code | facts lost because the code changed |
|---|---|---|---|
| old, held-out | 27 | 27 | 0 |
| new, held-out (word + meaning search) | 110 | 111 | 0 (+1) |
| old, build-time | 126 | 123 | 3 |
| new, build-time (word search only) | 313 | 308 | 5 |

Every lost fact is one the code no longer supports, not a harness fault:
- wf-scaffolding now pins `e5-platform-core 1.10.2` and `SampleWorkflow 1.11.7`; the question
  expects 1.10.0 and 1.11.5. Both harnesses report the new versions.
- workflow-manager `Fix/race condition (#110)` rewrote its task handler, so two expected call sites
  moved more than 5 lines (both harnesses).
- the new harness also lost the wf-worker fact above (split across pages after the trace grew)
  and `disableDssSubscription` from the workflow-manager task handler (moved by the same fix).

**Line moves in authored flows.** After the same sync, the old line-number check (`task-flows`)
reports 18 stale entries; 16 of them are lines that only shifted. The new check (`gates/flows.py`)
anchors each hop on the method around its line and reports 2. Both are real: workflow-manager's
race-condition fix moved the scale-down → `disableDeployment` call (`TaskResponseHandler.java:491`
→ `:510`) into another method, and moved `sendScaleDownTasks`. A person should re-read those two hops.

## What the new harness can do that the old cannot

| | old | new |
|---|---|---|
| find a starting point from plain words | no tool | `kb_search` (92% on held-out `locate`) |
| who reaches a method, RPC or table | no tool | `kb_impact` |
| follow a task from sender to handler across repos | authored table only | extracted `SENDS_TASK` / `HANDLES_TASK`, 147 sends and 85 handlers, plus what triggers each send |
| follow a Kafka send to its listener | no | through declared channels, checked by a gate |
| method → table | no | `READS` / `WRITES` edges |
| deployment (Helm, pipeline, env) | invisible | `deploy` facts: 2% → 58% on build-time `deploy` |
| say what an answer does not cover | no | every answer carries `gaps` and pages within a token budget |
| what is out of date | branch name check | `kb_freshness`: pin vs checkout vs graph vs newest release vs QA, failed extractors, pages to re-read |
| one extractor fails | the sync stops | that repo and surface are recorded as failed; the rest is built |

## Not covered by this report

- **Agent-level test.** These scores measure what the tools return, not what an agent then does
  with it. The planned agent-level test (the same six tasks run headless with each plugin, graded
  by an independent grader) has not been run.
- **Token cost.** Reading every page of an answer costs about 4× the old harness's tokens; the first
  page alone costs 1.4× and still finds 3.3× the facts.
- **Not indexed.** Repos with no call graph (C#, YAML-only) score low in both harnesses:
  ui-synthesizer, workflow-config, task-sdk-python, app-sdk.

## Reproduce

```
./e5 sync all                                                      # fetch, check out, extract, build
python3 evals/run.py --harness . --adapter v2 [--set held-out]     # new harness
python3 evals/run.py --harness <backup copy> --adapter v1 [--set held-out]
E5_EVAL_PAGES=1 python3 evals/run.py ...                           # first page only
```

The result files are in `evals/results/`: `latest-*` for this run; `v1-*`, `v2-final-*` and
`v2-held-out-*` for the 2026-12-06 code.
