# README 10 — Config, Security Hardening, Deployment & Testing
# CyberSoul AlertEye Backend

## Purpose

Configuration discipline, security hardening, pilot deployment, backups, and
testing. This document distinguishes implemented prototype controls from
operational requirements that have not been independently verified.
Database and media backup procedures are detailed in
[database README 08](../database/README-08-backups-restore-data-lifecycle.md).

## Configuration

All settings come from environment variables, optionally loaded from
`backend/.env` for local work. `.env.example` includes every supported
environment variable and contains no credentials. `SECRET_KEY` has no default
and startup fails if it is missing. Numeric, boolean, environment, detector,
worker, retention, and logging settings are validated before the app starts.

Supported `FLASK_ENV` values are `development`, `test`, and `pilot`. There is
deliberately no `production` mode until the readiness checklist is green.

| Variable | Safe default | Purpose |
| --- | --- | --- |
| `FLASK_ENV` | `development` | Select `development`, `test`, or `pilot` |
| `SECRET_KEY` | Required | Flask cookie signing secret; inject through a secret manager |
| `DATABASE_URL` | `sqlite:///alerteye.db` | SQLAlchemy URL; SQLite files use Flask's `instance/` directory |
| `MEDIA_ROOT` | `./instance/media` | Private media storage root |
| `MAX_UPLOAD_MB` | `250` | Per-file upload limit; keep aligned with the reverse proxy |
| `DETECTOR_BACKEND` | `stub` | `stub` or optional `yolo` adapter |
| `DETECTOR_MODEL_PATH` | Empty | Optional configured detector model path |
| `DETECTOR_FIXTURE_PATH` | Empty | Optional fixture JSON for deterministic stub detections |
| `DETECTOR_CONF` | `0.25` | Detector confidence threshold, in `[0, 1)` |
| `DETECTOR_DEVICE` | `cpu` | Detector execution device |
| `DETECTOR_IMGSZ` | `640` | Detector image size; minimum `32` |
| `TRACKER_BACKEND` | `none` | `none` (IoU/time fallback) or optional `bytetrack` adapter |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR`, or `CRITICAL` |
| `APP_VERSION` | `0.1.0` | Version returned by `/api/health` |
| `ALLOW_UNCERTAIN_RESOLUTION` | `false` | Whether the prototype permits uncertain incident resolution |
| `FRAME_SAMPLE_FPS` | `2` | Recorded-video sampling rate (`WORKER_SAMPLE_FPS` accepted as fallback alias) |
| `WORKER_CONCURRENCY` | `1` | Video worker thread count |
| `WORKER_MAX_ATTEMPTS` | `3` | Maximum processing attempts |
| `WORKER_POLL_SECONDS` | `2` | Video worker queue poll interval |
| `WORKER_PROGRESS_EVERY` | `10` | Sample count between progress updates |
| `RETENTION_DAYS` | `30` | Age in days before evidence media is reported eligible for reviewed deletion |
| `DETECTION_RETENTION_DAYS` | `30` | Age in days before raw detection rows are purged; incidents and audit history remain |
| `RETENTION_PURGE_INTERVAL_SECONDS` | `86400` | Retention worker schedule interval (minimum 60 seconds) |
| `BACKUP_STATUS_FILE` | `instance/backup-status.json` | Protected status file updated by verified backup and restore-test commands |
| `BACKUP_MAX_AGE_HOURS` | `36` | Maximum age of the last successful backup for posture status |
| `TLS_TERMINATED` | `false` | Operator attestation that the configured reverse proxy terminates TLS |
| `BACKUP_RESTORE_LAST_TEST` | Empty | Legacy date `YYYY-MM-DD` fallback; status file is preferred and restore-test status expires after 90 days |

`TLS_TERMINATED` and `BACKUP_RESTORE_LAST_TEST` are attestations, not
automatically verified facts. Only set them after completing and reviewing the
deployment and restore steps below. Never put real secrets in `.env.example`,
source control, a container image, or CI logs.

## Security hardening checklist

`GET /api/security/posture` returns an overall `CONFIGURED` or `REQUIRED`
status and per-control details. `CONFIGURED` describes code controls or an
explicit operator attestation; it is not a production certification.

| Control | Current status | Notes |
| --- | --- | --- |
| Password hashing | CONFIGURED | Bcrypt password hashes; see [README 03](README-03-authentication.md) |
| Authentication on protected routes | CONFIGURED | Health, posture, login, and logout are intentionally public |
| RBAC and site scope | CONFIGURED | Checked server-side |
| Secrets out of source control | REQUIRED | `.env` is ignored, but runtime cannot prove no secret was ever committed |
| TLS termination | REQUIRED until attested | Nginx template is provided; certificate, host, and TLS config require deployment validation |
| Upload validation and safe generated paths | CONFIGURED | See [README 05](README-05-evidence-storage.md) |
| Private media and per-request authorization | CONFIGURED | Media requests are authenticated, site-scoped, and audited |
| Tested application org/site scoping | CONFIGURED | Incident, evidence/media, and audit paths have cross-organization denial tests |
| Production-grade multi-tenancy / PostgreSQL RLS | REQUIRED | Application scoping is not a database boundary; RLS is planned and not enabled |
| Dedicated least-privilege database role | REQUIRED | Deployment must verify non-superuser role and grants |
| PostgreSQL target migration | REQUIRED | CI migration compatibility is not a target-environment migration attestation |
| Connection pooling and limits | REQUIRED | Configure and verify for the target PostgreSQL deployment |
| Slow-query monitoring | REQUIRED | Deployment configuration and review required |
| Retention worker schedule | REQUIRED | Worker exists; production schedule is not attested |
| Integrity report schedule | REQUIRED | Report script exists; production schedule is not attested |
| Encryption at rest | REQUIRED | Must be verified with the deployment provider |
| Retention and deletion | CONFIGURED | Raw detections are purged by policy; media deletion requires a different administrator's approval |
| View, export, and change audit | CONFIGURED | Operational and media events are recorded with append-only ORM/database guards |
| Pilot audit database grants | REQUIRED | Runtime role must not own the table or inherit UPDATE/DELETE grants; deployment must verify privileges |
| Backup and restore test | REQUIRED until tested | Both database/media backups and a reviewed restore test must be current in the posture status file |
| Monitoring and failure handling | REQUIRED | Retry and structured logging exist; external monitoring/alerting must be configured |
| Human review for consequential actions | CONFIGURED | Rule processing can create incidents but does not autonomously resolve or take external action |

Posture response example:

```json
{
  "status": "REQUIRED",
  "backups": {
    "last_successful_database_backup_at": null,
    "last_successful_media_backup_at": null,
    "database_backup_engine": null,
    "last_restore_test_at": null
  },
  "controls": [
    {"id": "password_hashing", "status": "CONFIGURED", "details": "..."},
    {"id": "application_tenant_scoping", "status": "CONFIGURED", "details": "..."},
    {"id": "postgres_rls", "status": "REQUIRED", "details": "..."},
    {"id": "encryption_at_rest", "status": "REQUIRED", "details": "..."}
  ]
}
```

Do not treat this endpoint as a vulnerability scan or as evidence that an
operator attestation is true. The full database isolation plan and readiness
checklist are documented in
[database README 10](../database/README-10-multi-tenancy-row-level-isolation.md).

## Retention and reviewed deletion

`RETENTION_DAYS` controls when recorded media is reported as eligible for
reviewed deletion; the retention worker never removes media. Deletion requires
a pending request with a reason and approval by a different administrator.
`DETECTION_RETENTION_DAYS` independently controls raw detection-row retention
(30 days by default); the worker purges expired detections while preserving
incidents, action history, and audit records. Start the separate retention
worker with `python -m app.workers.retention`; it records each run and the
policy version in `worker_tasks` and logs failures. Run at least one retention
worker for the deployment. Set `RETENTION_PURGE_INTERVAL_SECONDS` to the desired
run interval. See the [data lifecycle runbook](../database/README-08-backups-restore-data-lifecycle.md).

Audit rows are retained indefinitely by the current application, independently
of media and detection retention. There is no audit purge API or job. Any future
audit purge must wait for a reviewed request and write a `retention_change`
event; do not delete audit rows manually. PostgreSQL append-only triggers are
installed by migrations, but the pilot runtime role's grants cannot be verified
by the application and remain `REQUIRED` in the posture endpoint.

An authenticated operator, manager, or administrator submits
`DELETE /api/evidence/{asset_id}` with a JSON `reason`. This creates a pending
request and does not immediately delete media. An administrator other than the
requester lists requests at `GET /api/evidence/deletion-requests`, then approves
one with `POST /api/evidence/deletion-requests/{request_id}/approve` and an
`approval_reason`. Approval removes original media and related private clip
objects, retains relational metadata/audit history, and reports the irreversible
action. The request, reviewer, and both reasons are audited. Failed storage
deletions remain approved for retry by the same reviewer.

## Pilot deployment

The pilot runs on Linux with PostgreSQL, Gunicorn, and an Nginx reverse proxy. The sample
proxy configuration is [deploy/nginx.conf](deploy/nginx.conf); replace the
certificate paths and hostname, validate the TLS configuration, and keep the
proxy body limit and `MAX_UPLOAD_MB` aligned at 250 MB. Do not expose Gunicorn
directly to the network.

```sh
cd backend
python -m pip install -r requirements.txt
export FLASK_ENV=pilot
export SECRET_KEY="$(python -c 'import secrets; print(secrets.token_hex(32))')"
 # Inject DATABASE_URL=postgresql+psycopg://... from deployment secret management.
