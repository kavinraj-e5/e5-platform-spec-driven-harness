---
type: subsystem-detail
name: Workflow API, the submission pipeline
owner: workflow-api
repo: e5-platform-ss-workflow-api
branch: release/v1.5.0
commit: 3ae06f0
deployed_in_qa: v1.4.2
deployment_lag: release/v1.5.0 available, v1.4.2 running
provenance: code, read in full by a survey agent on 2026-12-16; 12 citations spot-checked by a second read
verified: 2026-12-16
---

# Workflow API: the submission pipeline

What happens from `POST <category path>` to the `202` response. Part of
[workflow-api](workflow-api.md). What happens afterwards is in
[workflow-api-status-updates](workflow-api-status-updates.md); tables are in
[workflow-api-data-model](workflow-api-data-model.md).

Paths below are relative to `src/main/java/com/company/workflow/`.

## The flow

| # | Step | Where | Writes | If it fails |
|---|---|---|---|---|
| 0 | Authenticate, resolve client, category and config from the URL and token; store a `WorkflowSecurityContext` | `infrastructure/filter/JwtAuthenticationFilter.java:102`, `:385` | nothing | 401 (bad token) or 403 (unknown client, category, scope or config). "Not found" is returned as 403 on purpose. No task row |
| 1 | Controller binds the body to `WorkflowSubmitRequest` and calls the service | `inbound/controller/SubmissionController.java:66`, `:82` | nothing | |
| 2 | Load workflow, category and client by id; choose `correlationId` (from the body, else a new UUID) | `service/core/SubmissionService.java:96-127` | nothing | `IllegalStateException`, 500, no task row |
| 3 | Choose the payload by `function_mode`: `TASK_EVENTS` uses `taskPayload`; `DOMAIN_EVENTS` uses every other top-level key of the body | `service/core/SubmissionService.java:135-141`, `inbound/controller/dto/WorkflowSubmitRequest.java:41,54-57` | nothing | |
| 4 | Validate the payload against the JSON schema | `service/core/SubmissionService.java:144-165`, `service/schema/SchemaService.java:95` | an audit event | 400 `VALIDATION_ERROR`, no task row |
| 5 | `DOMAIN_EVENTS` only: build the NEOS context and ask NEOS for an entity id | `service/core/SubmissionService.java:169-190` | nothing | NEOS's own status and code, or 502 `NEOS_ID_GENERATION_ERROR`. No task row |
| 6 | Create the task | `service/core/SubmissionService.java:200`, `service/task/TaskService.java:47-71` | `tasks` row (status NULL), `task_status_history` row "Task created" | |
| 7 | Transform the payload; store it | `service/core/SubmissionService.java:225-250`, `service/task/TaskService.java:115` | `tasks.transformed_input` | mapping errors are recorded and audited, not fatal. An unexpected runtime error rolls back the task and returns 500 |
| 8 | Call the platform (`StartWorkflow`) | `service/core/SubmissionService.java:253-254` | nothing | see "When the platform call fails" |
| 9 | Record success | `service/core/SubmissionService.java:256-278` | `tasks.status = QUEUED`, `current_run_id`, `current_payload`, a history row | |
| 10 | Respond `202` with `Location: <request path>/{taskId}` | `inbound/controller/SubmissionController.java:96-105` | | |

The whole of steps 2 to 9 is one database transaction
(`@Transactional(noRollbackFor = PlatformSubmissionException.class)`,
`service/core/SubmissionService.java:96`). The platform HTTP call happens inside it.

### The response body

Built by `service/task/TaskMapper.java:28-55`:
- `TASK_EVENTS`: `{taskId, taskName, createdAt, status}` (status in lower case)
- `DOMAIN_EVENTS`: `{entityId, type: "e5.entity.<taskName>.CREATED", time, source}`

### When the platform call fails

