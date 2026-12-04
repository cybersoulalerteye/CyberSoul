# README 08 - Backups, Restore & Data Lifecycle
# CyberSoul AlertEye Database

## Purpose

Protect database and evidence data, define the restore procedure, and make
retention and deletion behavior explicit. A database backup without its private
media is incomplete.

## Backup policy

| Environment/data | Backup approach | Verification |
| --- | --- | --- |
| SQLite development prototype | Online SQLite file backup using `scripts.database_backup` | `PRAGMA integrity_check` on the backup |
| PostgreSQL pilot database | Daily custom-format `pg_dump`; retain encrypted copies off-host | `pg_restore --list`, then scheduled isolated restore test |
| Evidence media | Separate `scripts.media_backup` copy through the configured storage adapter | Key-by-key verification and reconciliation with the integrity report |

Keep database and media backups on separate, access-controlled storage from
their source. A backup set must identify its database and media snapshot times.
Coordinate snapshots or pause uploads/deletion while taking them; otherwise the
two components may represent different points in time. Keep credentials out of
command arguments and logs; PostgreSQL client settings must come from the
deployment secret manager or protected PostgreSQL environment files.

From `backend/`, SQLite backup runs the online backup API and records a
successful timestamp only after integrity verification:

```powershell
python -m scripts.database_backup backup `
  --database instance/alerteye.db --directory backups
```

PostgreSQL backup uses `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`, and
`PGPASSWORD` from the protected deployment environment. It verifies the custom
archive before publishing it and updating backup status:

```sh
python -m scripts.database_backup backup-postgres --directory /secure/backups
python -m scripts.media_backup backup --directory /secure/media-backups
```

Schedule the database and media backup commands together each day with the
deployment scheduler. Configure
`BACKUP_STATUS_FILE` to a protected, writable path shared with the API process;
the default is `backend/instance/backup-status.json`. This small status file
contains only the latest successful database/media backup timestamps, database
engine, and restore-test date. Backing it up is not a substitute for backing up
the database or media.

The security posture reports `last_successful_database_backup_at`,
`last_successful_media_backup_at`, `database_backup_engine`, and
`last_restore_test_at`. `backup_restore` remains `REQUIRED` unless both
database and media backups are no older than `BACKUP_MAX_AGE_HOURS` (36 hours
by default) and a restore test is no older than 90 days. A recent database
backup or a successful archive listing alone does not count as a complete
backup set or restore test.

## Restore runbook

Restore into a new, isolated target. Do not overwrite a pilot database as a
routine test.

1. Select the matching database and media backup set and record its snapshot
   times. Provision an empty database or storage root.
2. Stop writes to the test target. For SQLite, restore the verified file:

   ```powershell
   python -m scripts.database_backup restore `
     --backup backups/alerteye-YYYYMMDDTHHMMSSffffffZ.sqlite3 `
     --database instance/restore-test.sqlite3
   ```

   For PostgreSQL, restore the custom archive into the empty test database:

   ```sh
   createdb alerteye_restore_test
   pg_restore --exit-on-error --no-owner \
     --dbname=alerteye_restore_test /secure/backups/alerteye-YYYYMMDDTHHMMSSffffffZ.dump
   ```

3. Restore the matching media snapshot to the configured storage adapter/root.
   For a local adapter, set `MEDIA_ROOT` to a new empty directory and run:

   ```sh
   python -m scripts.media_backup restore \
     --backup /secure/media-backups/media-YYYYMMDDTHHMMSSffffffZ \
     --target-root ./instance/restore-media
   ```

   Do not expose the media directory publicly.
4. Point an isolated app at the restored database and media. Apply/check schema
   migrations, then run `python -m scripts.integrity_report`. Review the
   incident, audit, action, detection, asset, evidence, and media-file counts;
   investigate every reported orphan. The script reports only and never deletes
   data.
5. Check `/api/health`, verify representative incident and private-media reads,
   and document the result and any discrepancies.
6. Only after these checks pass, record the test date:

   ```sh
   python -m scripts.database_backup record-restore-test --verified
   ```

   This writes the date to `BACKUP_STATUS_FILE`; it does not perform or validate
   the restore. Use the command only after a human has reviewed the preceding
   steps. Never claim a target deployment was tested based only on unit tests.

## Data lifecycle policy

The purge worker records the policy version and its configured day limits in
each `worker_tasks.details_json`. Its implementation is
`RETENTION_POLICY_VERSION` in `backend/app/services/retention.py`.

| Data type | Default retention | Purgeable? | Current behavior |
| --- | --- | --- | --- |
| Raw detections | 30 days (`DETECTION_RETENTION_DAYS`) | Yes | Retention worker deletes expired detection rows; related incidents and history remain |
| Evidence media | 30 days until eligible (`RETENTION_DAYS`) | By reviewed request | Worker reports eligible media; it never deletes media. A different administrator must approve a request with a reason |
| Video asset metadata | Indefinite | No | Retained with `deleted_at` and cleared storage key after approved media deletion |
| Incidents | Indefinite | No | Close incidents; hard deletes are rejected |
| `incident_actions` | Indefinite | No | Append-only history |
| `audit_logs` | Indefinite in this prototype | Not currently implemented | No purge API/job; never silently purge. Any future purge requires a reviewed, audited process |

Raw detections are high-volume debug data and their purge does not remove
incidents, `incident_actions`, or `audit_logs`. Audit retention is independent
of evidence and detection retention. The application currently keeps audit rows
indefinitely; a reviewed audit-purge workflow is not implemented.

## Reviewed media deletion

An authenticated operator, manager, or administrator may request media
deletion with a non-empty reason. A different administrator must approve with
a reason. Approval removes the original and related private media objects,
retains relational metadata, and logs the irreversible action. Failed storage
deletions remain approved for retry by the same reviewer. The retention worker
does not bypass this review.

Incidents are closed, not deleted. ORM guards and migration-installed
SQLite/PostgreSQL triggers reject incident hard deletes. Audit rows are
append-only through ORM guards and database triggers. User accounts referenced
by history are deactivated rather than deleted.

## Integrity reporting

Run `python -m scripts.integrity_report` weekly and retain the output with the
operational reports. It reconciles database counts with listed media objects
and reports missing media, orphaned evidence/detections, and unreferenced media
object identifiers. It does not repair or delete anything. Investigate missing
orphaned evidence and missing media; do not treat a report as permission to
purge.

## Definition of done

- [ ] Backup and restore tested and dated against each target environment;
      media is included in the tested backup set.
- [x] Integrity report script exists and is report-only.
- [x] Retention policy is documented and referenced in purge worker task records.
- [x] Footage deletion requires a reason and a different administrator's
      approval; regression-tested.
- [x] Incidents and audit rows have no hard-delete API; ORM/database guards
      reject hard deletion.