export MEDIA_ROOT=./instance/media
export TLS_TERMINATED=true  # only after validating the reverse proxy and certificate
flask --app wsgi db upgrade
gunicorn --workers 2 --bind 127.0.0.1:8000 wsgi:app
```

Run the video processor separately with `python -m app.workers`. Run the
retention scheduler separately with `python -m app.workers.retention`. Use a
process supervisor to restart either worker on failure. Development and tests
use SQLite at `backend/instance/alerteye.db`; pilot requires PostgreSQL. Logs
are JSON lines written to stdout. `/api/health` checks database liveness and
returns a 503 envelope when the database cannot be reached.

## Backup and restore runbook

The posture API exposes the latest successful database and media backup times,
database engine, and restore-test date. Both backups must be no older than
`BACKUP_MAX_AGE_HOURS`, and the restore test must be within 90 days, for
`backup_restore=CONFIGURED`. Helpers write backup status only after verifying
their outputs; restore-test status is written only by an explicit operator
command after the runbook checks succeed.

### PostgreSQL pilot

Schedule the verified PostgreSQL database and media backup commands together
daily. Inject connection settings through the secret manager/environment, and
keep encrypted backups on storage independent of the database host. Restore to
a new isolated database; do not overwrite the live database as a routine test.

```sh
cd backend
python -m scripts.database_backup backup-postgres --directory /secure/backups
python -m scripts.media_backup backup --directory /secure/media-backups
createdb alerteye_restore_test
pg_restore --exit-on-error --no-owner --dbname=alerteye_restore_test \
  /secure/backups/alerteye-YYYYMMDDTHHMMSSffffffZ.dump
