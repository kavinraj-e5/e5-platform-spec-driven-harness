---
type: platform-thinking
name: How the platform's consumer-facing surfaces behave today
provenance: code, read at the checked-out release on 2026-12-14 by a survey agent; 13 citations spot-checked by a second read
status: line numbers move with releases; re-read the code before relying on one
not_surveyed: app-sdk, non-rpa-worker-core
verified: 2026-12-14
---

# Current conventions

Use this page for rule 6 in [principles](principles.md): a new capability should look like
the surfaces that already exist. It records patterns, not features. Where two surfaces
disagree, follow the pattern marked **prefer** and do not add a third variant.

This page describes what the code does today. It is not a statement that every pattern is
good. The gaps against the principles are listed at the end; do not copy a gap.

## Per surface

### interface (GraphQL, for Neos and support). Repo `subsystems/interface`

| Topic | Convention | Evidence |
|---|---|---|
| Operation names | camelCase verb phrases | `mutation.graphqls:2-21` |
| Input | newer mutations take one `input:` object; older ones take named arguments. **Prefer** one input object | `mutation.graphqls:2-6` |
| Addressing | a deployment is addressed by `deploymentVersionId`, an app by `appName` | `mutation.graphqls:2` |
| Choices | UPPER-case enums for actions and modes | `task.graphqls:13,91,133,170` |
| Validation | Bean Validation on the request object at the controller, plus custom validators | `TaskController.java:67-103`, `validation/validator/*` |
| Result of a long action | the mutation returns `TaskResponse{taskName, taskId}`; the caller polls `taskStatus(taskId)`. "QUEUED" means accepted, not done | `task.graphqls:25,119`, `TaskManagerHelperImpl.java:486-487` |
| Repeat and overlap | no request key. A request that overlaps a running action, or asks for the state already in place, is rejected with a reason | `TaskManagerHelperImpl.java:183-193`, `ScaleAppWorkerServiceImpl.java:132-149` |
| Version gate | a feature that needs a minimum library version is checked before the task is created | `ScaleAppWorkerServiceImpl.java:39-40,100` |
| Defaults | a missing optional choice takes the safer value; page size defaults to 10 | `TaskManagerHelperImpl.java:354-357`, `application.yml:36` |
| Errors | two styles: GraphQL `errors[]` with `extensions.errorCode` (400, 404, 500), or a normal response with `status: FAILED` and `reason` | `GraphQLExceptionResolver.java:24-56`, `ScaleAppWorkerServiceImpl.java:81,96` |
| Who can call | any token with a valid issuer and audience. No roles or per-team checks | `SecurityConfig.java:30-31`, `AudienceValidator.java:19` |

### workflow-api (REST, for systems that submit work). Repo `subsystems/workflow-api`

| Topic | Convention | Evidence |
|---|---|---|
| Paths | versioned: `/v1/**`, `/v2/...` | `TaskQueryController.java:29` |
| Validation | authorisation in a filter; payload against a JSON schema; query limits on the request object | `JwtAuthenticationFilter.java:213-229`, `SubmissionService.java:144-165`, `TaskQueryRequest.java:63-71` |
| Limits | rate limit per client (default 100 per second, burst 200); page size 1 to 100; date range at most 30 days | `RateLimitProperties.java:20-30`, `TaskQueryRequest.java:69-71`, `TaskQueryController.java:129-132` |
| Result of a long action | `202` with a `Location` header; the caller reads status there | `SubmissionController.java:96-105` |
| Errors | one object: `code` (enum name), `message`, `details`, `correlationId`, `timestamp`, `status`, `path`, `validationErrors[]`. **Prefer** this shape for any new API error | `ErrorResponse.java:16-21`, `ErrorCode.java:6-55` |
| Over the limit | `429` with `Retry-After` and `X-RateLimit-*` headers | `RateLimitFilter.java:36-39,131-133` |
| Who can call | scopes by action (`workflow:submit`, `read`, `update`, `delete`); separate scopes for internal endpoints; an admin flag | `JwtAuthenticationFilter.java:436-438,505-512`, `InternalFileController.java:50,79` |

### platform-core (SDK, for workflow developers). Repo `workflow-development/workflow-library/platform-core`

| Topic | Convention | Evidence |
|---|---|---|
| How a developer declares things | annotations (`@E5...`) with defaults for optional attributes | `E5FunctionBlock.java:15-20` |
| Validation | at compile time by annotation processors, with a message that says what to change | `E5FunctionBlockProcessor.java:74,117-120`, `E5AggregatorProcessor.java:146-148` |
| Configuration | loaded at start-up; some checks run at load (priority range, unique names, per-app JSON schema) | `ConfigsLoader.java:303-306,643-647`, `PriorityNormalizer.java:57,61` |
| Defaults | a missing numeric option becomes 0 or null | `ConfigsLoader.java:145-163,186` |
| Errors | an enum of code and message; codes follow `E5_PLATFORM_<AREA>_<OPERATION>_SE_NNN` | `E5ErrorMessages.java:47`, `E5Exception.java:28-40` |

### rf-fb-worker-core (library, for app developers). Repo `app-development/app-library/rf-fb-worker-core`

| Topic | Convention | Evidence |
|---|---|---|
| What the developer supplies | named Robot keywords the library calls at fixed points; the library owns the task loop | `api/decorators.py:127,138,158` |
| Naming | file-name prefixes enforced by lint rules | `rules/__init__.py:12-47` |
| Errors | the developer reports a business error with a structured code through a keyword; the library formats the reply | `api/keywords.py:233-259` |
| Configuration | environment variables, with defaults | `conf/settings.py:22-41` |

