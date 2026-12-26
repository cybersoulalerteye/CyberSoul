# README 05 — Evidence Upload, Storage & Access Control
# CyberSoul AlertEye Backend

## Purpose and current boundary

Accept recorded video uploads, store them under generated private keys, and
check the user's organisation and site access before returning any media.
Uploads create queued asset and job records. They do not claim processing or
detection success. Boundary: "Recorded evidence upload only. Live RTSP/ONVIF
ingestion is not implemented."

## Endpoints

| Method and route | Access | Behavior |
| --- | --- | --- |
| `POST /api/evidence` | Admin, Manager, Operator | Multipart `file`, `site_id`, optional `source_id`, timezone-aware `captured_at`, and `notes` (max 1,000 characters); returns queued asset and job IDs |
| `GET /api/evidence` | Signed in | List with `site`, `source_id`, `status`, `q`, and `limit` filters |
| `GET /api/evidence/:id` | Signed in with site access | Sanitized metadata, jobs, linked incidents |
| `GET /api/sources` | Signed in | Site-scoped registered source list; optional `site_id` filter |
| `POST /api/jobs/:id/retry` | Admin, Manager, Operator | Retries a failed processing job within the caller's site scope |
| `GET /api/evidence/:id/media` | Signed in with site access | Streams recorded media after authorization |
| `GET /api/evidence/:id/thumbnail` | Signed in with site access | Streams a private generated thumbnail when one exists |
| `DELETE /api/evidence/:id` | Admin, Manager, Operator with site access | Requires a reason and creates a pending deletion request; media remains until a different admin approves |
| `GET /api/evidence/deletion-requests` | Signed in with site access | Lists site-scoped deletion requests |
| `POST /api/evidence/deletion-requests/:id/approve` | Admin with site access | Requires an approval reason and irreversibly deletes media |

Media and thumbnail responses use `Cache-Control: private, no-store` and
`X-Content-Type-Options: nosniff`. The API does not return storage keys,
filesystem paths, or public URLs. It streams bytes directly; it does not issue
signed URLs. Thumbnail generation is not part of upload yet, so the endpoint
returns 404 until a worker has stored the private thumbnail.

Add `?download=true` to the media URL when the user requests a download. That
response uses a generated filename and records `footage_export`; inline media
and thumbnail requests record `footage_view`.

## Upload validation

- `MAX_UPLOAD_MB` is the per-file limit. Flask also caps the complete multipart
  request with a small bounded allowance for form fields and headers.
- Only `.mp4`, `.mov`, and `.webm` are accepted. The extension and container
  signature must agree; the client-provided MIME type is ignored.
- Empty files, null bytes, path components, any multiple extensions, unsupported
  extensions, mismatched signatures, and files over the configured limit are
  rejected. Size is measured on the seekable upload stream before copying.
- The original name is reduced to a safe basename and capped at 255 characters.
  It is metadata only and is never used to build a storage path.
- `filename` is an application-generated UUID and extension. The private key
  has the form `{org_id}/{asset_id}/original.{ext}` under `MEDIA_ROOT`; with the
  default `MEDIA_ROOT=./instance/media`, this is
  `./instance/media/{org_id}/{asset_id}/...`.
- Local writes use a temporary file and atomic rename. Directories and files
  receive restrictive permissions where supported by the host filesystem.
  Object storage is planned, not implemented.

## Transaction and processing handoff

After validation, the storage adapter writes the media. The database then
creates the `video_assets` row and its `processing_jobs` row in one transaction.
If that transaction fails, the newly written media is removed. The upload
response reports `status: "queued"`; worker execution is a separate step.
Capture time and reviewer notes are stored on the asset and returned as metadata.
The worker records duration only when the source video reports a usable frame
rate and frame count.

`storage_key` is stored in the database and omitted from every API response.
It is cleared after reviewed deletion or retention removes the media.
Soft-deleted records are hidden from listing and media routes. The separate
retention worker permanently removes expired media; reviewed deletion also
requires a different administrator from the requester. Metadata and audit
history remain after irreversible media deletion.

Incident evidence stores a positive clip interval (`clip_end_s >
clip_start_s`) that is also checked against the asset duration when known.
Evidence rows are linked to an incident with cascade behavior at the database
level; there is no direct evidence-delete API, and incident deletion is not an
operational workflow.

An explicit retry of a failed job creates a new queued job row for the same
asset and preserves the failed job's status, attempts, and error history.
Automatic worker attempts are tracked on the current job's `attempts` field.

## Authorization and audit

Every metadata, media, and thumbnail lookup is filtered by the caller's
authorized site IDs. A known asset from another site returns 403 from the
media endpoint, while an unknown or soft-deleted asset returns 404. Organisation
boundaries are included when resolving site assignments.

Successful media and thumbnail requests add a `footage_view` audit event with
the actor, asset ID, media kind, timestamp, and request IP when available. Upload
and soft-delete operations are audited too. No unauthenticated or cacheable
media route is mounted.

Incident detail and timeline reads append a `viewed` incident action and a
corresponding org-wide audit event. Incident and report CSV exports append an
`exported` action for each included incident and corresponding audit events.
These action rows are append-only and preserve the incident-scoped history
separately from the org-wide audit log.

## Errors

- 413: request or file exceeds the configured limit.
- 415: unsupported extension or content signature mismatch.
- 422: malformed multipart fields, filename, or empty upload.
- 403: authenticated user lacks the required role or site access.
- 404: asset is missing, deleted, has no stored media, or thumbnail is not yet generated.

## Migration and verification

Revision `0004_private_evidence` adds `storage_key` and `deleted_at` to
`video_assets`; revision `0017_video_asset_notes` adds reviewer notes. Apply all
revisions with `alembic upgrade head` or
`flask --app wsgi db upgrade` from `backend/`.

`tests/test_evidence.py` covers queued asset/job creation, content mismatch
rejection, and the 403 response for a user requesting another site's media.
Run the backend suite from `backend/` with `pytest`.
