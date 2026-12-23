---
type: subsystem-detail
name: Workflow API, the data model
owner: workflow-api
repo: e5-platform-ss-workflow-api
branch: release/v1.5.0
commit: 6665d83
deployed_in_qa: v1.4.2
deployment_lag: release/v1.5.0 available, v1.4.2 running
provenance: code, read in full by a survey agent on 2026-12-16; 9 citations spot-checked by a second read
verified: 2026-12-23
---

# Workflow API: the data model

Part of [workflow-api](workflow-api.md). The service owns its own Postgres schema: 16
tables, Flyway migrations `V1` to `V13` in `src/main/resources/db/migration/`. Hibernate
runs with `ddl-auto: validate` (`src/main/resources/application.yml:28`), so an entity
field with no matching migration stops the service from starting.

Entity paths are relative to `src/main/java/com/company/workflow/`.

## Relationships

```
clients ──┐
category ─┼─< workflow_client_configs ─< tasks ─< task_status_history
workflows ┘                                 ├──< retry_queue_entry >── retry_config
                                            └──< state_order_buffer
clients ─< client_partner_relation >─ partners
file_objects ─< file_download_log
```

`file_objects` has no foreign key to clients or workflows; access is held in two
comma-separated text columns.

## Tables

| Table | Purpose | Entity | Written by code? |
|---|---|---|---|
| `clients` | API clients; `is_admin` added in V11 | `domain/client/Client.java:27` | no, data is loaded outside the service |
| `category` | maps a URL path (`full_path`) to a category | `domain/category/Category.java:25` | no |
| `workflows` | workflow template and its default configs; the row with code `GLOBAL` holds the shared extraction rules | `domain/workflow/Workflow.java:29` | only by migrations V3, V10 |
| `workflow_client_configs` | binds client + category + workflow, with overrides | `domain/workflowconfig/WorkflowClientConfig.java:38` | no |
| `tasks` | one submission | `domain/task/Task.java:18` | yes |
| `task_status_history` | append-only trail of status changes | `domain/task/TaskStatusHistory.java:15` | yes |
| `retry_config` | named retry policies | `domain/retry/UnifiedRetryConfig.java:13` | no |
| `retry_queue_entry` | scheduled retry attempts | `domain/retry/UnifiedRetryQueueEntry.java:16` | yes |
| `state_order_buffer` | updates parked until their turn | `domain/ordering/StateOrderBuffer.java:18` | yes |
| `file_objects` | metadata and access rules for a stored file | `domain/file/FileObject.java:16` | yes |
| `file_download_log` | one row per download | `domain/file/FileDownloadLog.java:12` | yes |
| `partners` | partner organisations | `domain/partner/Partner.java:23` | no |
| `client_partner_relation` | (partner, sub-tenant) to client | `domain/clientpartnerrelation/ClientPartnerRelation.java:29` | no |
| `dead_letter_queue` | defined in V1, **not used** (no entity, no reference) | none | no |
| `file_allowed_content_types` | defined in V1, **not used** | none | no |
| `shedlock` | defined in V1, **not used** (no lock annotation anywhere) | none | no |

## Columns of the tables a feature usually touches

### `tasks` (`V1__init.sql:156-184`, plus V2, V5, V7, V13)

| Column | Type | Notes |
|---|---|---|
| `id` | BIGSERIAL, primary key | internal; history rows reference this |
| `task_id` | UUID, NOT NULL, unique | the id callers see |
| `workflow_client_config_id` | UUID, NOT NULL, FK | |
| `correlation_id` | UUID, NOT NULL | not unique; not used to detect repeats |
| `current_run_id` | varchar(255) | the platform's run id |
| `status` | varchar(50), nullable | free text; NULL at creation |
| `request_payload` | JSONB | what the caller sent |
| `transformed_input` | JSONB (V2) | what was sent to the platform |
| `current_payload` | JSONB | latest payload shown on GET; overwritten by each update |
| `retry_count` | int, default 0 | |
| `is_exhausted`, `is_dlq` | boolean, default false | with `exhausted_at`, `dlq_at` |
| `last_error_message` | varchar(2000) | |
| `last_sequence_position` | int | used by ordering: the last position (string list) or the last delivered step id (step graph); `99999` means ordering has stopped for the task (`service/core/StatusUpdateService.java:83`) |
| `completed_step_ids` | JSONB, nullable (V13) | step ids already delivered, step-graph ordering only; a list of integers (`domain/task/Task.java:135-137`) |
| `sub_tenant_id` | varchar(255) (V5), indexed | set when a partner submits |
| `entity_id` | varchar(255) (V7) | `DOMAIN_EVENTS` mode; **no index, no unique constraint** |
| `created_at`, `updated_at`, `created_by` | | |

### `workflows` (`V1__init.sql:63-87`, plus V8, V12)

