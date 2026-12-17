---
type: subsystem-detail
name: Workflow API, status updates and the asynchronous paths
owner: workflow-api
repo: e5-platform-ss-workflow-api
branch: release/v1.5.0
commit: 3ae06f0
deployed_in_qa: v1.4.2
deployment_lag: release/v1.5.0 available, v1.4.2 running
provenance: code, read in full by a survey agent on 2026-12-16; 10 citations spot-checked by a second read
verified: 2026-12-16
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

One transaction (`service/core/StatusUpdateService.java:88-189`).

1. **Extract the standard fields** with the JsonPath rules stored on the workflow whose code
   is `GLOBAL`: `taskId, runId, status, message, eventName, eventType, eventSource,
   eventTime, attempt, entityId` (`service/extraction/dto/GlobalExtractedFields.java:15-24`).
2. No task identifier, or no status: log and stop (`:104-112`). Nothing is recorded.
3. **Find the task:** by `task_id`, then by `current_run_id`, then the newest task with that
   `entity_id` (`:194-215`).
4. Not found: a dead-letter event `UPDATE_ORPHANED` and stop (`:124-137`).
5. Store any file objects described in the payload (`:149-151`).
6. Task already in dead-letter (`is_dlq`): a dead-letter event, a history row only, stop
   (`:157-170`).
7. Extract the workflow's own fields (second tier).
8. If ordering is enabled, apply ordering; otherwise process at once (`:178-184`).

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
- `tasks.last_sequence_position` when ordering is on

## Ordering

For workflows whose updates can arrive out of order.

- Config: `ordering_config` on the workflow, replaced whole by the client override. Keys:
  `enabled` (false), `statusOrder` (a list), `bufferTimeMs` (5000)
  (`service/ordering/OrderingConfigData.java:51-61`).
- Position = index of the update's **`eventName`** in `statusOrder` (case-sensitive)
  (`service/core/StatusUpdateService.java:259-302`):

  | Position | Action |
  |---|---|
  | not in the list | process now |
  | next expected | process, then drain any buffered followers |
  | ahead | park in `state_order_buffer` until `now + bufferTimeMs` |
  | behind or equal | dead-letter event `UPDATE_DUPLICATE` |

- `BufferFlushScheduler` runs every `workflow.ordering.flush-interval-ms` (5000), processes
  expired entries in order and moves the expected position forward
  (`service/core/BufferFlushScheduler.java:41-64`).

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
(`integration/dlq/DlqEventProducer.java:231-282`). Reasons
(`integration/dlq/DlqReason.java:12-42`): `RETRY_EXHAUSTED, SUBMISSION_REJECTED,
UPDATE_ORPHANED, UPDATE_DLQ_TASK, UPDATE_NO_ACTION, UPDATE_MISSING_EVENTNAME,
UPDATE_DUPLICATE`. The raw payload is included. The `dead_letter_queue` table exists but no
code uses it.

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
| A new dead-letter reason | an enum constant and a `publish…` method | `integration/dlq/DlqReason.java:12-42`, `integration/dlq/DlqEventProducer.java:209-226` |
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
5. **Kafka sends happen before the database commit;** a rollback does not recall them.
6. **An update resolved only by entity id cannot be buffered:** `state_order_buffer.run_id`
   is NOT NULL (`domain/ordering/StateOrderBuffer.java:49`).
7. **`UPDATE_PROCESSED` is audited even when the update was buffered or dead-lettered**
   (`service/core/StatusUpdateService.java:187`).
8. **Unused code** that looks live: `WebhookAsyncProcessor.processAsync(UUID, …)`,
   `BufferFlushScheduler.bufferUpdate`, several `AuditService` methods, and the config keys
   `retry-processor.*`.