| Kind | What the code does | Caller gets |
|---|---|---|
| Retryable (circuit open, bulkhead full, timeout, HTTP 5xx, I/O error, most GraphQL errors) | status `QUEUED` with "Queued for retry"; `RetryService.queueForRetry`; task row kept (`service/core/SubmissionService.java:287-292`) | `202` with `{taskId, status: "QUEUED", message, correlationId, timestamp}` (`infrastructure/exception/GlobalExceptionHandler.java:38-50`) |
| Not retryable (HTTP 4xx, unparseable response, GraphQL code `VALIDATION_ERROR`, `WORKFLOW_NOT_FOUND`, `UNAUTHORIZED`) | status `SUBMISSION_REJECTED`; `is_dlq = true`; a dead-letter event (`service/core/SubmissionService.java:294-309`) | `422 PLATFORM_ERROR` with `{taskId, taskStatus}` in metadata |

## How a request finds its configuration

1. **Client.** From the token: a configurable claim, then `azp`, then `sub`
   (`infrastructure/filter/JwtAuthenticationFilter.java:477-500`); must be an active row in `clients`.
2. **Partner acting for a client.** With header `X-Sub-Tenant-ID`, the principal must be a
   partner, and exactly one `client_partner_relation` row for (partner, sub-tenant) decides
   the effective client. Zero or several rows give 403
   (`infrastructure/security/SubTenantPrincipalResolver.java:48-81`).
3. **Category.** `POST`: the full request path must equal `category.full_path`. `GET`: the
   last path segment is the task id and the rest is the category path
   (`infrastructure/filter/JwtAuthenticationFilter.java:332-354`, `:412-429`).
4. **Scope.** `workflow:submit` for POST, `workflow:read` for GET
   (`infrastructure/filter/JwtAuthenticationFilter.java:436-438`).
5. **Config.** The one active `workflow_client_configs` row for (client, category), with an
   active workflow and client (`domain/workflowconfig/WorkflowClientConfigRepository.java:28-37`).
   A partial unique index guarantees at most one (`V1__init.sql:136-138`).

## Configuration: workflow default, then client override

Every per-workflow behaviour is a JSON column on `workflows`, with an override column on
`workflow_client_configs`. This is the pattern to copy for a new option.

| Config | Default column / override column | Merge rule | Where |
|---|---|---|---|
| Validation schema | `validation_schema` / `validation_override` | override replaces the whole schema | `service/schema/SchemaService.java:79-83` |
| Transformation | `transformation_schema` / `transformation_override` | override replaces the whole | `service/transformation/TransformationService.java:74-95` |
| Ordering | `ordering_config` / `ordering_override` | override replaces the whole | `service/config/ConfigMergeService.java:103-117` |
| Extraction | `extraction_config` / `extraction_override` | merged item by item, keyed by `field`; override wins | `service/config/ConfigMergeService.java:37-60` |
| NEOS context | `neos_context_config` / `neos_context_override` | merged item by item, keyed by `field` | `service/config/ConfigMergeService.java:88-98` |
| Status actions | `status_action_config` / `status_action_override` | merged by `name`; for the HTTP source a third level comes from the property `workflow.platform.status-action-configs` | `service/config/ConfigMergeService.java:65-83` |
| Function mode | `workflow_client_configs.function_mode` (`TASK_EVENTS` default, or `DOMAIN_EVENTS`) | client config only | `domain/workflowconfig/FunctionMode.java:3-6` |

Shapes:
- extraction: `{"kafka": [rule], "webhook": [rule]}`; a rule is
  `{field, path, required, defaultValue, transform, clientVisible, alias}`
  (`service/extraction/ExtractionRule.java:23-31`)
- NEOS context: `[{field, path, transform?, defaultValue?}]`
- transformation: `{"mappings": [{source, target, transform?, args?, condition?}], "defaults": {path: value}, "remove": [path]}`
  (`service/transformation/TransformationConfig.java:72-114`)

## Validation

- networknt JSON Schema, Draft-07 (`service/validation/JsonSchemaValidator.java:234-239`).
- The schema is read from the database and compiled on every request; there is no cache.
- No schema, or an empty one, means no validation.
- A stored schema that does not compile is reported to the caller as a 400 on path `$`
  (`service/validation/JsonSchemaValidator.java:251-255`).
- Errors reach the caller as `validationErrors[{field, message, rejectedValue}]`;
  `rejectedValue` is always null (`infrastructure/exception/ValidationException.java:35-39`).

## Transformation

Order: attachments first, then the configured transformation
(`service/transformation/TransformationService.java:50-65`).

