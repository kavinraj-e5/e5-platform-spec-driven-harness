---
type: subsystem
name: Task Manager (e5-akst-service)
component: task-manager
system: subsystem/control
repo: e5-akst-service
repo_path: e5-akst-service
branch: release/v1.3.5
commit: fddcffc
language: java
build: gradle
deployment: task-manager-pl-subsystem
image: e5-platform-ss-task-manager
deployed_in_qa: v1.2.2
deployment_lag: release/v1.3.5 available, v1.2.2 running
namespace_pattern: platform-subsystem-{env}
etp_roles: [task-queue]
owns_schema: false
ports: [akstService.akstServicePort]
health: none
calls: [kafka, postgres, deployment-mgmt]
called_by: [interface, workflow-manager, workflow-ops, monitoring-service, credential-monitor, fb-worker]
provenance: code
verified: 2026-12-06
also_published: com.e5:e5-akst-service
---

# Task Manager — the standalone AKST deployable

**This is the deployed subsystem `task-manager`**, and the platform's Global Router. It is a
JFrog-published library (`com.e5:e5-akst-service`, `build.gradle:9`, `build.gradle:105`) that
*also* builds its own image (`Dockerfile:15`, `Dockerfile:21`), with
`Main-Class: com.e5.akst.core.service.AkstServiceStarter` (`build.gradle:94`).

It is a **sibling fork** of the AKST code inside `platform-core`, not a layer over it and not
a dead branch. Neither build declares the other as a dependency (`build.gradle:21-53`;
`platform-core/build.gradle` has no `akst-service` coordinate), and both repos emit protos into
the same Java package (`src/main/proto/task.proto:4`, `platform-core/src/main/proto/task.proto:4`).
Two independently evolving AKST codebases, deployed in two different roles:

| | this repo | `platform-core` |
|---|---|---|
| role | the **subsystem** task-manager; Global Router | the **in-namespace** `akst`, `WORKER_MODE=AKST_SERVICE`; local router |
| deployed as | `e5-platform-ss-task-manager` | the variant image, one per workflow |
| routing | DMS-backed: `GetTaskRoute` through `TaskRouteClient` (`src/main/proto/task_route.proto:28-31`, `src/main/java/com/e5/akst/core/routing/adapter/DmsGrpcTaskRouteAdapter.java:39`) | config-driven (`platform-core/src/main/java/com/e5/platform/core/akst/routing/RoutingTable.java:9`, `ConfigRoutingTable`) |
| `TaskStatus` | `CREATED, PICKED, COMPLETED, CANCELLED` (`src/main/java/com/e5/akst/core/model/TaskStatus.java:4`) | the same plus `EXPIRED` (`platform-core/src/main/java/com/e5/platform/core/akst/model/TaskStatus.java:4`) |
| `TaskService` RPCs | `getTask`, `isTaskAvailable` (`src/main/proto/task.proto:35-38`) | the same plus `healthCheck`, `peekTask` (`platform-core/src/main/proto/task.proto:77-80`) |

The role and "deployed as" rows come from the catalog and the cluster, not from this repo's
code. For the generated inventory (entry points, RPCs, Kafka keys, config keys) see
`kb_component task-manager`.

## CORRECTED 2026-10-05 — this card said the opposite of the truth

It was titled **"e5-akst-service — stale fork"**, headlined *"an abandoned fork … not the AKST
deployable"*, and set
`deployment: "none — no Dockerfile target in any pipeline; not referenced by any
deployment-config in this workspace"`.

Every one of those claims is false:

| previous claim | evidence against it |
|---|---|
| not deployed | cluster observation recorded in `registry.yaml` (`unverified` against code) |
| no deployment-config references it | its own `deployment-configs/dev-config.yaml:1`, `deployment-configs/qa-config.yaml:1`, `deployment-configs/test-config.yaml:1`, `deployment-configs/prod-config.yaml:1` set `name: task-manager` |
| no Dockerfile target | `Dockerfile:15` builds a fat jar and `Dockerfile:21` sets an `ENTRYPOINT` |
| not a published library | `build.gradle:2` applies `java-library`, `build.gradle:17` applies `maven-publish`, and `build.gradle:105` publishes to the JFrog repo `automation-fabric-libs` |
| "the live AKST is platform-core" | both are live, in different roles — see the table above |