`workflow_code` (unique), `workflow_name`, `platform_workflow_id`, `is_active`,
`schema_version`, `wf_variant_name`, `wf_config_version` (V8), and the JSONB defaults:
`validation_schema`, `transformation_schema`, `extraction_config`, `status_action_config`,
`ordering_config`, `neos_context_config` (V12), `metadata`.

### `workflow_client_configs` (`V1__init.sql:107-138`, plus V6, V12)

`workflow_id`, `client_id`, `category_id` (FKs), `destination_id` (varchar(500),
comma-separated webhook destinations), `function_mode` (`TASK_EVENTS` default or
`DOMAIN_EVENTS`, CHECK constraint, V6), `is_active`, and the JSONB overrides:
`validation_override`, `transformation_override`, `extraction_override`,
`status_action_override`, `ordering_override`, `neos_context_override` (V12).

Unique: (client, category, workflow). A partial unique index allows only one **active**
config per (client, category) (`V1__init.sql:136-138`).

### `state_order_buffer` (`V1__init.sql:254-268`, plus V13)

`task_id`, `run_id` (NOT NULL), `status_value`, `sequence_position`, `source`,
`raw_payload` JSONB, `received_at`, `expires_at`, `processed`, `created_at`, and `step_id` INT, nullable (V13): the step
id for step-graph ordering, NULL for string-list rows (`domain/ordering/StateOrderBuffer.java:69-70`).
V13 also adds two partial indexes over rows with `processed = false AND step_id IS NOT
NULL`: `idx_buffer_step_expires` on `expires_at`, and the **unique**
`uq_buffer_task_pending_step` on (`task_id`, `step_id`), so a task holds at most one
pending row per step (`src/main/resources/db/migration/V13__add_task_buffered_step.sql:11-15`).
How the rows are used is in [workflow-api-status-updates](workflow-api-status-updates.md).

### `task_status_history` (`V1__init.sql:201-213`)

`task_id` (BIGINT, FK to `tasks.id`, cascade), `status` varchar(50), `message` varchar(500),
`run_id`, `payload` JSONB, `created_at`, `created_by`.

### `clients` (`V1__init.sql:18-30`, V11)

`id` UUID (no database default), `client_id` varchar(255) unique (the id in the token),
`client_name`, `is_active`, `is_admin` (NOT NULL default false, V11).

### `client_partner_relation` (V4, V9)

`client_id`, `partner_id`, `sub_tenant_id`. Two unique constraints: (client, partner) from
V4 and (partner, sub_tenant) from V9. V9's comment says it replaces the first, but it only
adds the second, so a partner can be linked to a given client only once.

JSONB columns map to `Map<String, Object>` (or a list of maps) through the hypersistence
`JsonType` (`domain/workflow/Workflow.java:58-102`). Their shapes are in
[workflow-api-submission-flow](workflow-api-submission-flow.md).

## Migration conventions

- File name `V<next number>__<snake_case_description>.sql`. The next one is **V14**.
- New columns: `ALTER TABLE … ADD COLUMN IF NOT EXISTS …` and a `COMMENT ON COLUMN`
  (the style of V8, V11, V12). V13 (`V13__add_task_buffered_step.sql`) uses plain
  `ADD COLUMN` without `IF NOT EXISTS`.
- Data changes: `INSERT … ON CONFLICT (…) DO UPDATE` with the JSON in a dollar-quoted
  literal cast to `jsonb` (V3, V10).
- Flyway runs at start-up (`src/main/resources/application.yml:35-38`).
- There is no MapStruct; mapping is hand-written.

## Repository conventions

- Spring Data `JpaRepository` interfaces in the same package as the entity.
- Derived methods or JPQL `@Query` text blocks, `JOIN FETCH` for lazy associations
  (`domain/workflowconfig/WorkflowClientConfigRepository.java:28-37`).
- One custom implementation: `domain/task/TaskRepositoryImpl.java` builds native SQL for
  `POST /v2/tasks`. It lists columns by hand and maps results by position (`:82-102`,
  `:247-256`), so a new column returned there needs both edited. It also holds
  `lockForOrdering`, a pessimistic-write refresh of a task row used by step ordering
  (`domain/task/TaskRepositoryImpl.java:47-50`).
- No Specification or Criteria API.

## Facts to know before changing the schema

1. `tasks.entity_id` is looked up but not indexed, and a lookup that expects one row can
   find several (`domain/task/TaskRepository.java:32-50`).
2. `TaskStatusHistory.status` is declared not-null in the entity
   (`domain/task/TaskStatusHistory.java:40`) while the column is nullable and task creation
   writes NULL. Not run; effect unconfirmed.
3. The task query's "started" and "completed" times key on status words (`SUCCESS`,
   `PROCESSING`) that the service does not define (`domain/task/TaskRepositoryImpl.java:76-79`).
4. No migration creates rows in `clients`, `category`, `workflow_client_configs` or
   `retry_config`; a new environment needs them loaded by other means.
5. The repository's `docs/TSD.md` describes an older schema (for example a UUID primary key
   on tasks, and only V1). Trust the migrations.
