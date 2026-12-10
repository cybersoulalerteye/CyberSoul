# README 02 — Database Schema, Models & Migrations
# CyberSoul AlertEye Backend

## Purpose

Define the MVP relational schema. Raw detections remain separate from
incidents; incidents are the operational unit.

Environment topology and cross-engine conventions are defined in
[`database/README-01-database-strategy.md`](../database/README-01-database-strategy.md).
The pilot environment requires PostgreSQL; SQLite is for development and tests.

## Entities

Organisations, users, sites, video sources, video assets, processing jobs,
detections, incidents, evidence, incident actions, rules, audit logs, worker
tasks, worker heartbeats, and reviewed evidence deletion requests.

## Schema

The SQLAlchemy declarations in `app/models/entities.py` are the source for
current ORM mappings. The initial migration is a frozen schema snapshot in
`migrations/versions/0001_initial.py`.

| Table | Fields and constraints |
| --- | --- |
| `organisations` | UUID id, name, created_at, updated_at |
| `users` | UUID id, org_id FK, email, password_hash, role (`admin`, `manager`, `operator`, `viewer` CHECK), is_active (default true), created_at, updated_at; indexes `org_id`, `role`; unique `(org_id, lower(email))` |
| `user_sites` | Composite key `(user_id, site_id)`, created_at; site assignments for operator/viewer roles; both FKs cascade on user/site deletion |
| `sites` | UUID id, org_id FK, name, region, timezone (default `Asia/Kolkata`), created_at, updated_at; unique `(org_id, name)` |
| `video_sources` | UUID id, site_id FK, label, type (`ip_camera`, `nvr`, `vms`, `file`), make_model, protocol (`rtsp`, `onvif`, `vendor_api`, `upload`), status (`planned`, `testing`, `supported`, `unsupported`; default `planned`), notes, created_at, updated_at |
| `video_assets` | UUID id, site_id FK, nullable source_id FK, unique generated filename, nullable private storage_key, sanitized original_name, size_bytes (bigint > 0), duration_s (numeric), captured_at, status (`queued`, `processing`, `ready`, `failed`; default `queued`), nullable deleted_at, created_at, updated_at; indexes `site_id`, `status`, `source_id` |
| `processing_jobs` | UUID id, video_asset_id FK, status (`queued`, `processing`, `completed`, `failed`; default `queued`), progress_pct (0–100; default 0), error_code, attempts, nullable warnings_json (JSON/JSONB), nullable requester FK, created_at, updated_at, queued_at, started_at, completed_at; indexes `status`, `video_asset_id`, `queued_at` |
| `detections` | UUID id, processing_job_id FK, video_asset_id FK, label CHECK (`person`, `vehicle`, `other`), nullable confidence (numeric 0–1; context only), normalized bbox_json (`x`, `y`, `w`, `h`), numeric frame_ts_s, tracker_id, created_at; indexes `(video_asset_id, label)` and `processing_job_id` |
| `incidents` | UUID id, unique short_code, org_id/site_id FKs, nullable source_id, video_asset_id, rule_id FK, rule_version, and priority_factors_json (JSON/JSONB), type CHECK (`restricted_zone_intrusion`), rule-derived priority (`high`, `medium`, `low`) and required priority_reason, status (`new`, `assigned`, `acknowledged`, `investigating`, `escalated`, `resolved`, `closed`; default `new`), nullable review_label (`genuine`, `false_positive`, `duplicate`, `uncertain`), nullable owner_user_id FK, nullable unique dedupe_group_key, nullable related_incident_ids_json (JSON/JSONB), created_at, updated_at, closed_at |
| `evidence` | UUID id, incident_id FK (`ON DELETE CASCADE`), video_asset_id FK, numeric clip_start_s/clip_end_s (`clip_end_s > clip_start_s`), opaque storage_key, created_at |
| `incident_actions` | Auto-incrementing 64-bit id (SQLite integer variant), incident_id FK, nullable user_id FK, constrained action_type, nullable from_value/to_value and payload_json, created_at; indexes `(incident_id, created_at)`, `action_type`, `user_id`; append-only |
| `rules` | UUID id, required org_id FK, nullable site_id FK, name, event_type CHECK (`restricted_zone_intrusion`), required zone_json (JSON/JSONB), integer persistence_s (0–3600), integer cooldown_s (0–86400), nullable time_window_json (JSON/JSONB), priority (`high`, `medium`, `low`), enabled (default true), version (default 1), created_at, updated_at; indexes `org_id`, `site_id`, `event_type`, `enabled` |
| `rule_versions` | UUID id, rule_id FK (`ON DELETE CASCADE`), version, full snapshot_json (JSON/JSONB), created_at; unique `(rule_id, version)` |
| `worker_tasks` | UUID id, task_type, status, details_json, error_code, created_at, updated_at, started_at, completed_at |
| `evidence_deletion_requests` | UUID id, video_asset_id and requester/reviewer FKs, request/review reasons, status, requested_at, created_at, updated_at, reviewed_at, completed_at |
| `worker_heartbeats` | Worker-name natural primary key, nullable active_job_id FK, last_seen, created_at, updated_at |
| `audit_logs` | Auto-incrementing 64-bit id (SQLite integer variant), required org_id FK, nullable user_id FK, action and object_type CHECK constraints, nullable object_id/details_json, ip, created_at; indexes `(org_id, created_at)`, `(user_id, created_at)`, `(action, created_at)`, and `(object_type, object_id)` |