The root cause was the registry, not the analysis: it listed a `task-manager` repo pointing at
**platform-core** while filing this repo as `akst-service-fork`, `role: library`. So the
knowledge base had the two AKST repos swapped, and every conclusion downstream inherited the
swap. `registry.yaml` now carries the deployment identity here, and
`test_no_duplicate_repo_entries` (`tools/test_catalog_sync.py:55`) fails if one git tree is ever
listed under two ids again.

## CORRECTED 2026-12-06 — the body described release v1.2.0

Until this date the sections below described the repo as it stood at `release/v1.2.0`: no
routing, two commands, three task statuses, correlation by the numeric primary key, no metrics,
no in-memory store. The indexed checkout is `release/v1.3.5` / `fddcffc`
(`platform/communication/akst-service`), and every one of those statements is false there. The
sections below are rewritten against that checkout.

## The divergence from platform-core's AKST

Read this before editing either implementation.

**Responsibility (what it owns):** the subsystem task queue and the Global Router. A Kafka-in /
gRPC-out task queue over the `e5_task` table, plus the decision of whether a task event that
lands on its command queue is processed here, forwarded to another Kafka topic, or reported
back as unroutable (`src/main/java/com/e5/akst/core/service/TaskActionHandler.java:65-85`).

**Not its responsibility:**
- The route data. Routes live in DMS; this repo carries only a slim client copy of the DMS
  contract for the one RPC it calls (`src/main/proto/task_route.proto:3-5`,
  `src/main/proto/task_route.proto:28-31`). See [deployment-mgmt](../subsystems/deployment-mgmt.md).
- Config-driven routing. `platform-core`'s `RoutingTable` / `ConfigRoutingTable` classes do not
  exist here; the `routingTable` config block here only switches routing on, names the DMS
  endpoint and lists bootstrap queues (`src/main/java/com/e5/akst/core/config/RoutingTableConfig.java:16-26`).
- Health and workload reporting over gRPC. The proto declares no `healthCheck` or `peekTask`
  (`src/main/proto/task.proto:35-38`).

**Entry points:** `src/main/java/com/e5/akst/core/service/AkstServiceStarter.java:24` (the jar's `Main-Class`,
`build.gradle:94`) builds the session factory and starts two executors: the command-queue
listener (`src/main/java/com/e5/akst/core/service/AkstServiceStarter.java:50-52`) and the gRPC server
(`src/main/java/com/e5/akst/core/service/AkstServiceStarter.java:68-70`). `src/main/java/com/e5/akst/core/service/AkstGRPCServer.java:47` is a second
`main` that starts only the gRPC server.

**Inbound:**
- Kafka: the topic named by `akstService.akstCmdQEndpoint` (`src/main/java/com/e5/akst/core/service/TaskActionImpl.java:50`),
  handled by a `TaskActionHandler` built in `TaskActionHandlerFactory`
  (`src/main/java/com/e5/akst/core/service/TaskActionWorker.java:19`).
- gRPC `TaskService` on `akstService.akstServicePort` (`src/main/java/com/e5/akst/core/service/AkstGRPCServer.java:17-19`):
  `getTask` and `isTaskAvailable`. The server treats an unset `canTakeOther` as `true`
  (`src/main/java/com/e5/akst/core/service/TaskServiceGrpcImpl.java:23-25`, `src/main/java/com/e5/akst/core/service/TaskServiceGrpcImpl.java:120-122`).

**How an inbound event is routed** (`src/main/java/com/e5/akst/core/routing/usecase/ResolveInboundRoutingUseCase.java:35-66`):
1. Routing disabled, or the event has no `metaInfo` → process locally
   (`src/main/java/com/e5/akst/core/routing/TaskRoutingDecision.java:32-34`).
