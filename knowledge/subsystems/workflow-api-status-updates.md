---
type: subsystem-detail
name: Workflow API, status updates and the asynchronous paths
owner: workflow-api
repo: e5-platform-ss-workflow-api
branch: release/v1.5.0
commit: 6665d83
deployed_in_qa: v1.4.2
deployment_lag: release/v1.5.0 available, v1.4.2 running
provenance: code, read in full by a survey agent on 2026-12-16; 10 citations spot-checked by a second read; ordering, dead-letter and `StatusUpdateService` citations re-read against the diff 3ae06f0..6665d83 on 2026-12-23
verified: 2026-12-23
---

# Workflow API: status updates, ordering, notifications, retry

What happens after a task is submitted. Part of [workflow-api](workflow-api.md). The
submission itself is in [workflow-api-submission-flow](workflow-api-submission-flow.md).

Paths below are relative to `src/main/java/com/company/workflow/`. Kafka topic values are
deploy-time configuration; only the config keys are named.

## Two ways an update arrives

Both carry a CloudEvents 1.0 JSON envelope (`specversion` "1.0", `id`, `source`, `type`
required; `service/validation/CloudEventValidator.java:118-138`).

| | Kafka | HTTP |
|---|---|---|
| Entry | listener on `kafka.topics.workflow-updates` (`inbound/consumer/StatusUpdateConsumer.java:41-45`) | `POST /v2/webhooks/platform`, scope `platform:webhook` (`inbound/controller/StatusUpdateController.java:61-62`) |
| Concurrency | 3, acknowledged per record (`infrastructure/config/KafkaConsumerConfig.java:69-70`) | request thread |
| On error | retried 3 times at a fixed interval, then logged and skipped (`infrastructure/config/KafkaConsumerConfig.java:73-79`) | swallowed and logged; the caller still gets `200 ACCEPTED` (`service/statusaction/WebhookAsyncProcessor.java:41-49`) |
| Invalid envelope | retried like any error | `400` |

The HTTP path is marked `@Async` but there is no `@EnableAsync` and no executor bean, so it
runs on the request thread.

## What `StatusUpdateService.process` does

One transaction (`service/core/StatusUpdateService.java:101-207`).

1. **Extract the standard fields** with the JsonPath rules stored on the workflow whose code
   is `GLOBAL`: `taskId, runId, status, message, eventName, eventType, eventSource,
   eventTime, attempt, entityId` (`service/extraction/dto/GlobalExtractedFields.java:15-24`).
2. No task identifier, or no status: log and stop (`:117-125`). Nothing is recorded.
3. **Find the task:** by `task_id`, then by `current_run_id`, then the newest task with that
   `entity_id` (`:212-233`).
4. Not found: a dead-letter event `UPDATE_ORPHANED` and stop (`:137-153`).
5. Store any file objects described in the payload (`:164-166`).
6. Task already in dead-letter (`is_dlq`): a dead-letter event, a history row only, stop
   (`:172-187`).
7. Extract the workflow's own fields (second tier) (`:190-191`).
8. Ordering enabled with a step graph: step ordering. Ordering enabled with a string list:
   string-list ordering. Otherwise process at once (`:194-202`). See "Ordering" below.

Every dead-letter publish in this class is wrapped in `AfterCommitPublisher.run`, so the
Kafka send happens after the transaction commits and is not sent on a rollback (see
"Dead-letter events").

### Status values

There is no state machine. `domain/task/TaskStatus.java:4-5` says status values are not
enforced, and `TaskService.updateStatus` stores whatever string arrives
(`service/task/TaskService.java:91-98`). Constants exist for reference: `QUEUED, COMPLETED,
SUCCEEDED, FAILED, CANCELLED, SUBMISSION_REJECTED, NOT_STARTED`. The only freeze is
`tasks.is_dlq`. A completed task can be overwritten by a later or repeated update.

### What an update writes

- `tasks.status`, `tasks.current_run_id` (when a run id is present), and a
  `task_status_history` row (`service/task/TaskService.java:91-108`)
- `tasks.current_payload`, overwritten on every processed update
  (`service/statusaction/ActionExecutor.java:84-89`)
- `tasks.last_sequence_position` when ordering is on (string list: the position; step
  graph: the id of the last delivered step; `99999` once ordering has stopped)
