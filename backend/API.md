# AlertEye Backend API Notes

This API uses JSON errors shaped as
`{"error":{"code":"...","message":"...","details":{}}}`. See
[README 10](README-10-config-security-deployment-testing.md) for deployment
configuration and readiness status.

## Liveness and posture

| Method | Route | Access | Behavior |
| --- | --- | --- | --- |
| `GET` | `/api/health` | Public | Checks database liveness; returns version and `db: ok`, or a 503 error |
| `GET` | `/api/security/posture` | Public | Returns overall and per-control `CONFIGURED` / `REQUIRED` status |

The posture route is a transparent status summary, not a penetration test,
compliance certification, or proof that deployment attestations are accurate.
Its `backups` object reports `last_successful_database_backup_at`,
`last_successful_media_backup_at`, `database_backup_engine`, and
`last_restore_test_at`. The `backup_restore` control is `CONFIGURED` only when
both backups are within `BACKUP_MAX_AGE_HOURS` and the last restore test is
within 90 days.

## Evidence deletion review

| Method | Route | Access | Behavior |
| --- | --- | --- | --- |
| `DELETE` | `/api/evidence/{asset_id}` | Admin, manager, operator with site access | Requires JSON `{"reason":"..."}`; creates a pending deletion request; returns 202 |
| `GET` | `/api/evidence/deletion-requests` | Admin, manager, operator | Lists requests within the caller's site scope |
| `POST` | `/api/evidence/deletion-requests/{request_id}/approve` | Admin with site access | Requires JSON `{"approval_reason":"..."}`; a requester cannot approve their own request |

Approval removes stored media irreversibly while retaining database metadata and
audit history. A deletion request is not complete until its status is
`completed`. Media access remains private and site-authorized.

## Explicit product boundaries

This backend does not claim production-grade AI detection, model accuracy,
prevention, autonomous decisions, live RTSP/ONVIF/NVR support, enterprise
authentication, MFA, SSO, TLS in the Flask app, or certified multi-tenancy.
Rule processing may create candidate incidents; a human must take consequential
incident lifecycle actions.
