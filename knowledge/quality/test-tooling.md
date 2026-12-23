---
type: quality
name: Test tooling - how each level is run
provenance: run on the harness machine 2026-12-21 and 2026-12-23 (workflow-api baseline, container start, five scenarios through the wrapper); e5-platform-support-suite read at branch subsystem-automation (acbc4c7, then 8cc6c59) and others; repo inventory from the checkouts under platform/
status: verified where marked "run"; the rest read, not run
verified: 2026-12-23
---

# Test tooling

## Level 1: a repo's own suite

Never guess a build command. The harness resolves the JDK, Maven or the Gradle wrapper the
same way `./e5 sync` does.

```
./e5 qa run <changeset> <repo> --baseline   # the suite on the commit the change started from
./e5 qa run <changeset> <repo>              # the suite on the change-set worktree
./e5 qa status <changeset>                  # what ran, and which failures are new
./e5 qa check <changeset>                   # exit 0 only if the change set may ship
```

- Results are written to `.e5/changesets/<id>/qa/`. A failing test is listed by name.
- A failure is **new** only if it does not fail on the baseline.
- Java with Gradle or Maven, and Python with pytest, are run. For a Python repo the suite's
  own dependencies must already be installed; if they are not, the run reports `NOT RUN`.
  A repo with no runner (`ui-synthesizer`, `workflow-config`, `rf-fb-base-image`) reports
  `NOT RUN`: say so in the result.
- Run (2026-12-21): `workflow-api` at `3ae06f0`, 261 tests, 0 failed, about 40 seconds.

To run one new test alone, use the repo's build tool in the worktree with the same JDK the
`run` line printed (`via host mvn (java 21)`), for example `-Dtest=<Class>` for Maven or
`--tests '<pattern>'` for Gradle.

## Levels 2 and 3: the container suite

The QA team's suite is the repository `element5inc/e5-platform-support-suite`, branch
`subsystem-automation`: a Gradle project (Java 21) with an in-repo library,
`qa-subsystem-lib`. It builds each service from a git ref or a local folder into a
container, starts it with real Kafka and Postgres and a scripted gRPC mock, and runs JGiven
scenarios that call the service and check the response, the database rows, the Kafka
messages and the gRPC calls the service made.

### Where it is, and how it gets there

```
qa/
  suite/        the suite's checkout (fetched, not part of the harness repository)
  additions/    what the harness has written for the suite and upstream has not merged yet
```

- `./e5 sync all` fetches it; `./e5 qa suite` does only that step. Nobody clones it by hand.
- `qa/suite` sits on a local branch `e5-harness`: the upstream tip plus everything under
  `qa/additions/` as one local commit. It is rebuilt on every sync.
- If `qa/suite` is on another branch or has uncommitted work, sync only fetches and says so.
  It never overwrites work in progress.
- The command prints what the machine has: Java 21, a container runtime, and which of the
  host ports the suite needs (5433, 9092, 8091) are already in use.

### Running it: always through the wrapper

```
./e5 qa gradle <changeset|-> <gradle task and options>
```

Never call `./gradlew` in `qa/suite` directly and never write to its `config/` folder. The
wrapper passes everything in the environment, so no credential lands in a file:

- Java 21 and the container runtime (Docker when present)
- JFrog credentials, which the image builds of `interface`, `workflow-manager` and
  `akst-service` need
- the workflow-api test key (created once under `~/.e5/qa/`, outside every repository)
- **for a change set, each of its worktrees as the source of that service**, so the change
  is what gets built and tested, not the release the suite pins

| To | Run |
|---|---|
| start a service from the change | `./e5 qa gradle <id> envUp -Pservices=<service> -PforceBuild=true` |
| start several changed services together (level 3) | `... envUp -Pservices=a,b -PforceBuild=true` |
| run scenarios | `./e5 qa gradle <id> componentTest --tests '*<Class>*'` |
| read the result | `qa/suite/build/reports/qa-subsystem-bdd-report.html`, and the PASSED / FAILED lines of the run |
| see a service's log | `./e5 qa gradle - serviceLogs -Pservices=<service> -Ptail=80` |
| stop | `./e5 qa gradle - envDown -Pservices=<service>` |
| the suite's own unit checks (no containers) | `./e5 qa gradle - test` |

Service names in the suite: `platform-interface` (the harness calls it `interface`),
`workflow-manager`, `deployment-mgmt`, `akst-service`, `workflow-api`.

### Writing a scenario

1. In `qa/suite`, create a branch for the change set from `e5-harness`:
   `git -C qa/suite checkout -b cs/<changeset> e5-harness`.
2. Add a JGiven test under
   `src/test/java/com/e5/subsystem/automation/component/<service>/<capability>/`, tagged
   `component` and the service name. Copy the nearest existing one:
   `component/workflowapi/access/WorkflowApiAccessJGivenTest.java` for a REST call with a
   test token and a seeded row; the `integration/platforminterface/` tests for GraphQL with
   a mock.