### workflow-config and devops-pipeline (for workflow teams and DevOps). Repo `platform-delivery/*`

| Topic | Convention | Evidence |
|---|---|---|
| Config levels | common, env, workflow, variant, tenant, version; later overrides earlier; lists merge by `name` | `merge_configs.py:8-41,85-120` |
| Config keys | camelCase | `libs/deployment-config-generator/utils.py:846-875` |
| Pipeline parameters | UPPER_SNAKE, each with a pattern and a failure message | `deployment/Jenkinsfile:6-54` |
| Validation | a business-rule failure raises `ConfigValidationError`, exit code 10, and the pipeline reports it as a config-validation stage failure before anything is deployed | `config_validation.py:3-9`, `Jenkinsfile-safe-deployment:163-171` |
| Version gates | a feature is enabled only when the library versions meet a stated minimum, with a message naming the feature | `libs/deployment-config-generator/utils.py:397-423,483-509,578` |
| Dangerous actions | production has its own pipeline; destructive jobs need a person to approve | `Jenkinsfile-prod:41`, `house-keeping/Jenkinsfile-terminate-workfow-run:85` |

## Patterns to follow in a new design

1. Address a deployment by `deploymentVersionId` and an app by `appName`.
2. A long action returns an id at once; the result is read from a status operation.
3. Reject at the entry point, before a task is created or anything is deployed.
4. Reject an action that overlaps one already running, and say which one.
5. Gate a feature on the library version and name the feature in the message.
6. A wrong configuration fails the pipeline at the validation stage, not at run time.
7. Lists that page have a default size and a maximum; time ranges have a maximum.
8. Enumerated choices are UPPER-case enums, not free text.

## Where surfaces disagree today

Pick the **preferred** form in new work. Do not change existing behaviour as a side effect;
raise it.

| Idea | Variants found | Prefer |
|---|---|---|
| The client | `tenantName`, `clientName`, `CLIENT_NAME` (`task.graphqls:104,139`, `WorkflowSubmitRequest.java:50`, `Jenkinsfile:14`) | owner decision |
| Id casing | `deploymentVersionId` and `deploymentVersionID`; `webhookId` and `webhookID` (`mutation.graphqls:2,5`, `query.graphqls:2`, `event.graphqls:19`) | `...Id` |
| Error shape | GraphQL numeric `errorCode`; `FAILED` + `reason`; REST `ErrorResponse`; two other bodies inside workflow-api (`JwtAuthenticationFilter.java:565-567`, `RateLimitFilter.java:129-135`) | owner decision per surface |
| Error codes | `E5_PLATFORM_..._SE_001`, `E5.X.E0001`, `FB001` (`E5ErrorMessages.java:47`, `settings.py:19`, `fb_exceptions.yaml:4`) | owner decision |
| Date format | `yyyy-MM-dd HH:mm:ss` and ISO-8601 (`WorkflowRunsRequestValidator.java:58`, `TaskQueryRequest.java:81`) | ISO-8601 |
| Run status words | `IN_PROGRESS`, `YET_TO_START` and `INPROGRESS`, `STARTED`, `QUEUED` (`query.graphqls:90-94`, `TaskQueryController.java:141`) | owner decision |
| Same option, two spellings | `maximumAttempts` and `maximumAttempt` (`ConfigsLoader.java:145,812-820`) | `maximumAttempts` |
| Required or defaulted | an option the pipeline requires is defaulted to 0 by the runtime (`libs/deployment-config-generator/utils.py:859`, `ConfigsLoader.java:146`) | required, checked in both places |
| A rule checked in one place only | priority minimum is checked at load but not by the pipeline (`PriorityNormalizer.java:57`, `credential_sharing.py:401`) | check in the pipeline too |

## Gaps against the principles (do not copy)

Each is a fact about today's code, listed so a new design does not repeat it. None has
been reviewed with the owners; treat them as findings, not decisions.

- **Rule 1, bounds:** some numeric inputs have a minimum but no maximum, and one list
  operation passes `limit` through with no cap (`ScaleAppWorkerRequest.java:21-29`,
  `DeploymentServiceImpl.java:112-113`).
- **Rule 1, who may call:** `interface` has no role or team check beyond a valid token
  (`SecurityConfig.java:30-31`).
- **Rule 1, a way around:** an action that is bounded and guarded through the API can also
  be run through a house-keeping pipeline job with no such checks
  (`house-keeping/Jenkinsfile-scale-pod:5-22`).
- **Rule 7, fail early:** some operations validate nothing at the entry point
  (`WebhookController.java:41`, `InfraOpsController.java:23`); the app library logs a
  request-schema failure and continues (`api/validators.py:51-65`).
- **Rule 5, defaults:** a missing numeric option silently becomes 0
  (`ConfigsLoader.java:145-163`).
- **Rule 8, repeats:** no surface accepts a request key; a retried submission is not
  recognised as a repeat.
- **Rule 7, config checks:** the config repository's CI calls a validator script that is
  not in the repository (`validate.yaml:36`).

## Not confirmed

- Whether class-level validation annotations are enforced on live GraphQL requests; a code
  comment says they are not and a schema comment says they are
  (`ScaleAppWorkerServiceImpl.java:72-85`, `scale_worker.graphqls:26`). Not run.
- No deprecated fields were found in the GraphQL schemas, and no rate limit in `interface`.
