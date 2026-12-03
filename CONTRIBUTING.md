# Contributing

## Database changes

1. Update SQLAlchemy models under `backend/app/models/`.
2. Generate a reviewed Alembic migration from `backend/`:

   ```powershell
   python -m flask --app wsgi db migrate -m "describe the schema change"
   ```

3. Inspect the migration. Keep table/column names in `snake_case`, foreign keys
   suffixed with `_id`, enum values as strings with check constraints, and
   timestamps timezone-aware through `UTCDateTime`.
4. Ensure every new table has a UUID v4 primary key (unless it is an
   association table), `created_at`, and `updated_at` when mutable. Use
   `deleted_at` for reviewed soft-deletion workflows.
5. Use SQLAlchemy/Alembic portable operations only. No raw SQLite-only SQL,
   SQLite `AUTOINCREMENT`, reliance on SQLite dynamic types, or unguarded
   dialect-specific DDL. If engine-specific behavior is necessary, isolate it
   by dialect and provide equivalent behavior for SQLite and PostgreSQL.
6. Apply migrations and check schema drift on SQLite. PostgreSQL 16 migration
   apply and schema drift checks run in CI.
7. Update [the database strategy](database/README-01-database-strategy.md) and
   [the schema reference](backend/README-02-database-schema.md) when
   conventions, tables, or supported engines change.

Never hand-edit a deployed schema. Do not include production credentials,
password hashes, or unnecessary personal data in fixtures, logs, or docs.