- `tasks.completed_step_ids` when step ordering is on
  (`service/core/StatusUpdateService.java:671-675`)

## Ordering

For workflows whose updates can arrive out of order. Changed at 6665d83 ("ordering config
v1"): a second form of config (a step graph), and **an update that waits past its expiry is
now dead-lettered, not delivered**.

### Config

`ordering_config` on the workflow, replaced whole by the client override
(`service/config/ConfigMergeService.java:103-117`). Keys and defaults
(`service/ordering/OrderingConfigData.java:203-223`):

| Key | Default | Meaning |
|---|---|---|
| `enabled` | false | |
| `statusOrder` | none | either a list of event-name strings (string-list ordering) or a list of step objects (step ordering) |
| `bufferTimeMs` | 5000 | buffer expiry, used only when `stopOnTimeout` is false |
| `statusOrderTimeout` | 300000 (ms) | buffer expiry when `stopOnTimeout` is true |
| `stopOnTimeout` | true | when a buffered update expires, stop ordering for the task |
| `stopOnUnknownEvent` | true | step ordering only: dead-letter an event that matches no step |
| `orderField` | none | read into the config; nothing in `src/main` reads it |

- The expiry written on a buffer row is `now + statusOrderTimeout` when `stopOnTimeout` is
  true, otherwise `now + bufferTimeMs` (`service/ordering/OrderingConfigData.java:191-193`).
  With the defaults a buffered update waits 5 minutes, not 5 seconds.
- `statusOrder` must be all strings or all step objects. A mixed list, an entry of another
  type, or a step without a non-empty `events` list of non-blank strings throws
  `IllegalArgumentException` when the config is read
  (`service/ordering/OrderingConfigData.java:232-257`, `:275-288`). Nothing in
  `StatusUpdateService` catches it, so the update fails like any other error (see the table
  at the top). No validation of the config at the time it is stored was found in the diff.
- A step object: `events` (required; two names are alternatives for the same step), and
  optional `id`, `after` (every listed step must be delivered first), `afterAny` (one of the
  listed steps must be delivered first) (`service/ordering/OrderingStep.java:15-31`).
  Without `id`, the id is the position in the list starting at 1; a step with no `id`, no
  `after` and no `afterAny` is linked after the previous step. A step with an explicit `id`
  and no `after`/`afterAny` is a root step (`service/ordering/OrderingConfigData.java:307-330`).
- Which path runs: step objects give step ordering, strings give string-list ordering
  (`service/core/StatusUpdateService.java:194-202`).

### String-list ordering

Position = index of the update's **`eventName`** in `statusOrder` (case-sensitive)
(`service/core/StatusUpdateService.java:277-327`):

| Position | Action |
|---|---|
| not in the list | process now (also after ordering has stopped) (`:283-288`) |
| next expected (last + 1) | process, store the position, then drain buffered followers with the same run id (`:293-303`, `:358-382`) |
| ahead | park in `state_order_buffer` until the expiry above (`:305-309`, `:332-353`) |
| behind or equal, and `last_sequence_position` is `99999` | dead-letter event `ORDERING_STOPPED` (`:311-318`) |
| behind or equal, otherwise | dead-letter event `UPDATE_DUPLICATE` (`:319-326`) |

When a buffered row expires (`service/core/StatusUpdateService.java:715-740`):

- The update is **not delivered**. It gets a dead-letter event `BUFFER_EXPIRED` and the row
  is marked processed (`:742-756`). Before 6665d83 the expired update was processed and the
  expected position jumped forward.
- With `stopOnTimeout` true (or no config found) `tasks.last_sequence_position` is set to
  `99999` (`ORDERING_STOPPED_SEQUENCE`, `:83`) and every other pending string-list row of
  the task is dead-lettered the same way (`:732-739`, `:761-765`). After that, every event
  that is in the list is dead-lettered as `ORDERING_STOPPED`. `tasks.is_dlq` is not set.
- With `stopOnTimeout` false only the expired row is dead-lettered; the position does not
  move.
- If the task is already `is_dlq` the rows are only marked processed
  (`service/core/BufferFlushScheduler.java:96-104`).

### Step ordering

`service/core/StatusUpdateService.java:410-478`. `tasks.completed_step_ids` holds the ids of
delivered steps and `tasks.last_sequence_position` holds the id of the last delivered step.

1. Find the first step whose `events` contain the update's `eventName`. None: with
   `stopOnUnknownEvent` true a dead-letter event `UNKNOWN_STEP` and stop; with it false,
   process now (`:414-427`). This happens before the lock and is not affected by a stopped
   ordering.
2. Lock the task row (`SELECT … FOR UPDATE` through a pessimistic-write refresh) so the
   consumers and the scheduler handle one task at a time
   (`domain/task/TaskRepositoryImpl.java:47-50`, called at
   `service/core/StatusUpdateService.java:429`). The string-list path takes no lock.
3. `last_sequence_position` is `99999`: dead-letter event `ORDERING_STOPPED` (`:430-439`).
4. The step is already delivered, or a row for it is already buffered: dead-letter event
   `UPDATE_DUPLICATE` (`:443-452`). So the second of two alternative event names is a
   duplicate.
5. Decide from the **last delivered step** (`service/ordering/OrderingConfigData.java:86-115`):

   | Situation | Decision |
   |---|---|
   | step has no `after`/`afterAny` and nothing has been delivered yet | deliver |
   | step has no `after`/`afterAny` and something has been delivered | wrong path |
   | prerequisites met and the last delivered step is one of the step's direct parents | deliver |
   | a prerequisite is missing and can still be reached from the last delivered step, or from the root steps when nothing has been delivered (every missing `after`; at least one `afterAny`) | buffer |
   | anything else | wrong path |

6. Wrong path: dead-letter event `WRONG_PATH`
   (`service/core/StatusUpdateService.java:455-464`). Buffer: a `state_order_buffer`
   row with `step_id` set, `sequence_position` = the step id, `run_id` or an empty string,
   and the expiry above (`:547-567`). Deliver: process, record the step, then release
   buffered steps in config order; each is delivered, or dead-lettered as `WRONG_PATH` if
   its path is now closed, and its row is **deleted** (`:470-477`, `:573-601`).

When a buffered step expires (`service/core/StatusUpdateService.java:493-530`, one new
transaction per task):

- Rows whose prerequisites are now met are delivered first.
- Each remaining row past its `expires_at` gets a dead-letter event `BUFFER_EXPIRED` and is
  deleted (`:637-652`). It is never delivered on timeout.
- With `stopOnTimeout` true, `last_sequence_position` is set to `99999` and **all** the
  task's remaining buffered steps, expired or not, are dead-lettered as `BUFFER_EXPIRED`
  (`:521-528`, `:540-545`). `tasks.is_dlq` is not set.
- A failure for one task is logged and retried on the next tick
  (`service/core/BufferFlushScheduler.java:73-83`).

### The scheduler

`BufferFlushScheduler` runs every `workflow.ordering.flush-interval-ms` (5000). It first
expires step rows (tasks with a row where `step_id` is set and `expires_at` has passed),
then string-list rows (`step_id` null), grouped by task and sorted by position
(`service/core/BufferFlushScheduler.java:41-67`, `:107-121`). It no longer delivers
anything on timeout. A string-list row whose handling throws is marked processed and not
retried (`:114-119`).

## Status actions: what to do when an update arrives

A list of rules decides the action. Each rule:
`name, priority, sourceFilter (ANY|KAFKA|WEBHOOK), matchConditions[{path, operator, value}],
updateState (default true), sendNotification (false), triggerRetry (false), retryConfigName`
(`service/statusaction/ActionResult.java:38-54`).

- Rules are filtered by source, sorted by priority (highest first); the first rule whose
  conditions all match wins (`service/statusaction/StatusActionResolver.java:43-51`).
- Conditions are JsonPath over the extracted fields (for example `$.status`). Operators:
  `EQUALS, NOT_EQUALS, IN, NOT_IN, CONTAINS, NOT_CONTAINS, REGEX, EXISTS, NOT_EXISTS,
  GREATER_THAN, LESS_THAN` (`service/statusaction/ConditionOperator.java:6-18`).
- No rules, or none matching: update the state only.
- Three actions exist (`service/statusaction/ActionExecutor.java:59-101`): update the state;
  trigger a retry; send a notification (not sent when a retry is triggered, except the
  retry's own notice).

## Notifying the customer

`ActionExecutor.sendNotification` to `NotificationService.notifyClient` to
`WebhookRequestProducer` (`integration/notification/WebhookRequestProducer.java:58-74`).

- One Kafka record per id in `workflow_client_configs.destination_id` (comma-separated), to
  the topic in `webhook-service.topic`. No destination: nothing is sent, silently.
- CloudEvent: `subject` = task id; extensions `destinationid` and `idempotencykey`
  (`:207-239`). `type` = `com.e5platform.workflow.task.<status in lower case>`.
- Idempotency key for task events: `workflow-<taskId>-<eventName>-<destinationId>`
  (`:279-282`). For domain events a random UUID is appended, so they never deduplicate
  (`:284-287`).
- `data`: `taskId, status, message, workflowId, workflowName, clientId, clientName`, then
  the client-visible extracted fields, `sub-tenant-id`
  (`service/statusaction/ActionExecutor.java:162-192`).
- Delivery to the customer endpoint, with retry, belongs to
  [webhook-service](../reporting/webhook-service.md), not to this service.
- **`POST /v2/webhook/availability?destination=<id>`**: an admin client tells
  webhook-service a destination is available again
  (`inbound/controller/WebhookAvailabilityController.java:43-67`).

## Retry

Only the platform submission is retried here.

- Policy: `retry_config` (strategy `FIXED|LINEAR|EXPONENTIAL|EXPONENTIAL_JITTER`, initial
  delay, maximum delay, multiplier, jitter, maximum attempts 5)
  (`domain/retry/UnifiedRetryConfig.java:33-97`).
- Queue: `retry_queue_entry` (`PENDING, PROCESSING, COMPLETED, SKIPPED`).
- Entered from a retryable platform failure at submission, or a status action with
  `triggerRetry` (`service/retry/RetryService.java:45-115`).
- Out of attempts, or no policy found: dead-letter event `RETRY_EXHAUSTED`, task marked
  exhausted and dead-lettered.
- `RetryQueueProcessor` polls every `workflow.retry.poll-interval-ms` (30 s) and resets
  entries stuck for 15 minutes (`service/core/RetryQueueProcessor.java:52-82`).

## Dead-letter events

Published to the topic in `kafka.topics.dlq` as CloudEvents
(`integration/dlq/DlqEventProducer.java:310-361`). Reasons
(`integration/dlq/DlqReason.java:12-62`): `RETRY_EXHAUSTED, SUBMISSION_REJECTED,
UPDATE_ORPHANED, UPDATE_DLQ_TASK, UPDATE_NO_ACTION, UPDATE_MISSING_EVENTNAME,
UPDATE_DUPLICATE`, and four added at 6665d83:

| Reason | Reason code in `data.reason` | When | Extra fields in `data` |
|---|---|---|---|
| `BUFFER_EXPIRED` | `BUFFER_EXPIRED` | a buffered update reached its expiry, or was still buffered when ordering stopped | `stepId` (step ordering) or `sequencePosition` (string list) |
| `ORDERING_STOPPED` | `ORDERING_STOPPED` | an ordered event arrived after `last_sequence_position` became `99999` | `sequencePosition` (the step id in step ordering), `lastProcessedPosition` |
| `UNKNOWN_STEP` | `UNKNOWN_STEP` | step ordering, the event matches no step and `stopOnUnknownEvent` is true | none |
| `WRONG_PATH` | `WRONG_PATH` | step ordering, the step cannot follow the last delivered step | `stepId`, `lastStepId` |

The four share one envelope: `taskId, clientId, correlationId, eventName`, the extra fields,
`platformStatus, reason, source, rawPayload, receivedAt`
(`integration/dlq/DlqEventProducer.java:187-260`). In step ordering `UPDATE_DUPLICATE`
carries the step id in `sequencePosition`. The raw payload is included in every update
event. The `dead_letter_queue` table exists but no code uses it.

**When the event is sent.** Every dead-letter publish in `StatusUpdateService` goes through
`AfterCommitPublisher.run` (`infrastructure/transaction/AfterCommitPublisher.java:18-32`):
with a transaction active the send is registered to run after commit, so a rollback sends
nothing; with no transaction synchronisation active (plain unit tests) it runs at once. For
expired string-list rows the transaction is the scheduler tick's
(`service/core/BufferFlushScheduler.java:42`); for expired steps it is the per-task
transaction. A send that fails after the commit is only logged
(`integration/dlq/DlqEventProducer.java:327-338`); there is no retry or outbox. The
publishes outside `StatusUpdateService` (`service/retry/RetryService.java:56`, `:77`,
`service/core/SubmissionService.java:301`) call the producer directly.

## Audit

`AuditService` publishes CloudEvents to the topic in `kafka.topics.audit-events`
(`integration/audit/AuditEventProducer.java:56-90`). Event types are the enum
`integration/audit/dto/CloudEventType.java:9-65`, all prefixed `com.e5platform.workflow.`.
Sending is asynchronous and a failure is only logged, so audit does not break a request.

## Extension points

| To add | Do this | Copy from |
|---|---|---|
| A new status | nothing in code; statuses are free text. Add a status-action rule that matches it | |
| A new kind of action | a flag on `ActionResult`, then a step in `ActionExecutor.executeActions` | `service/statusaction/ActionResult.java:18-42`, `service/statusaction/ActionExecutor.java:69-98` |
| A new audit event | an enum constant and a one-line method | `integration/audit/dto/CloudEventType.java:9-65`, `integration/audit/AuditService.java:129-132` |
| A new outbound notification | a producer method | `integration/notification/WebhookRequestProducer.java:79-156` |
| A new dead-letter reason | an enum constant and a `publish…` method; from `StatusUpdateService` call it inside `AfterCommitPublisher.run`. An ordering reason only needs a one-line method over `publishOrderingDlq` | `integration/dlq/DlqReason.java:12-62`, `integration/dlq/DlqEventProducer.java:288-305`, `:229-232`, `service/core/StatusUpdateService.java:814-815` |
| A new condition operator | the enum and the switch | `service/statusaction/StatusActionResolver.java:137-149` |

## Behaviour to know before changing this path

Facts about today's code. None has been reviewed with the owners.

1. **A repeated update is applied again.** Nothing deduplicates on the event `id`; the
   status is rewritten, a history row is added and the notification is sent again.
2. **A failing Kafka update is dropped after 3 retries.** The comment mentions a dead-letter
   queue but the handler only logs.
3. **The HTTP entry reports success even when processing fails.**
4. **Scheduled jobs are not locked.** The lock library and table are present, but nothing
   uses them, so every instance runs every job. With more than one instance a retry can be
   submitted twice.
5. **Only dead-letter events wait for the database commit.** Dead-letter publishes from
   `StatusUpdateService` are sent after commit and dropped on rollback (see "Dead-letter
   events"). `AfterCommitPublisher` is used nowhere else: customer notifications, audit
   events and the dead-letter publishes in `RetryService` and `SubmissionService` are not
   wrapped, so a rollback does not recall them.
6. **An update resolved only by entity id cannot be buffered in string-list ordering:**
   `state_order_buffer.run_id` is NOT NULL (`domain/ordering/StateOrderBuffer.java:49`) and
   the row is built with the update's run id as it is
   (`service/core/StatusUpdateService.java:340`). Step ordering stores an empty string
   instead (`:553`).
7. **`UPDATE_PROCESSED` is audited even when the update was buffered or dead-lettered** by
   either ordering path (`service/core/StatusUpdateService.java:205-206`).
8. **Unused code** that looks live: `WebhookAsyncProcessor.processAsync(UUID, …)`,
   `BufferFlushScheduler.bufferUpdate` and `getSequenceNumber`, several `AuditService`
   methods, and the config keys `retry-processor.*`. `OrderingConfigData.isStepEligible`
   and `getWaitTimeoutMs` are called only from tests at 6665d83.
9. **A buffered update that times out is lost to the customer.** With the defaults
   (`stopOnTimeout` true) one expired row stops ordering for the task: every later event
   named in the config is dead-lettered and no notification is sent for it. Nothing in this
   service replays dead-letter events.
10. **The two ordering forms treat buffer rows differently:** string-list rows are marked
    `processed`; step rows are deleted. A partial unique index allows one pending row per
    (task, step) (`src/main/resources/db/migration/V13__add_task_buffered_step.sql:14-15`).
11. **A stopped ordering has no reset in code.** No code that sets
    `last_sequence_position` back from `99999` or clears `completed_step_ids` was found in
    `src/main` at 6665d83.