All timestamps use the `UTCDateTime` type: it requires timezone-aware input,
normalizes writes to UTC, and restores UTC awareness when SQLite returns a naive
timestamp. Format local time only at the API boundary.

Every mapped table has `created_at`; mutable entities also have `updated_at`.
Revision `0008_timestamp_conventions` backfills these values from each table's
original lifecycle timestamp. The public incident API continues to accept
short codes, while `incidents.id` and the incident foreign keys use UUIDs.
Worker heartbeats retain a worker-name natural key.

## Constraints and boundaries

- Enum values use portable string check constraints for SQLite and PostgreSQL.
- Detection labels, optional confidence range, non-negative frame time, upload
  size, job progress, and strictly positive evidence clip ranges have database
  checks. Clip bounds are also validated against asset duration in the service.
  Confidence is not used for priority.
- Video source, asset, and processing-job statuses have portable CHECK
  constraints. A source defaults to `planned`; `supported` should only be set
  after a recorded test. There is no `live` source or asset status.
- Asset sizes are positive 64-bit integers. The configured 250 MB upload limit
  is enforced by the application; it is not a fixed database maximum.
- Manual retry creates a new processing-job row and keeps the failed row. Job
  history is ordered newest-first by `queued_at`; automatic worker attempts
  remain counted on their job. Failed jobs do not create incidents; successful
  jobs may create none.
- Incident status transitions belong in the service layer (README 04).
- Incidents are closed, not hard-deleted. ORM guards and revision 0015 add
  SQLite/PostgreSQL delete guards; this invariant-protection trigger is not
  business logic.
- Rule polygons and optional weekly time windows are validated before writes.
  Windows use Sunday=0 through Saturday=6, `HH:MM` bounds, and allow overnight
  periods. Persistence is bounded to one hour and cooldown to 24 hours.
- Rule creation records version 1; each material update increments the version
  and inserts an immutable configuration snapshot. Rule-driven incidents store
  the rule ID/version and priority factors used at creation; later rule changes
  do not rewrite past incidents.
- The rule/lifecycle service creates incidents; no database trigger creates
  them from raw detections. Raw detections have a separate configurable
  30-day default retention via `DETECTION_RETENTION_DAYS`; incident and audit
  records are not removed by that purge.
- `video_assets.filename` is generated by the application; never use an
  uploaded filename as a storage path.
- `video_assets.storage_key` is nullable after reviewed retention/deletion
  removes the stored media; otherwise it is the storage adapter's opaque key.
- Users belong to exactly one organisation. Admins/managers receive
  organisation-wide site access; operators/viewers are restricted to
  `user_sites` assignments. Assignment and API authorization tests cover
  cross-site denial. Root tenant tables carry `org_id`; related tenant records
  derive scope through their owning site, asset, incident, or rule. Cross-org
  denial tests cover incident, evidence/media, and audit reads. This is
  application-level enforcement, not database RLS; production multi-tenant
  isolation remains REQUIRED. See
  [database README 10](../database/README-10-multi-tenancy-row-level-isolation.md).
- User emails are case-insensitively unique within an organisation. The current
  login API accepts email only; if it matches users in multiple organisations,
  authentication fails closed until an organisation-aware login flow exists.
- Site deletion is blocked by incident or rule foreign keys. Remove or retain
  those records through the reviewed lifecycle before deleting a site. Other
  site references (video sources/assets) also block hard deletion. The API does
  not currently expose site deletion or soft deletion.
- Organisation foreign keys and ordinary references use `NO ACTION` (the
  delete is rejected while rows reference the parent); only `user_sites`
  assignment foreign keys cascade. Resolve duplicate case-insensitive emails
  or duplicate organisation/site names before applying revision 0009.
