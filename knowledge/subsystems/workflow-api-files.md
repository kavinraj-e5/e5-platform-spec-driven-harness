---
type: subsystem-detail
name: Workflow API, the file service
owner: workflow-api
repo: e5-platform-ss-workflow-api
branch: release/v1.5.0
commit: 6665d83
deployed_in_qa: v1.4.2
deployment_lag: release/v1.5.0 available, v1.4.2 running
provenance: code, read in full by a survey agent on 2026-12-16; 3 citations spot-checked by a second read
verified: 2026-12-23
---

# Workflow API: the file service

Part of [workflow-api](workflow-api.md). Lets a client upload a document and reference it
in a submission, and lets a client download a document a workflow produced.

Paths are relative to `src/main/java/com/company/workflow/`.

## Endpoints

| Endpoint | For | Auth |
|---|---|---|
| `PUT /v1/file-object` (multipart part `file`) | client upload | token checked in the controller by `ClientTokenValidator`, scope `file:write` |
| `GET /v1/file-object/{objectId}` | client download | same, scope `file:read` |
| `POST /v2/internal/file-objects` | platform registers a file it stored | `SCOPE_internal:file:write` |
| `GET /v2/internal/file-objects/{objectId}` | platform reads metadata | `SCOPE_internal:file:read` |

`/v1/file-object` answers only on the blob host name: `DomainRoutingFilter` returns 404
otherwise (`infrastructure/filter/DomainRoutingFilter.java:39-59`). `/v1/**` is open at the
Spring Security layer; the controller authenticates by hand
(`inbound/controller/FileController.java:322-367`). These endpoints are not rate limited.

## Upload

`inbound/controller/FileController.java:106-231`.

1. Authenticate; find the active client (or the client a partner acts for).
2. Empty file: 400.
3. Take the client's first active workflow config; none: 404. With several active configs
   the choice is not deterministic (no ordering).
4. Detect the content type from the bytes (Tika), ignoring what the client declared.
5. Store in S3. Bucket: a configured prefix plus the client name. Key:
   `<workflow name>_<workflow id>/<UTC timestamp>_<file name>`
   (`integration/s3/S3FileService.java:165-179`).
6. Save a `file_objects` row: access `CLIENT_SCOPED`, the client and workflow ids, delivery
   `STREAM`.
7. Respond `200 {objectId, downloadUrl}`.

Limits: the only size limit is Spring's multipart setting. There is no content-type
allow-list (the table for it is unused).

## Download

`service/core/FileService.java:146-211`.

1. Authenticate; load the file row (not deleted).
2. Access check (`service/file/FileAccessControlService.java:40-56`): `GLOBAL` allows all;
   `CLIENT_SCOPED` needs the client in the allowed list; `WORKFLOW_SCOPED` needs an active
   config for a listed workflow. Denied: 403 `ACCESS_DENIED`.
3. Per-file hourly quota (`max_downloads_per_hour`, empty means unlimited): over it, 429
   with `Retry-After: 3600`.
4. Write a `file_download_log` row and an audit event.
5. Deliver: `PRESIGNED_URL` answers 302 to a time-limited link (default 15 minutes);
   `STREAM` sends the bytes as an attachment.

## How files connect to submissions

- **Inbound:** in a submission, an `attachments[].url` that points at a file object is
  replaced by a storage token before the payload goes to the platform
  (`service/transformation/AttachmentUrlTransformer.java:54-76`).
- **Outbound:** when a status update carries storage tokens, they are turned back into
  download URLs for the customer notification, and file objects described in the update are
  saved (`service/transformation/AttachmentTokenDecoder.java:47`, `:240`).

## Facts to know before changing this

1. An upload over 10 MB is read fully into memory before it is sent
   (`integration/s3/S3FileService.java:42`, `:113`).
2. The file is stored before the database row is written; a database failure leaves a
   stored file with no row.
3. A download is logged, and counted against the quota, before the file is fetched.
4. Error bodies here are a local `{code, message}`, not the service's standard error object
   (`inbound/controller/FileController.java:495-504`).
5. No tests cover the file service.
6. The repository's own docs describe a download path `/v2/core/file-object/…` that does
   not exist in the code.
