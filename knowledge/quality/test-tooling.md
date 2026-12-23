---
type: quality
name: Test tooling - how each level is run
provenance: run on the harness machine 2026-12-21 (workflow-api baseline, container start, five scenarios); e5-platform-support-suite read at branch subsystem-automation (acbc4c7) and others; repo inventory from the checkouts under platform/
status: verified where marked "run"; the rest read, not run
verified: 2026-12-21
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

Repository `element5inc/e5-platform-support-suite`, branch `subsystem-automation`. On the
harness machine it is cloned beside the harness at `../e5-platform-support-suite`. It is a
Gradle project (Java 21) with an in-repo library, `qa-subsystem-lib`.

What it does: builds each service from a git ref **or a local folder** into a container,
starts it with real Kafka and Postgres and a scripted gRPC mock, and runs JGiven scenarios
that call the service and check the response, the database rows, the Kafka messages and the
gRPC calls the service made.

| Need | How |
|---|---|
| Test the change, not the release | `export SUBSYSTEM_REPO_OVERRIDE_<SERVICE>=<worktree path>` (service name upper-case, `-` as `_`), then `./gradlew envUp -Pservices=<service> -PforceBuild=true` |
| Docker instead of Podman | `-Pruntime=docker`, or `SUBSYSTEM_CONTAINER_RUNTIME=docker` in `config/local.properties` |
| Several changed services together (level 3) | `-Pservices=a,b` |
| Run scenarios | `./gradlew componentTest --tests '*<Class>*'`; the HTML report is `build/reports/qa-subsystem-bdd-report.html` |
| Stop | `./gradlew envDown -Pservices=<service>` |
| A new scenario | a JGiven test under `src/test/java/.../component/<service>/<capability>/`, tagged `component` and the service name; register the class in `src/test/resources/qa-report-class-to-component.json` |
| A new service | an entry in `src/test/resources/subsystem-services.yaml` |

Services it can start: `platform-interface`, `workflow-manager`, `deployment-mgmt`,
`akst-service`, `workflow-api`.

Facts to know:

- The suite pins its own service versions in `subsystem-services.yaml`. Pass the worktree
  override (or `-PgitRef.<service>=<ref>`); do not rely on the pinned ref.
- It publishes fixed host ports (Postgres 5433, Kafka 9092, `workflow-api` 8091). If
  something else holds a port, `envUp` fails. Do not stop another person's containers;
  report it.
- Images for `interface`, `workflow-manager` and `akst-service` need JFrog credentials at
  build time (`ARTIFACTORY_CREDS_USR`, `ARTIFACTORY_CREDS_PSW`). Never write them to a file
  in the repo.
- `interface` scenarios need a valid bearer token (`SUBSYSTEM_ACCESS_TOKEN`), which expires.
- `workflow-api` needs no real token: it verifies tokens with a public key from its
  settings, and the tests sign their own (`WorkflowApiTestTokens`). Run 2026-12-21: the
  container started against Postgres and Kafka, all 12 migrations applied in schema
  `workflow_api`, and five access scenarios passed. The suite's own `envUp` was not run for
  it on the harness machine, because of the port rule above.
- `workflow-api` submissions call `interface` over HTTP, so a submission scenario starts both.
- New scenarios are delivered to the suite repository as a pull request, on a branch named
  after the change set. They do not stay in the change set.

## Levels 4 and 5: the environment suite

The same repository, on branch `main` (and `feat/dss_regression`, which is newer and not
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
