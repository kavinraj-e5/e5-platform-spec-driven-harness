---
type: subsystem
name: Deployment Management Service (DMS)
repo: e5-deployment-mgmt-service
repo_path: e5-deployment-mgmt-service
branch: release/v1.10.0
commit: eb4c3ee4
language: java
build: gradle
deployment: mgmt-service-pl-subsystem
namespace_pattern: platform-subsystem-{env}
etp_roles: []
owns_schema: true
ports: [50051]
health: grpc grpc.health.v1.Health/Check
calls: []
called_by: [interface, workflow-manager, workflow-ops, monitoring-service, event-processor, credential-monitor, credential-distribution-service, dynamic-scaling, task-manager, devops-pipeline]
provenance: code
verified: 2026-12-23
deployed_in_qa: v1.6.10
deployment_lag: release/v1.10.0 available, v1.6.10 running
prose_reviewed_at_commit: 25c5d347
---

# Deployment Management Service (DMS)

A plain-Java gRPC server (no Spring) that owns the deployment-management database: it holds the
JPA entities and Flyway migrations for deployment topology, runs, schedules, webhook and event
registries and the state rows other subsystems keep, and it serves that data over one gRPC
service. Other subsystems read and write these rows through DMS rather than through their own
tables for them.

For anything countable — RPCs, entry points, config keys, deploy units — see
`kb_component deployment-mgmt`; those lists are generated from the code and are not repeated
here.

**Responsibility (what it owns):** the tables mapped by the entities registered in
`utils/HibernateUtil.java:220-276`, in the schema named by `db.connection.schema.name`
(`utils/HibernateUtil.java:47`), covering deployment topology, workflow runs, schedules,
webhooks/events, interface tasks, workflow-manager and workflow-ops state, credential
assignments, shared credential groups, dynamic-scaling requests and subscriptions, task routes
and artifact versions. Plus the Quartz jobs scheduled at startup: one that materialises
`workflow_run` rows from active schedules and two for dynamic-scaling metrics
(`Main.java:27-29`, `scheduler/task/DailySchedulerTask.java:30-34`).

**Not its responsibility:** It **orchestrates nothing and calls nobody**. `calls: []` is literal:
`build.gradle:44-76` declares no Kafka or HTTP client, and nothing in `src/main/java` creates a
gRPC stub. It also does **not** own webhook *delivery* state: that lives in
[webhook-service](webhook-service.md)'s own `destinations` and `webhook_queue` tables
(`webhook-service/src/main/java/com/webhook/service/domain/destination/Destination.java:32`,
`webhook-service/src/main/java/com/webhook/service/domain/queue/WebhookQueue.java:19`). DMS's
`webhooks` table (`data/entity/WebhookEntity.java:17`) is only the registry. It is not the only
repo with JPA entities either — task-manager, webhook-service, audit-service and workflow-api
each map tables of their own.

**Entry points:** `Main.java:22` — `main()` builds the server, runs Flyway, starts the server,
then schedules the Quartz jobs (`Main.java:23-29`). The gRPC services registered are
`DeploymentManagementServiceImpl`, `ProtoReflectionService` and `HealthServiceImpl`
(`Main.java:43-45`).

**Inbound:** gRPC on `grpc.service.port` (default `50051`, `Main.java:42`). The served contract
is `DeploymentManagementService` (its block starts at
`src/main/proto/deployment_management.proto:2358`); for
its RPC list, callers and what each one does, use `kb_component deployment-mgmt` and
`kb_contract DeploymentManagementService.<Rpc>`, and see
[deployment-mgmt-grpc-api](deployment-mgmt-grpc-api.md) for the grouped walkthrough.
The same `.proto` also declares `MonitoringService` with no rpcs
(`src/main/proto/deployment_management.proto:315-316`) and `PlatformInterface` with `emitEvent`
(`src/main/proto/deployment_management.proto:318-320`) — **neither is registered in
`Main.java:43-45`**, so both are dead declarations in this repo.

**Outbound:** **none.** Flyway and Hibernate JDBC to PostgreSQL are the only egress
(`Main.java:78-88`, `utils/HibernateUtil.java:43-46`).