2. Destination is an AKST endpoint whose `vqName` is in `routingTable.taskManagerVqs` → process
   locally, no DMS call (`src/main/java/com/e5/akst/core/routing/TaskRoutingDecision.java:36-41`).
3. Otherwise look the route up in DMS — by `vqName` for an AKST destination, by
   `config.namespace` for a Kafka destination (`src/main/java/com/e5/akst/core/routing/TaskRoutingDecision.java:69-76`).
   If the route's target topic equals this instance's `akstService.akstCmdQEndpoint` the event
   is processed locally; any other target topic means forward
   (`src/main/java/com/e5/akst/core/routing/TaskRoutingDecision.java:58-62`).
4. No route, inactive route, blank target topic or blank lookup keys → route not found
   (`src/main/java/com/e5/akst/core/routing/TaskRoutingDecision.java:50-57`,
   `src/main/java/com/e5/akst/core/routing/usecase/ResolveInboundRoutingUseCase.java:43-47`,
   `src/main/java/com/e5/akst/core/routing/usecase/ResolveInboundRoutingUseCase.java:60-64`).

**Local processing** (`src/main/java/com/e5/akst/core/service/AkstService.java:54-66`): `TaskCreate`, `TaskComplete`,
`TaskUpdate` and `TaskCancel`. The event's `taskId` is the business key stored in the
`taskIdentifier` column, not the entity's numeric primary key
(`src/main/java/com/e5/akst/core/service/TaskIdentity.java:9-10`, `src/main/java/com/e5/akst/core/service/AkstService.java:257`); a create without one
gets a random UUID (`src/main/java/com/e5/akst/core/service/TaskIdentity.java:28-34`). Only a task still in `CREATED` can be
updated or cancelled (`src/main/java/com/e5/akst/core/service/AkstService.java:173-175`, `src/main/java/com/e5/akst/core/service/AkstService.java:225-229`).

**Outbound:**
- Kafka, the reply to a locally processed command: sent to `akstService.workflowEndpoint` with
  source and destination endpoints flipped (`src/main/java/com/e5/akst/core/service/TaskActionHandler.java:56-58`,
  `src/main/java/com/e5/akst/core/service/microworker/BaseTaskHandler.java:23-24`, `src/main/java/com/e5/akst/core/routing/TaskRoutingEndpoints.java:58-73`).
- Kafka, `TaskPicked`: sent to `akstService.workflowEndpoint` from `getTask`, with a null key
  (`src/main/java/com/e5/akst/core/service/AkstService.java:288-293`).
- Kafka, a forwarded event: sent unchanged to the route's target topic
  (`src/main/java/com/e5/akst/core/routing/TaskEventForwarder.java:40`).
- Kafka, `TaskRouteNotFound`: sent to a reply topic that is itself resolved through DMS from
  the flipped endpoints (`src/main/java/com/e5/akst/core/routing/RouteFailureNotifier.java:48-61`,
  `src/main/java/com/e5/akst/core/routing/RouteFailureNotifier.java:65-73`).
- Kafka, a task metric on `TaskComplete`: sent to `akstService.metricsEndpoint` when that key is
  set (`src/main/java/com/e5/akst/core/service/AkstService.java:118`, `src/main/java/com/e5/akst/core/metrics/MetricEventEmitter.java:12-18`).
- gRPC to DMS `GetTaskRoute`, over a plaintext channel to `routingTable.dmsEndpoint`
  (`src/main/java/com/e5/akst/core/service/TaskActionHandlerFactory.java:54-58`,
  `src/main/java/com/e5/akst/core/routing/adapter/DmsGrpcTaskRouteAdapter.java:39`), behind a cache-aside decorator
  (`src/main/java/com/e5/akst/core/routing/adapter/CachedTaskRouteClient.java:61-75`).