3. Register the class in `src/test/resources/qa-report-class-to-component.json`.
4. A new service needs an entry in `src/test/resources/subsystem-services.yaml`; copy
   `qa/additions/workflow-api/services.yaml` as the pattern for a REST service with its own
   schema.
5. Commit on the change-set branch (a local commit). When the user asks to ship, the branch
   becomes a pull request against `subsystem-automation`; scenarios do not stay in the
   change set. Something the harness needs on every machine before upstream merges it goes
   under `qa/additions/<name>/` (`src/`, `services.yaml`, `class-map.json`).

### workflow-api in the suite

- Its tables live in schema `workflow_api` of the suite's Postgres; Flyway creates the
  schema and applies the service's migrations at start-up. Host port 8091.
- **No real token is needed.** The service verifies RS256 tokens with a public key from its
  settings, and `WorkflowApiTestTokens.sign(key, clientId)` signs the test's own. The client
  id goes in `azp`; the service looks it up in `workflow_api.clients.client_id`, so a
  scenario inserts the client row it needs.
- A fixed path (anything outside the category paths) is open to a client with
  `is_admin = true` only.
- A submission calls `interface` over HTTP: start both
  (`-Pservices=workflow-api,platform-interface`). File endpoints need S3; the suite has none.
- Outbound OAuth to the platform is switched off with a JVM option in the service entry,
  because setting the `PLATFORM_OAUTH2_ENABLED` variable made `release/v1.5.0` fail at
  start-up (seen with the value `false` under the local profile).

### What was run, and what was not (2026-12-23)

- Run: the suite's unit checks on the upstream tip `8cc6c59` with the additions applied;
  the five workflow-api access scenarios, through the wrapper with the generated key,
  against a workflow-api container started by hand with the same settings.
- Not run: the suite's own `envUp` on the harness machine, because another stack there
  holds ports 5433 and 9092. **If a port is in use, do not stop the other containers;
  report it.** The level 2 and 3 cases are then `not run`, with that reason.
- `interface` scenarios that authenticate need a real bearer token in the environment
  (`SUBSYSTEM_ACCESS_TOKEN`), which expires. The harness cannot supply it.
- The suite pins its own service versions. For a change set the wrapper overrides them with
  the worktrees; for a service that is not in the change set, pass
  `-PgitRef.<service>=<the release in registry.yaml>`.

## Levels 4 and 5: the environment suite

The same repository (not the `qa/suite` checkout's branch), on branch `main` (and `feat/dss_regression`, which is newer and not
merged): Cucumber feature files with REST-assured, run against a deployed environment and
checked through its database and Kafka. About 27 feature files cover the interface
operations, webhooks, the event store, the event processor, dynamic scaling and credential
distribution. `workflow-api` is not covered.

The harness cannot deploy a change to an environment. For levels 4 and 5:

- name the feature files that cover the changed capability, for the person who runs them
- write the feature's own end-to-end cases as `manual`, with steps
- record in `qa.md` who ran them and the outcome, when they have been run

Which branch is the regression pack is an open owner decision.

## What each repo has today (2026-12-21)

Test files counted in the checkouts under `platform/`. "Containers" means the repo has its
own tests that start real Postgres or Kafka.

| Repo | Build | Test files | Notes |
|---|---|---|---|
| platform-core | gradle | 219 | Temporal test support |
| workflow-api | maven | 50 | containers; ten test files are entirely commented out |
| webhook-service | maven | 54 | containers |
| audit-service | maven | 48 | containers |
| deployment-mgmt | gradle | 53 | |
| non-rpa-worker-core | gradle | 48 | |
| rf-fb-worker-core | python | 34 | pytest and Robot Framework |
| workflow-ops | python | 28 | |
| workflow-manager | gradle | 24 | |
| dynamic-scaling | gradle | 24 | |
| credential-distribution-service | gradle | 17 | |
| interface | gradle | 16 | GraphQL test support |
| akst-service, task-sdk-java | gradle | 11 each | |
| state-service, devops-pipeline | gradle, python | 10 each | |
| event-processor, monitoring-service | gradle | 6 each | |
| task-reader, credential-monitor, wf-scaffolding | gradle | 4 each | |
| eventstore-client-sdk | gradle | 3 | |
| ui-synthesizer | none found | 2 | |
| event-store, app-sdk, task-sdk-python | gradle, gradle, python | 1 each | |
| workflow-config, variant-scaffolding, rf-fb-base-image | | 0 | |

No repo has a test that crosses a service boundary. No test command was found in the
delivery pipeline repository, so a suite runs only when someone runs it.

A repo with few tests gets the same case list as any other. The cases that have no existing
test to extend are written from scratch, and that cost is stated in the LLD.