```

Configure `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`, and `PGPASSWORD` through
the secret manager before running the PostgreSQL commands. The backup helper
uses `pg_dump --format=custom` and verifies the archive with `pg_restore
--list`; it does not print client diagnostics that could expose credentials.
The media command copies objects through the configured adapter and verifies
both object keys and SHA-256 content. Configure the provider's encrypted
snapshot mechanism for non-local storage providers. Restore media into a separate empty
root using `python -m scripts.media_backup restore --backup <snapshot> --target-root <new-root>`.

### Local SQLite development database

The helper below uses SQLite's consistent online backup API, checks integrity,
and atomically publishes/restores a file. It is not the pilot PostgreSQL backup
procedure.

```sh
cd backend
python -m scripts.database_backup backup \
  --database instance/alerteye.db --directory backups
python -m scripts.media_backup backup --directory backups/media
python -m scripts.database_backup restore \
  --backup backups/alerteye-YYYYMMDDTHHMMSSffffffZ.sqlite3 \
  --database instance/restore-test.sqlite3
python -m scripts.media_backup restore \
  --backup backups/media/media-YYYYMMDDTHHMMSSffffffZ \
  --target-root instance/restore-media
python -m scripts.integrity_report
```

The SQLite restore command runs `PRAGMA integrity_check`; the integrity report
reconciles database rows and media objects. Restore media separately, point an
isolated test app at the restored data, review counts, check `/api/health`, and
verify private-media reads before recording the restore-test date. This
repository does not claim that a pilot or production restore has been
performed; posture remains `REQUIRED` until an operator records and maintains
current database/media backup and restore-test status. Only after those checks
pass, run `python -m scripts.database_backup record-restore-test --verified`.

## Testing and CI

- Unit tests cover services, validators, transitions, rule evaluation, and repositories.
- Integration tests cover upload, processing job state, detections, and incidents using a stub detector.
- Authorization tests verify cross-site incident and media requests fail.
- API response contracts are validated with Pydantic DTOs and route tests.
- Detector evaluation is a separate offline harness and is not an accuracy CI gate.
- Target: at least 80% coverage for services and routes; this target is not currently certified.
- CI runs Ruff, mypy on changed operational modules, pytest, SQLite migration
  apply/drift checks, and PostgreSQL 16 migration apply/drift checks. Older
  application modules are not all mypy-clean yet.
- CI uses non-production test secrets; do not print injected secrets.

Run checks from `backend/`:

```sh
ruff check app tests migrations scripts
mypy
pytest
flask --app wsgi db upgrade
flask --app wsgi db check
```

## Explicit boundaries (do not claim)

- No production-grade AI detection or accuracy claim.
- No live RTSP/ONVIF/NVR integration claim until tested per configuration.
- No enterprise auth, MFA, SSO, TLS-in-app, or certified multi-tenancy claim.
- No prevention, autonomous decisions, or automated incident resolution claim.
- A configured posture status does not establish operational or regulatory compliance.

## Definition of done

- [x] Startup fails fast on missing or invalid configuration.
- [x] Security posture reports configured code controls and required operational controls.
- [ ] Backup and restore performed against the target deployment and dated by its operator.
- [x] Weekly report-only integrity check is available via `scripts.integrity_report`.
- [x] Retention and deletion preserve incidents and history; media deletion requires review.
- [ ] CI is green in the target repository runner (lint, type, tests, migrations).
- [x] Do-not-claim boundaries documented in this README and [API documentation](API.md).
- [x] `/api/health` and `/api/security/posture` report current health and posture.
