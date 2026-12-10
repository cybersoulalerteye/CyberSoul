# README 01 — Database Strategy, Environments & Conventions
# CyberSoul AlertEye Database

## Purpose

Define the database engine strategy, environment topology, naming conventions,
and shared schema rules. The backend's current schema details live in
[backend/README-02-database-schema.md](../backend/README-02-database-schema.md).
Backup and retention operations are defined in this
[data lifecycle runbook](README-08-backups-restore-data-lifecycle.md).
Index and query guidance is defined in
[README 09](README-09-indexes-performance-query-conventions.md).
Tenant boundaries and production isolation readiness are defined in
[README 10](README-10-multi-tenancy-row-level-isolation.md).

## Engine strategy

- SQLite is the single-instance development/test prototype engine.
- PostgreSQL is required for controlled pilot operation.
- Production remains planned and is not an available application environment.
- SQLAlchemy and Alembic own all schema changes. Never edit a deployed schema
  by hand.
- ORM queries, constraints, and migrations must work on both SQLite and
  PostgreSQL. Avoid dialect-specific behavior unless it is isolated behind an
  explicit dialect branch with equivalent behavior on both engines.
- Do not use SQLite dynamic typing, `AUTOINCREMENT`, or other SQLite-only
  schema behavior.

The pilot app factory rejects SQLite URLs. `DATABASE_URL` must select the
PostgreSQL dialect when `FLASK_ENV=pilot`.

## Environments

| Environment | Engine | Purpose | Reset policy |
| --- | --- | --- | --- |
| `development` | SQLite | Local development and iteration | Disposable |
| `test` | SQLite in-memory or temporary file | Automated tests | Reset each run |
| `pilot` | PostgreSQL | Controlled operation with real-like data | Never reset blindly; backups required |
| `production` | PostgreSQL (planned) | Not defined or supported | Backups required before definition |

Use the SQLite URL in `.env.example` only for local development. Supply the
pilot PostgreSQL URL from deployment secret management; never commit a real
database URL or credentials.

## Conventions

- Tables and columns use plural table names and `snake_case`; foreign keys end
  in `_id`.
- New entity primary keys use UUID v4 values represented with SQLAlchemy
  `Uuid(as_uuid=True)`. Audit rows also use UUIDs; a `bigserial` audit key is
  not currently required.
- Many-to-many association tables may use their natural composite key.
- Timestamps are UTC instants. Use `created_at` on every table; use
  `updated_at` for mutable entities and `deleted_at` for soft deletion.
  PostgreSQL stores timezone-aware `timestamptz`; SQLite stores a UTC-naive
  representation and the ORM restores UTC awareness.
- `UTCDateTime` requires timezone-aware values, normalizes values to UTC, and
  rejects naive input.
- Boolean fields use the `is_*` prefix. Durations use seconds and an `_s`
  suffix. No money units are currently used.
- Enum values are stored as text with portable check constraints; native
  PostgreSQL enum types are not used.
- New schema behavior belongs in a reviewed Alembic migration. Do not put
  business logic in database triggers. Narrow triggers may enforce integrity
  invariants such as append-only history or prohibiting incident hard deletes.
- Avoid persisting secrets or logging password hashes and unnecessary raw PII.

## Existing schema deviations

Incidents use UUID primary keys and retain a separate unique short code for
human-facing references and existing API URLs. Worker heartbeats use a
worker-name natural key. `user_sites` is a many-to-many association and has a
composite primary key.

## Verification

SQLite migrations and schema drift are checked in CI. A separate PostgreSQL 16
CI service applies the same migration history and checks the resulting model
schema. This CI check demonstrates migration compatibility; it does not certify
production operations.

Run locally from `backend/`:

```powershell
python -m flask --app wsgi db upgrade
python -m flask --app wsgi db check
python -m pytest
```

## Ownership and change review

The data owner is the Founder until operational roles are assigned. Every
schema change requires a migration, review, SQLite/PostgreSQL compatibility
checks, and an update to the schema documentation where applicable.

See [CONTRIBUTING.md](../CONTRIBUTING.md) for the database contribution checklist.

## Definition of done

- [x] SQLite migration history applies and model/schema drift check is clean.
- [x] PostgreSQL pilot URLs are required by configuration; PostgreSQL migration
  apply/drift checks are configured in CI.
- [x] UTC-aware ORM timestamp handling is tested and applied to every table.
- [x] Database naming and migration conventions are documented in
  [CONTRIBUTING.md](../CONTRIBUTING.md).
- [ ] Legacy incident and worker-heartbeat primary-key deviations are migrated
  or retained as explicitly reviewed exceptions before production is defined.