**Data owned:** the `e5_task` entity (`src/main/java/com/e5/akst/core/model/Task.java:29-35`). At this release it carries
`taskIdentifier`, `taskDeferTime` and `picked_date_time` (`src/main/java/com/e5/akst/core/model/Task.java:51-55`,
`src/main/java/com/e5/akst/core/model/Task.java:69-70`), and maps `filters` with `@JdbcTypeCode(SqlTypes.JSON)`
(`src/main/java/com/e5/akst/core/model/Task.java:72-74`). `getTask` moves a row from `CREATED` to `PICKED` and stamps the
picked time (`src/main/java/com/e5/akst/core/service/AkstService.java:277-279`). Whether this entity and
`platform-core`'s map the same physical table in any environment is `unverified`.

**Config keys:** four YAML-valued environment entries, `akstService`, `dbconfig`, `kafka` and
`routingTable` (`src/main/java/com/e5/akst/core/config/ConfigsLoader.java:62-80`), set per environment in
`deployment-configs/qa-config.yaml:11-17` and its siblings. `akstService` holds
`akstCmdQEndpoint`, `akstServicePort`, `workflowEndpoint`, `metricsEndpoint` and
`inMemoryTaskStoreEnabled` (`src/main/java/com/e5/akst/core/config/AkstConfig.java:13-17`); `routingTable` holds
`routingEnabled`, `taskManagerVqs` and `dmsEndpoint` (`src/main/java/com/e5/akst/core/config/RoutingTableConfig.java:16-26`).
Schemas are under `src/main/schemas/`. For the full key list see `kb_component task-manager`.

**ETP role:** Task Queue. It also makes the inbound routing decision described above
(`src/main/java/com/e5/akst/core/service/TaskActionHandler.java:65-85`); whether that makes it the ETP Task Router is a
vocabulary question this repo does not answer (`unverified`).

## How it differs from platform-core's AKST at this release

Not an inventory — only the differences that change what you must edit, each confirmed in both
checkouts.

| Capability | Here | `platform-core` |
|---|---|---|
| Where routes come from | DMS `GetTaskRoute`, cached (`src/main/java/com/e5/akst/core/routing/adapter/CachedTaskRouteClient.java:61-75`) | a `routingTable` block inside its `AkstConfig` (`platform-core/src/main/java/com/e5/platform/core/akst/routing/RoutingTableFactory.java:29-30`) |
| Where `routingTable` config sits | a top-level entry beside `akstService` (`src/main/java/com/e5/akst/core/config/ConfigsLoader.java:78-80`) | nested in `AkstConfig` (same citation as above) |
| `TaskStatus` | no `EXPIRED` (`src/main/java/com/e5/akst/core/model/TaskStatus.java:4`) | has `EXPIRED` (`platform-core/src/main/java/com/e5/platform/core/akst/model/TaskStatus.java:4`) |
| `peekTask` / `healthCheck` | absent from the proto (`src/main/proto/task.proto:35-38`) | present (`platform-core/src/main/proto/task.proto:77-80`) |
| `canTakeOther` | `optional bool`; server defaults unset to `true` (`src/main/proto/task.proto:14`, `src/main/java/com/e5/akst/core/service/TaskServiceGrpcImpl.java:23-25`) | `optional bool` (`platform-core/src/main/proto/task.proto:14`) |

Present in both at this release, contrary to what this card said before: `TaskUpdate` and
`TaskCancel` (`src/main/java/com/e5/akst/core/service/AkstService.java:59-62`), the `CANCELLED` status, `taskIdentifier`
correlation, `taskDeferTime`, the in-memory task store (`src/main/java/com/e5/akst/core/service/AkstInMemoryTaskStore.java:23`)
and `TaskRoutingEndpoints.flipRoutingEndpoints` (`src/main/java/com/e5/akst/core/routing/TaskRoutingEndpoints.java:58`).

**Failure modes:**
- **A failed route lookup drops the event with only a log line.** Any exception in the handler
  is caught, logged and turned into "no reply" (`src/main/java/com/e5/akst/core/service/TaskActionHandler.java:86-88`). That
  includes a DMS error other than `NOT_FOUND`, which the adapter rethrows
  (`src/main/java/com/e5/akst/core/routing/adapter/DmsGrpcTaskRouteAdapter.java:44-52`).
