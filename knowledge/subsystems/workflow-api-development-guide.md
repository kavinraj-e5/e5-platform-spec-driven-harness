---
type: subsystem-detail
name: Workflow API, how to change it
owner: workflow-api
repo: e5-platform-ss-workflow-api
branch: release/v1.5.0
commit: 6665d83
deployed_in_qa: v1.4.2
deployment_lag: release/v1.5.0 available, v1.4.2 running
provenance: code and the repository's CLAUDE.md, read by a survey agent on 2026-12-16; 8 citations spot-checked by a second read
verified: 2026-12-23
---

# Workflow API: how to change it

Part of [workflow-api](workflow-api.md). Read this before writing an LLD or code for this
service. It says where each kind of change goes, which existing code to copy, and what the
tests must look like.

Paths are relative to `src/main/java/com/company/workflow/` unless they start with `src/`
or `pom.xml`.

## Layout

| Package | Holds |
|---|---|
| `inbound/controller`, `inbound/controller/dto` | REST controllers and their request and response objects |
| `inbound/consumer` | the Kafka listener for status updates |
| `service/core` | `SubmissionService`, `StatusUpdateService`, `FileService`, the two schedulers |
| `service/<area>` | validation, schema, extraction, transformation, config merge, task, ordering, statusaction, retry, webhook, file |
| `domain/<aggregate>` | JPA entity and its repository, side by side |
| `integration/<system>` | platform (GraphQL), neos, s3, audit, dlq, notification |
| `infrastructure/*` | filters, security, rate limit, exceptions, configuration, observability, and `transaction/AfterCommitPublisher` (run a Kafka send after the commit) |
| `common/constants` | `ErrorCode`, message texts |
| `src/main/resources/db/migration` | Flyway migrations, `V1` to `V13` |

Stack: Spring Boot 3.2.0, Java 21, Maven, Lombok, Postgres, Kafka (`pom.xml:9-21`).

## Build and test

- Build: `mvn clean package -DskipTests`. Tests: `mvn test`, one class with
  `mvn test -Dtest=<Class>`.
- **Java 21 is required.** Run on 2026-12-16 (at 3ae06f0) with JDK 21 and Maven 3.9:
  `mvn test` compiled and ran 261 tests in 40 classes, 0 failures, in a few minutes, with no
  database, Kafka or AWS. At 6665d83 Maven reports **296 tests**; that run was not repeated
  when this page was updated on 2026-12-23. The commit adds five test files
  (`AfterCommitPublisherTest`, `BufferFlushSchedulerTest`,
  `StatusUpdateServiceStepOrderTest`, `StatusUpdateServiceStringOrderTest`,
  `OrderingConfigDataTest`), so by file count 45 classes now run (55 test files less the ten
  below). On the harness machine `mvn` is not on the PATH and the default Java is 17; the
  harness keeps Maven under `~/.e5/tools/` and JDK 21 under `~/.jdks/`, so set `JAVA_HOME`
  and call that Maven, with `-Dmaven.repo.local=$HOME/.e5/m2`.
- The tests are plain unit tests: JUnit 5, Mockito, AssertJ, no Spring context, no
  database, no Kafka. Testcontainers and WireMock are in the pom but no live test uses them.
- **Ten of the 55 test files are entirely commented out** (125 tests), so they compile to
  nothing and never run: `WorkflowSecurityContextTest`, `RateLimitServiceTest`,
  `PayloadExtractorTest`, `SchemaServiceTest`, `NotificationServiceTest`,
  `WebhookControllerTest`, `DynamicPathControllerTest`, `PlatformGraphQLClientTest`,
  `RateLimitFilterTest`, `CorrelationIdFilterTest`. Do not copy them as examples; they may
  not match the current code.
- No formatter or static-analysis plugin. The coverage check exists but is switched off
  (`pom.xml:40`).
- The jar is `target/e5-new-workflow-api.jar` (`pom.xml:385`); the repository's README and
  CLAUDE.md give an older name.
- Running locally needs Postgres, Kafka and AWS credentials; there is no docker-compose
  file, and the `local` profile's defaults do not start (see
  [workflow-api-request-handling](workflow-api-request-handling.md)). Plan a demo around
  unit tests, not a local run.

## Test rules (from the repository's `CLAUDE.md:85-108`)

1. Every new function has a unit test; every bug fix a regression test.
2. `@ExtendWith(MockitoExtension.class)`, `@DisplayName`, `@Nested` groups; build the class
   under test by hand in `@BeforeEach`.
3. **`SubmissionService` is constructed positionally in tests.** A new dependency must be a
   `final` field added **last**, and every test that constructs the service must pass it.
4. `SubmissionService` tests must stub `workflowRepository.findById`,
   `categoryRepository.findById` and `clientRepository.findById`.
5. Call `WorkflowSecurityContext.clearContext()` in `@AfterEach`.
6. A Lombok builder does not run `@PrePersist`; set defaults explicitly in test data.

Examples to copy: controller test
`src/test/java/com/company/workflow/inbound/controller/SubmissionControllerTest.java`;
service test
`src/test/java/com/company/workflow/service/core/SubmissionServiceGetTaskStatusTest.java`.
There is no repository or database test to copy. Older test packages (`controller`,
`kafka`, `webhook`, `security`, `shared`) duplicate some class names from the newer layout;
put new tests in the package that mirrors the main code.

## Recipes

### Add a per-workflow option with a client override

This is the service's main extension pattern (six options already use it).