**Data owned:** the catalogue, PKs and FKs are in
[deployment-mgmt-grpc-api](deployment-mgmt-grpc-api.md#table-catalogue). By domain, as mapped by
`@Table` / `@JoinTable` on the entities under `data/entity/`:

| Domain | Tables |
|---|---|
| Deployment topology | `deployment`, [`deployment_version`](../tables/deployment_version.md), `deployment_config`, `deployment_state`, `deployment_app_status`, `infra_component`, `subscription`, `customer`, `runtime_config` |
| Catalogue / SKU | `workflow_sku`, `workflow_variant`, `variant`, `workflow_impl`, `workflow_details`, `application`, `application_impl`, `application_version`, `application_worker`, `aggregator` |
| Runs & schedules | [`workflow_run`](../tables/workflow_run.md), [`schedule`](../tables/schedule.md), `temporal_workflow`, [`scheduler_task`](../tables/scheduler_task.md) |
| Webhooks & events | [`webhooks`](../tables/webhook.md), [`events`](../tables/event.md), `tbl_event_status`, [`webhook_subscription`](../tables/webhook_subscription.md) |
| Lifecycle state | [`workflow_manager_state`](../tables/workflow_manager_state.md), [`workflow_ops_state`](../tables/workflow_ops_state.md), [`interface_task`](../tables/interface_task.md), `fb_worker_pod` |
| Credentials | [`credential_assignment_registry`](../tables/credential_assignment_registry.md), `shared_credential_group`, `shared_credential_group_member` |
| Dynamic scaling | `dynamic_scaling_request`, `dynamic_scaling_subscription`, `metrics_task`, `plan_execution`, `replica_decision` |
| Task routing | [`task_route`](../tables/task_route.md) |
| Artifact versions | [`task_sdk`](../tables/task_sdk.md), `platform_core`, `fb_core`, `common_util`, `state_service`, `notification_hub`, `dependency` |
| Join tables | `deployment_version_application_worker`, `webhook_events`, `workflow_impl_application_impl` |
| Created by a migration, mapped by no entity | `workflow_state`, `state_property`, `non_rpa_worker_core` (migrations under `src/main/resources/db/migration/V1/2026/01/artifact_onboard/`); `dynamic_scaling_metrics`, which the code writes and purges only through SQL functions (`data/repository/DssSubscriptionRepositoryImpl.java:235`, `data/repository/DssSubscriptionRepositoryImpl.java:279`) and reads with one native query (`data/repository/DeploymentDetailsRepositoryImpl.java:1781-1784`) |

**`task_route` exists at this commit** — entity `data/entity/TaskRouteEntity.java:21`, and the
`GetTaskRoute` / `UpsertTaskRoutes` / `DeactivateTaskRoute` RPCs
(`grpc/service/DeploymentManagementServiceImpl.java:781-808`). An earlier version of this card
said the opposite; it described an older pin
(task-route-absent-in-pinned-dms-commit, archived). The consumer is
[task-manager](../communication/task-manager.md).

**Config keys:** read exclusively through `EnvUtil.getEnv(key, default)`, which reads the
environment through dotenv (`utils/EnvUtil.java:6-14`); no `application.yml` exists in the repo.
The families are `db.connection.*` and `db.name` (`utils/HibernateUtil.java:43-51`),
`db.connection.hikari.*` pool settings, `grpc.service.port`, `cron.scheduler.*`,
`populateRunRecords.isEnabled` and `dynamic_scaling.*` — the exact list is in
`kb_component deployment-mgmt`.
**Blank in every committed deployment-config** (`deployment-configs/qa-config.yaml:14-25` and the
same lines of the dev, test and prod files): `db.connection.endpoint.url`, `db.name`,
`db.connection.username`, `db.connection.password`. `db.connection.schema.name` is set to the
same value in all four files (`deployment-configs/qa-config.yaml:20-21`).
⚠ `src/main/resources/hibernate.properties:12-15` commits a connection URL, a username and a
plaintext password under a `//dev-super-user` heading. `utils/HibernateUtil.java:43-46`
overrides those three properties from env, so the file's values are not the ones the service
connects with; whether the committed credentials are live is `unverified`. Values are never
recorded here.

**ETP role:** none. DMS is not a task-initiator, router, queue, worker or reader — it is the
state store those roles read and write. It holds the `interface_task` rows that the ETP
`PerformTask`/`GetTaskStatus`/`UpdateTaskResponse` triad is built on, and the `task_route` rows
the task-manager routes by, but never moves a task.

**Failure modes:**
- **A Flyway failure stops startup.** `Main.java:92` rethrows, and `flyWayMigration()` runs
  before `startServer()` (`Main.java:24-25`), so the gRPC port is never opened. There is no retry.
- **Health check is a constant.** `grpc/service/HealthServiceImpl.java:10` initialises
  `isHealthy = true` and nothing calls `setHealthStatus()`
  (`grpc/service/HealthServiceImpl.java:26`). The gRPC health probe reports SERVING whatever the
  state of the database.
- **`GetConfigValue` is tied to a schema called `dev`.**
  `data/repository/DeploymentStateRepositoryImpl.java:29-30` hardcodes
  `FROM dev.deployment_state` / `JOIN dev.deployment_version`, independent of
  `db.connection.schema.name` →
  [dms-hardcoded-dev-schema-in-native-query](../known-issues/dms-hardcoded-dev-schema-in-native-query.md).
- **The committed deployment-configs name metrics keys the code does not read.** The code reads
  `cron.scheduler.compute_metrics`, `cron.scheduler.purge_metrics`
  (`Main.java:28-29`), `dynamic_scaling.compute_metrics.is_enabled`
  (`scheduler/task/MetricComputationSchedulerTask.java:23`) and
  `dynamic_scaling.purge_metrics.is_enabled` (`scheduler/task/MetricPurgeSchedulerTask.java:23`);
  the configs set `cron.scheduler.computeMetrics`, `cron.scheduler.purgeMetrics`,
  `dynamic_scaling.computeMetrics.isEnabled` and `dynamic_scaling.purgeMetrics.isEnabled`
  (`deployment-configs/qa-config.yaml:46-54`). A key that is not set falls back to the default
  in code (`utils/EnvUtil.java:9-13`). Whether the deployed environment supplies the snake-case
  names some other way is `unverified`.
- **Per-call session construction.** Each `HibernateSessionUtil.execute` /
  `executeInTransaction` call opens and closes its own session
  (`utils/HibernateSessionUtil.java:37-70`, `utils/HibernateSessionUtil.java:80-96`). A use case
  that builds several repositories, such as `SaveWorkflowManagerRunStatusUseCase`
  (`domain/usecase/SaveWorkflowManagerRunStatusUseCase.java:21-23`), therefore does not run them
  in one transaction.
- **`GetPodEndpoints`, `ChangeWorkerStatus`, `MigrateAppWorker` are declared but not
  implemented** (`src/main/proto/deployment_management.proto:2375`,
  `src/main/proto/deployment_management.proto:2447-2448`) — the first only calls
  `super.getPodEndpoints(...)` (`grpc/service/DeploymentManagementServiceImpl.java:113`), the
  other two have no override in the class.
- **`workflow_ops_state` is the one optimistically locked table** — `@Version` at
  `data/entity/WorkflowOpsStateEntity.java:46-48` is the only one in the entities. How
  concurrent `UpdateOpsTaskState` calls fail in practice is `unverified`.

**Code-level landmarks:**
- `src/main/proto/deployment_management.proto:2358` — where the served service block starts; it
  runs to `:2544`, and since v1.10.0 the `GetWorkflowInputSchema*` messages follow it
- `grpc/service/DeploymentManagementServiceImpl.java:27-1645` — one thin method per rpc,
  delegating to a use case through `GrpcRequestHandler.handleRequest`
  (`grpc/handler/GrpcRequestHandler.java:27-44`)
- `utils/HibernateUtil.java:220-276` — entity registration is a **hardcoded array**, with
  repeats (`StateServiceEntity` at `utils/HibernateUtil.java:249`, `:263` and `:265`); every
  entity the SessionFactory knows is added from this array (`utils/HibernateUtil.java:280`)
- `scheduler/task/BaseTask.java:32` — where the scheduler, rather than an rpc, writes
  `workflow_run`
- `data/repository/DeploymentStateRepositoryImpl.java:29-30` — the `dev.`-prefixed native query

**Known divergences:**
task-route-absent-in-pinned-dms-commit (archived) ·
dms-proto-forks-disagree-on-service-identity (archived) ·
[dms-hardcoded-dev-schema-in-native-query](../known-issues/dms-hardcoded-dev-schema-in-native-query.md) ·
webhook-delivery-suspended-is-not-a-dms-column (archived) ·
dms-declares-two-unserved-proto-services (archived) ·
dms-core-schema-predates-flyway (archived) ·
dms-committed-database-credentials (archived)

**Relevant runbooks:** none exist yet. Two are needed and the steps are non-obvious:
*add a DMS table* (because of the hardcoded entity array at `utils/HibernateUtil.java:220-276`
and the Flyway baseline question — see
dms-core-schema-predates-flyway (archived)) and
*add an RPC* (because some already ship unimplemented, and a consumer can carry its own copy of
the contract that must be changed with it — task-manager's is
`akst-service/src/main/proto/task_route.proto:3-5`; see
dms-proto-forks-disagree-on-service-identity (archived)).
