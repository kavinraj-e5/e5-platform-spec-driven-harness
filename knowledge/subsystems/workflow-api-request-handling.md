---
type: subsystem-detail
name: Workflow API, how a request is handled: filters, security, limits, errors
owner: workflow-api
repo: e5-platform-ss-workflow-api
branch: release/v1.5.0
commit: 3ae06f0
deployed_in_qa: v1.4.2
deployment_lag: release/v1.5.0 available, v1.4.2 running
provenance: code, read in full by a survey agent on 2026-12-16; 8 citations spot-checked by a second read
verified: 2026-12-16
---

# Workflow API: how a request is handled

Part of [workflow-api](workflow-api.md). The endpoint list and the three security gates are
in [workflow-api-rest-api](workflow-api-rest-api.md); this page explains the order things
happen in and what the caller gets back.

Paths are relative to `src/main/java/com/company/workflow/`.

## The filter chain, in order

| Order | Filter | What it does | Rejects with |
|---|---|---|---|
| 1 | `CorrelationIdFilter` (`infrastructure/filter/CorrelationIdFilter.java:30-70`) | reads `X-Correlation-ID` or creates one; puts it in the log context and the response header | never |
| 2 | `DomainRoutingFilter` (`infrastructure/filter/DomainRoutingFilter.java:29-116`) | file paths only: must come through the blob host | 404 |
| 3 | `JwtAuthenticationFilter` (`infrastructure/filter/JwtAuthenticationFilter.java:60`) | checks the token, resolves the client, and builds the `WorkflowSecurityContext` | 401, 403 |
| 4 | `RateLimitFilter` (`infrastructure/filter/RateLimitFilter.java:32`) | token bucket per client config | 429 |
| 5 | Spring Security chain (`infrastructure/security/SecurityConfig.java:65-111`) | decodes the token again, applies path rules and `@PreAuthorize` | 401, 403 |
| 6 | controller | reads `WorkflowSecurityContext.requireContext()` | |

Filter 3 skips these path prefixes: `/actuator/`, `/v2/internal/`, `/v2/core/`, `/v1/`,
`/health`, `/v3/api-docs`, `/swagger-ui` (`:171-179`).

## Two kinds of path

This decides how a new endpoint is secured.

| Kind | Example | How the caller is authorised |
|---|---|---|
| **Dynamic** (served by the catch-all `SubmissionController`) | `POST /<category path>` | client from the token, category from the URL, scope `workflow:submit` or `workflow:read`, one active config. Full context |
| **Fixed** (any other controller, not on the skip list) | `POST /v2/tasks`, `POST /v2/webhook/availability`, `POST /v2/webhooks/platform` | only a client with `clients.is_admin = true` gets a (minimal) context (`:268-306`). Anyone else falls through to the category lookup and gets 403 |
| **Skipped** | `/v2/internal/**`, `/v1/**` | filter 3 does nothing; `/v2/internal` relies on `@PreAuthorize` scopes, `/v1` on a hand-written check. No rate limit |

## The security context

`infrastructure/security/WorkflowSecurityContext.java:40-55`, a thread-local, cleared after
each request. Fields: `externalClientId`, `subject`, `correlationId`, `category`, `client`,
`workflow`, `clientConfig`, `isAdmin`, `subTenantId`, `authenticatedViaPartner`,
`extractedTaskIdentifier`. For an admin on a fixed path, `category`, `workflow` and
`clientConfig` are empty.

Tokens are RS256 JWTs checked for signature, issuer and audience
(`infrastructure/filter/TokenValidationService.java:99-119`).

## Rate limiting

- Token bucket (Bucket4j), one token per request; default 100 per second, burst 200
  (`infrastructure/ratelimit/RateLimitProperties.java:20-30`).
- Key: the client config id; for admin contexts, the client id.
- Buckets live in memory in each pod (`infrastructure/ratelimit/RateLimitService.java:31`).
- **There is no per-client setting.** Every client gets the global default
  (`infrastructure/ratelimit/RateLimitService.java:124-137`), and no table has a rate-limit
  column.
- Response headers: `X-RateLimit-Limit`, `X-RateLimit-Remaining`, `X-RateLimit-Reset`; on
  refusal `Retry-After` (`infrastructure/filter/RateLimitFilter.java:103-116`).

## Errors

The standard body is `ErrorResponse` (`infrastructure/dto/ErrorResponse.java:21-73`):
`code, message, details, correlationId, timestamp, status, path, validationErrors[], metadata`.
`code` is the name of an `ErrorCode` enum constant (`common/constants/ErrorCode.java:9-55`).

To return an error from new code, **throw**; do not build a response. The advice
(`infrastructure/exception/GlobalExceptionHandler.java`) maps:

| Throw | Status | Code |
|---|---|---|
| `ValidationException` (with field errors) | 400 | `VALIDATION_ERROR` |
| bean-validation failure on `@Valid` body | 400 | `VALIDATION_ERROR` |
| wrong type in path or query | 400 | `INVALID_FORMAT` |
| unreadable JSON | 400 | `MALFORMED_JSON` |
| missing header | 400 | `MISSING_HEADER` |
| `ForbiddenException` | 403 | `AUTHORIZATION_FAILED` |
| `@PreAuthorize` refusal | 403 | `INSUFFICIENT_PERMISSIONS` |
| `ResourceNotFoundException` | 404 | `RESOURCE_NOT_FOUND` |
| `WorkflowApiException(errorCode, httpStatus, details)` | as given | as given |
| `PlatformSubmissionException`, not retryable | 422 | `PLATFORM_ERROR` |
| `PlatformSubmissionException`, retryable | **202** with a small map body | none |
| anything else | 500 | `INTERNAL_ERROR` |

Bodies that do **not** use the standard shape:
- filter 3: `{"code": "401" | "403", "message": fixed text}`
  (`infrastructure/filter/JwtAuthenticationFilter.java:547-568`)
- filter 4: `{status, error, message, retryAfterMs, timestamp}`
- the file controller: `{code, message}`
- the platform webhook endpoint: `{status, message, timestamp}`

## Observability

- Correlation id in and out by header; the only value in the log context.
- No custom metrics; the standard HTTP server metrics and a Prometheus endpoint.
- Logs are `key=value` through Lombok `@Slf4j`.
- Health: `/actuator/health` (liveness and readiness groups) and `/app/health`.

## Facts to know before adding an endpoint

1. **A new fixed path is admin-only by default,** because of how filter 3 works. To open it
   to ordinary clients you must change the filter, or put it under the dynamic controller.
2. **Category, client or config not found gives 403,** not 404, on dynamic paths.
3. **These are not mapped and fall to 500:** a missing request parameter, a violated
   `@Validated` constraint on a parameter, an unsupported method, an upload over the size
   limit (`infrastructure/exception/GlobalExceptionHandler.java:267`). Not run; read from code.
4. **`/app/health` needs a token** because filter 3 does not skip it.
5. **`POST /v2/tasks` checks no scope** and lets an admin client read any client's tasks.
6. **`WorkflowSubmitRequest` has no validation annotations;** `@Valid` on it does nothing.
7. **The local profile's default settings cannot start the service** (the JWT decoder bean
   has a missing dependency). Not run; read from code.
