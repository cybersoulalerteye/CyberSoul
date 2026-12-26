# AlertEye Backend API Notes

This API uses JSON errors shaped as
`{"error":{"code":"...","message":"...","details":{}}}`. See
[README 10](README-10-config-security-deployment-testing.md) for deployment
configuration and readiness status.

## Account registration and verification

| Method | Route | Access | Behavior |
| --- | --- | --- | --- |
| `POST` | `/api/auth/register` | Public | Creates an organisation and unverified administrator; sends a six-digit email OTP; returns 202 |
| `POST` | `/api/auth/verify-email` | Public | Accepts `{ "email": "...", "code": "123456" }`; verifies the account and sets the session cookie |
| `POST` | `/api/auth/verification/resend` | Public | Accepts `{ "email": "..." }`; sends another code when eligible, with a generic 202 response |
| `POST` | `/api/auth/login` | Public | Requires correct password and a verified email |

Email addresses are case-insensitively unique across the whole database, with
both application checks and a database unique index. New passwords need at
least 12 characters, uppercase and lowercase letters, a number, and a symbol;
whitespace is rejected. OTPs expire after 10 minutes, permit five attempts,
and have a 60-second resend cooldown. Configure SMTP in the backend environment
before enabling email/password registration. Google sign-in accepts Google's
verified email claim as proof of email ownership.

## Liveness and posture

| Method | Route | Access | Behavior |
| --- | --- | --- | --- |
| `GET` | `/api/health` | Public | Checks database liveness; returns version and `db: ok`, or a 503 error |
| `GET` | `/api/security/posture` | Public | Returns overall and per-control `CONFIGURED` / `REQUIRED` status |

The posture route is a transparent status summary, not a penetration test,
compliance certification, or proof that deployment attestations are accurate.
It reports tested application tenant scoping separately from production
multi-tenant isolation: `application_tenant_scoping` may be `CONFIGURED` while
`organization_tenancy` and `postgres_rls` remain `REQUIRED`. RLS is planned and
is not currently enforced by the database. Dedicated database-role grants,
pooling, slow-query monitoring, scheduled retention/integrity jobs, and
encryption at rest remain `REQUIRED` until verified for a target deployment.
Its `backups` object reports `last_successful_database_backup_at`,
`last_successful_media_backup_at`, `database_backup_engine`, and
`last_restore_test_at`. The `backup_restore` control is `CONFIGURED` only when
both backups are within `BACKUP_MAX_AGE_HOURS` and the last restore test is
within 90 days.

## Incident and audit list pagination

`GET /api/incidents` and `GET /api/auth/sites/{site_id}/incidents` use descending
`created_at` and `id` cursor ordering. Pass `limit` (default 25, maximum 100)
and, after the first page, the returned opaque `next_cursor`:

```text
GET /api/incidents?limit=25&cursor=<next_cursor>
```

The response contains `incidents`, `page_size`, and `next_cursor`. The audit
list at `GET /api/audit` follows the same ordering with `limit` default
100 and maximum 200; it returns `entries`, `page_size`, and `next_cursor`.
Site/org authorization and filters are applied before pagination. A malformed
cursor is rejected with a validation error. Start over from the first page
when changing filters.

The CSV export routes remain unpaginated and currently materialize rows in
memory; they are not intended for large pilot exports.

## Evidence deletion review

| Method | Route | Access | Behavior |
| --- | --- | --- | --- |
| `DELETE` | `/api/evidence/{asset_id}` | Admin, manager, operator with site access | Requires JSON `{"reason":"..."}`; creates a pending deletion request; returns 202 |
| `GET` | `/api/evidence/deletion-requests` | Admin, manager, operator | Lists requests within the caller's site scope |
| `POST` | `/api/evidence/deletion-requests/{request_id}/approve` | Admin with site access | Requires JSON `{"approval_reason":"..."}`; a requester cannot approve their own request |

Approval removes stored media irreversibly while retaining database metadata and
audit history. A deletion request is not complete until its status is
`completed`. Media access remains private and site-authorized.

## Evidence sources and upload context

`GET /api/sources` returns only registered sources visible to the signed-in
user; `site_id` may be supplied to narrow the results. Evidence uploads require
the selected site's UUID, not its display name. Optional `source_id` must
belong to that site. Optional `captured_at` must include a timezone, and
reviewer `notes` are limited to 1,000 characters. These fields are persisted
with the asset and returned by the evidence metadata/list endpoints.

Retry processing with `POST /api/jobs/{job_id}/retry`; retries are job-scoped
and preserve the failed job's history. Evidence metadata includes the related
job and incident records. Job and incident responses include `model_id`, which
resolves to the append-only metadata in `ml/models/registry.json`. Detection
provenance resolves through its processing job. Existing records without a
recoverable job use `unknown-legacy-v1`. Provenance identifies the recorded
processing path and does not make a quality claim. The private media route is
`GET /api/evidence/{asset_id}/media`.

## Explicit product boundaries

This backend does not claim production-grade AI detection, model accuracy,
prevention, autonomous decisions, live RTSP/ONVIF/NVR support, enterprise
authentication, MFA, SSO, TLS in the Flask app, or certified multi-tenancy.
Rule processing may create candidate incidents; a human must take consequential
incident lifecycle actions.