- User responses use an explicit public projection and never include
  `password_hash`.
- `audit_logs` has no update/delete API. SQLAlchemy ORM updates and deletes are
  blocked, and the initial migration adds SQLite/PostgreSQL triggers that reject
  row updates and deletes. Production roles should also be denied those grants;
  database owners can alter triggers and are not an application runtime role.
- Unknown-account and throttled `login_failed` events use the reserved
  `System Audit Events` organisation because every audit row requires an
  `org_id`. Known-account authentication events remain in that user's
  organisation. Tenant audit APIs do not expose the reserved system stream.
- Audit actions and object types are constrained to the public taxonomy in
  README 09. The repository normalizes legacy event names and preserves their
  names in sanitized details. Details reject credential, contact, URL, and
  storage-path fields; free-form deletion reasons are not copied into audit
  details.
- Audit rows are retained indefinitely in this prototype; there is no audit
  purge job or API. This exceeds the one-year minimum. Any future purge needs a
  separately reviewed request and a `retention_change` audit event.
- `incident_actions` is an append-only per-incident timeline, separate from the
  org-wide `audit_logs`. It stores changes in `from_value`/`to_value`, optional
  payload, actor (nullable for system actions), and timestamp. ORM guards and
  SQLite/PostgreSQL triggers reject updates/deletes. Incident detail/timeline
  views and incident CSV exports append actions and matching audit events.
- Action payloads must not contain media paths, storage secrets, or public URLs.
  Evidence rows store opaque storage keys, are not directly deletable through
  the API, and cascade only if an incident is physically deleted.
- Repositories use portable SQLAlchemy expressions; do not add SQLite-only SQL.
- Raw detections are stored independently of incident records.

## Migrations

Alembic is active from the first revision. From `backend/`, with `.env` set:

```powershell
alembic upgrade head
```

The equivalent Flask-Migrate command is `flask --app wsgi db upgrade`. The
initial `0001_initial.py` migration creates the 12 core tables, foreign keys,
check constraints, and indexes. Revision `0002_auth_scope` adds `user_sites`
and makes `audit_logs.org_id` nullable for anonymous failed login events.
Revision `0003_incident_lifecycle` adds incident deduplication and related-ID
metadata. Revision `0004_private_evidence` adds private media storage keys and
soft-delete timestamps. Revision `0005_rule_tenancy` scopes rules to
organisations. Revision `0006_worker_processing` adds job retry state and worker
heartbeats. Revision `0007_operational_hardening` adds recorded worker tasks and
reviewed evidence deletion requests. Revision `0008_timestamp_conventions` standardizes creation/update timestamps.
Revision `0009_core_identity_schema` enforces per-organisation identity and
site uniqueness, defaults, role lookup indexing, and cascading assignment
foreign keys. Revision `0010_video_pipeline_constraints` adds video-pipeline
defaults, positive 64-bit asset sizes, numeric durations, nullable JSONB
warnings on PostgreSQL, query indexes, and manual retry job history behavior.
Revision `0011_incident_detection_schema` migrates incident primary keys to
UUIDs while preserving short codes and dependent evidence/action references,
backfills organisation ownership, enforces incident and detection checks,
adds the requested query indexes, and upgrades detection numeric/JSON types.
Revision `0012_evidence_action_history` enforces positive numeric evidence
ranges and cascade deletion for evidence, then upgrades incident actions to
append-only, constrained history with from/to values and view/export events.
Revision `0013_rule_versioning` validates and tightens rule configuration,
normalizes time-window data, creates version snapshots, and links incidents to
the rule version and priority factors used to create them.
Revision `0014_audit_log_hardening` assigns ordered 64-bit audit IDs, requires
organisation ownership, constrains the action/object taxonomies, sanitizes
legacy details, and adds the composite history indexes while preserving
database append-only triggers. Revision `0015_protect_incident_deletion`
rejects hard deletion of operational incidents in SQLite and PostgreSQL.
Revision `0016_cursor_pagination_indexes` adds composite indexes for the
incident and audit cursor order. Query conventions and performance targets
are documented in [database README 09](../database/README-09-indexes-performance-query-conventions.md).
For each schema change, generate a revision with
`flask --app wsgi db migrate -m "describe schema change"`, review it, and apply
it with `flask --app wsgi db upgrade`. Do not put business logic in migrations.

## Sample data

Run `python -m scripts.seed` from `backend/` after upgrading the database. It
adds one clearly labeled sample organisation, site, planned file source, and
incident. It is idempotent and does not create or store footage.