1. Migration `V14__…sql`: a JSONB column on `workflows` and an override column on
   `workflow_client_configs`. Copy `src/main/resources/db/migration/V12__add_neos_context_config.sql`.
2. Entity fields: copy `domain/workflow/Workflow.java:100-102` and
   `domain/workflowconfig/WorkflowClientConfig.java:113-115`.
3. Merge method in `service/config/ConfigMergeService.java`: copy `:88-98` to merge item by
   item, or `:103-117` to let the override replace the default.
4. Use it where it applies (submission: `service/core/SubmissionService.java`; status
   updates: `service/core/StatusUpdateService.java`).
5. Tests for the merge method and for the behaviour.

For a simple flag or enum on the client config, copy `function_mode`:
`V6__add_function_mode_to_workflow_client_configs.sql` and
`domain/workflowconfig/WorkflowClientConfig.java:117-119`.

### Add a validation step to submission

Insert it in `service/core/SubmissionService.java` after schema validation (`:166`) and
before task creation (`:200`), so a rejected request leaves no task row. Copy the failure
pattern at `:147-165`: audit, then throw `ValidationException`. The caller gets 400
`VALIDATION_ERROR`.

### Add a field to a task

1. Migration: copy `V5__add_sub_tenant_id_to_tasks.sql` (column plus index).
2. Entity: `domain/task/Task.java`.
3. Set it: `service/task/TaskService.java:47-66` (`createTask` parameter and builder) and
   the call at `service/core/SubmissionService.java:200`.
4. Return it on GET: `domain/task/dto/TaskStatusResponse.java` and
   `service/task/TaskMapper.java:71-94`.
5. Return it on `POST /v2/tasks`: the column list and the positional mapping in
   `domain/task/TaskRepositoryImpl.java:82-102`, `:247-256`.
6. Send it to the platform only if the platform's mutation accepts it:
   `integration/platform/PlatformGraphQLClient.java:37-66`. That is a change in another
   service (`interface`) too.

### Add an endpoint

1. Controller in `inbound/controller/`; copy the annotations of
   `inbound/controller/WebhookAvailabilityController.java:28-33`. Request and response
   objects in `inbound/controller/dto/` with Lombok `@Data @Builder`; validation
   annotations with messages (`inbound/controller/dto/FileObjectCreateRequest.java:24-38`).
2. Return `ResponseEntity<T>`. For errors, throw (see the table in
   [workflow-api-request-handling](workflow-api-request-handling.md)).
3. Add `@Operation` and `@ApiResponses`.
4. **Decide who may call it first.** A new fixed path is admin-only by default. A
   machine-to-machine path goes under `/v2/internal/` with a `@PreAuthorize` scope, and is
   then not rate limited.
5. Controller test with Mockito.

### Change what happens on a status update

Usually no code: add or change a status-action rule in the workflow's config. For a new
kind of action, a new audit event, a new dead-letter reason or a new notification, see the
extension table in [workflow-api-status-updates](workflow-api-status-updates.md).

### Change ordering

Ordering is configuration first: `ordering_config` on the workflow, either a list of event
names or a list of step objects (see "Ordering" in
[workflow-api-status-updates](workflow-api-status-updates.md)). The code, as of 6665d83:

| Class | Holds |
|---|---|
| `service/ordering/OrderingConfigData.java` | parsing and validation of the config (`:203-223`), the deliver / buffer / wrong-path decision for a step (`:86-115`) |
| `service/ordering/OrderingStep.java`, `service/ordering/StepPathDecision.java` | one step of the graph; the three decisions |
| `service/core/StatusUpdateService.java` | string-list path (`:277-327`), step path (`:410-478`), step expiry (`:493-530`), string-list expiry (`:715-740`) |
| `service/core/BufferFlushScheduler.java` | the timer that expires buffered rows (`:41-67`) |
| `domain/ordering/StateOrderBufferRepository.java` | buffer queries; step rows and string-list rows are kept apart by `step_id` (`:59-88`) |

Rules the existing code follows: lock the task with `taskRepository.lockForOrdering` before
reading step state (`service/core/StatusUpdateService.java:429`, `:500`); publish
dead-letter events through `AfterCommitPublisher.run`, not directly (`:459-460`). Tests to
copy: `src/test/java/com/company/workflow/service/core/StatusUpdateServiceStepOrderTest.java`,
`src/test/java/com/company/workflow/service/core/StatusUpdateServiceStringOrderTest.java`,
`src/test/java/com/company/workflow/service/ordering/OrderingConfigDataTest.java`.

## A change here may reach other services

| If you change | Also check |
|---|---|
| the `StartWorkflow` call | [interface](interface.md), which serves it |
| the notification CloudEvent or its extensions | [webhook-service](../reporting/webhook-service.md), which rejects events without `destinationid` and `idempotencykey` |
| audit events | [audit-service](../reporting/audit-service.md) |
| the status-update envelope or the fields extracted from it | whoever publishes workflow updates; the extraction rules live in the `GLOBAL` workflow row |
| environment variables | `deployment-configs/*` in this repo (the same names in all five files) and the deploy pipeline |

## Do not rely on these repository documents

`docs/TSD.md`, `docs/FEATURES.md`, `README.md` and parts of `CLAUDE.md` describe an older
state: a file path that does not exist, distributed locking that is not wired, a schema
that differs from the migrations, and an older NEOS call. The test rules in `CLAUDE.md` are
current.