- **Attachments** (`service/transformation/AttachmentUrlTransformer.java:54-76`): for each item
  of the top-level `attachments[]`, a `url` that points at a file object is replaced by an
  encoded token describing where the file is stored. If anything fails the URL is left as it
  was. There is no per-workflow switch.
- **Mappings, defaults, remove** (`service/transformation/PayloadTransformer.java:35-53`):
  `source` is JsonPath; `target` is a simple dotted path with no array support; `condition`
  supports only `$.path == 'value'`. Transforms: `multiply, divide, uppercase, lowercase,
  trim, tostring`. A mapping copies; it does not remove the source.

## The platform hand-off

- GraphQL mutation `StartWorkflow`, variables `workflowName, clientName, variantName,
  configVersion, taskId, input, entityId`; returns `workflowRunId`
  (`integration/platform/PlatformGraphQLClient.java:37-66`, `:128-136`).
- `workflowName` sent to the platform is `workflows.workflow_code`
  (`service/core/SubmissionService.java:124`).
- OAuth2 client-credentials token, cached; a 401 clears it and retries once
  (`integration/platform/PlatformOAuth2TokenService.java:61-101`, `integration/platform/PlatformGraphQLClient.java:108-112`).
- Bulkhead, circuit breaker and time limit wrap the call
  (`integration/platform/ResilientPlatformClient.java:34-103`). Defaults: connect 5 s, read
  30 s, 25 concurrent calls, circuit opens at 50% failures over 10 calls
  (`integration/platform/PlatformConfig.java:30-35`, `:107-161`). There is no in-call retry.

## Reading a task

- **`GET <category path>/{id}`** (`inbound/controller/SubmissionController.java:137`,
  `service/core/SubmissionService.java:323-346`): by `task_id`, or by `entity_id` in
  `DOMAIN_EVENTS` mode, always limited to the caller's client. Returns `taskId|entityId,
  status, currentRunId, retryCount, isExhausted, isDlq, lastErrorMessage, payload,
  createdAt, updatedAt`.
- **`POST /v2/tasks`** (`inbound/controller/TaskQueryController.java:42-74`,
  `service/task/TaskQueryService.java:40-137`): admin clients only. Body: `client`,
  `workflow`, `taskId`, `status[]`, `dateRange{from,to}`, `pageNumber` (default 1),
  `pageSize` (1 to 100, default 10). Either `taskId`, or both `client` and `workflow`. Range
  at most 30 days; default is the last 30 days. Native SQL in
  `domain/task/TaskRepositoryImpl.java:41-279`.

## Behaviour to know before changing this path

Facts about today's code. None has been reviewed with the owners.

1. **No protection against a repeated submission.** Nothing checks `correlation_id` or the
   payload; each POST creates a task.
2. **The retry path does not rebuild the request.** The retry sends the original payload,
   not the transformed one, and leaves out `workflowName`, `clientName`, `variantName` and
   `configVersion`, which the mutation declares as required
   (`service/core/RetryQueueProcessor.java:97-107`). After a successful retry the task's run
   id and status are not updated (`:111-114`).
3. **The default retry policy row is not created by any migration.** `RetryService` looks
   for a `retry_config` named `conservative` (`service/retry/RetryService.java:28`). If the
   row is absent the task goes to dead-letter while the caller has already been told
   "queued for retry". Whether deployed databases have the row is unknown.
4. **Validation failures return 400;** the API annotations say 422
   (`inbound/controller/SubmissionController.java:78`).
5. **The platform call is inside the database transaction** (up to 30 s with a connection held).
6. **`/v2/tasks` reads run id and correlation id from the transformed payload**, not from
   their columns, so they are usually empty (`domain/task/TaskRepositoryImpl.java:246-248`).
7. **In `DOMAIN_EVENTS` mode, reserved top-level keys are lost from the payload:**
   `taskPayload, correlationId, workflowName, clientName, variantName, configVersion`
   (`inbound/controller/dto/WorkflowSubmitRequest.java:37-57`).
8. **The scope check is a substring match** (`infrastructure/filter/JwtAuthenticationFilter.java:536`).
9. **The repository's own `CLAUDE.md` describes the NEOS call incorrectly** for this commit
   (it says GET; the code does POST in `DOMAIN_EVENTS` mode, `integration/neos/NeosClient.java:42-68`).