- **`TaskRouteNotFound` is itself best-effort.** It is not sent when the reply topic cannot be
  resolved through DMS (`src/main/java/com/e5/akst/core/routing/RouteFailureNotifier.java:49-53`), and never when routing is
  disabled, because the notifier is then built without a route use case
  (`src/main/java/com/e5/akst/core/service/TaskActionHandlerFactory.java:38-39`, `src/main/java/com/e5/akst/core/routing/RouteFailureNotifier.java:45-47`).
- **Route changes are not seen immediately.** A found route is cached and a not-found answer is
  cached too, with separate expiry times (`src/main/java/com/e5/akst/core/routing/adapter/CachedTaskRouteClient.java:19-20`,
  `src/main/java/com/e5/akst/core/routing/adapter/CachedTaskRouteClient.java:41`); a cache hit never consults DMS
  (`src/main/java/com/e5/akst/core/routing/adapter/CachedTaskRouteClient.java:63-68`).
- **Startup refuses to build the handler** without a `routingTable` entry, and, when routing is
  enabled, without `routingTable.dmsEndpoint` and `akstService.akstCmdQEndpoint`
  (`src/main/java/com/e5/akst/core/service/TaskActionHandlerFactory.java:32-52`). `routingEnabled` defaults to `true`
  (`src/main/java/com/e5/akst/core/config/RoutingTableConfig.java:16-17`).
- **Commands that cannot be matched produce no reply.** `TaskComplete`, `TaskUpdate` and
  `TaskCancel` return `null` when the task id is missing or, for complete and cancel, the task
  is not found (`src/main/java/com/e5/akst/core/service/AkstService.java:76-85`, `src/main/java/com/e5/akst/core/service/AkstService.java:168-171`,
  `src/main/java/com/e5/akst/core/service/AkstService.java:214-223`), and a `null` result is not published
  (`src/main/java/com/e5/akst/core/service/microworker/BaseTaskHandler.java:23-24`).
- **`VirtualQueueMetrics` is not wired.** Every call to it in `AkstService` is commented out
  (`src/main/java/com/e5/akst/core/service/AkstService.java:108-111`, `src/main/java/com/e5/akst/core/service/AkstService.java:152-154`); the only
  metric emitted is the Kafka task metric above.
- **Classpath collision.** `task.proto` declares
  `option java_package = 'com.e5.platform.core.akst.service';` (`src/main/proto/task.proto:4`) —
  the same generated package as `platform-core`'s — and `AkstService` imports
  `com.e5.platform.core.akst.service.TaskOuterClass` (`src/main/java/com/e5/akst/core/service/AkstService.java:17`). The
  starter catches `Throwable` on startup for this reason, per its own comment
  (`src/main/java/com/e5/akst/core/service/AkstServiceStarter.java:57-61`). What actually happens with both artifacts on one
  classpath is `unverified`.

**Code-level landmarks:**
- `src/main/java/com/e5/akst/core/service/TaskActionHandler.java:65-85` — the three-way routing switch
- `src/main/java/com/e5/akst/core/routing/TaskRoutingDecision.java:25-63` — the routing rules, with no I/O
- `src/main/java/com/e5/akst/core/service/TaskActionHandlerFactory.java:29-72` — how the handler, the DMS channel and the
  cache are composed
- `src/main/java/com/e5/akst/core/service/AkstService.java:54-66` — the command switch
- `src/main/proto/task_route.proto:3-5` — the note that this copy must stay in step with DMS's
  package, service and field numbers

**Known divergences:**
akst-lives-in-platform-core-not-akst-service (archived) ·
three-divergent-copies-of-task-proto (archived)

**Relevant runbooks:** none written yet.

**Before you edit:** decide which AKST you mean. Work on the *subsystem* task queue belongs
here; work on the *in-namespace* queue a workflow's own roles poll belongs in
[akst](akst.md) (`platform-core`, `WORKER_MODE=AKST_SERVICE`). The two have diverged — see the
tables above — so a fix applied to one does not reach the other, and that duplication is
itself worth raising rather than silently maintaining twice. A change to the route contract
has a third place to edit: DMS's proto, of which `src/main/proto/task_route.proto` is a copy.
