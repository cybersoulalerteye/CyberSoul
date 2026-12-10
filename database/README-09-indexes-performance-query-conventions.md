# README 09 — Indexes, Performance & Query Conventions
# CyberSoul AlertEye Database

## Purpose

Keep the SQLite prototype responsive and make PostgreSQL pilot queries
predictable without claiming performance that has not been measured. Add
indexes only for known query patterns, and record plan reviews before pilot
traffic is introduced.

## Baseline indexes

The following baseline indexes are present in the model metadata and migration
history through revision `0016_cursor_pagination_indexes`:

| Table | Indexed columns |
| --- | --- |
| `users` | `org_id`; `role`; unique `(org_id, lower(email))` |
| `sites` | `org_id` |
| `user_sites` | `(user_id, site_id)` primary key; `site_id` |
| `video_assets` | `site_id`; `status`; `source_id` |
| `processing_jobs` | `status`; `video_asset_id`; `queued_at` |
| `detections` | `(video_asset_id, label)`; `processing_job_id` |
| `incidents` | `(org_id, site_id, status)`; `(status, priority, created_at)`; `review_label`; unique `dedupe_group_key`; `(site_id, created_at, id)` for cursor pages |
| `evidence` | `incident_id`; `video_asset_id` |
| `incident_actions` | `(incident_id, created_at)`; `action_type`; `user_id` |
| `rules` | `org_id`; `site_id`; `event_type`; `enabled` |
| `audit_logs` | `(org_id, created_at)`; `(user_id, created_at)`; `(action, created_at)`; `(object_type, object_id)`; `(org_id, created_at, id)` for cursor pages |

Foreign-key indexes and the unique email, short-code, and deduplication
indexes are retained even where they are not repeated in this inventory.
Revision `0016` adds only the composite indexes that support the stable
incident and audit list order. Do not add a standalone or composite index
without a query need and a plan review; extra indexes increase write and
storage costs.

## Query conventions

- Apply organisation and authorized-site predicates in SQL before pagination.
  Authorization is not a post-pagination filter.
- Use deterministic cursor pagination ordered by `(created_at, id)`. List
  endpoints order newest first and compare both fields to handle timestamp
  ties. Do not use `OFFSET` for large tables.
- `GET /api/incidents` and `GET /api/auth/sites/{site_id}/incidents` accept
  `limit` (default 25, maximum 100) and an opaque `cursor`. Responses include
  `incidents`, `page_size`, and `next_cursor` (null at the end).
- `GET /api/audit` accepts `limit` (default 100, maximum 200) and an
  opaque `cursor`. Responses include `entries`, `page_size`, and
  `next_cursor`. The site/org scope and requested filters are applied before
  cursor pagination. A malformed cursor returns a validation error.
- Start from the first page after changing filters; a cursor continues the
  ordering boundary and is not a saved query.
- List projections should load only the columns serialized by the endpoint.
  The incident page, asset page, and user list use explicit ORM projections;
  audit rows select the fields needed by the audit response. Do not add
  `SELECT *` to raw SQL.
- Keep timestamps timezone-aware and compare UTC instants. Convert for display
  only in the API/client layer.
- Do not index JSON fields such as `bbox_json` or `details_json` without
  measured evidence that a specific query benefits.
- SQLAlchemy `ilike()` is portable across the supported dialects, but
  leading-wildcard searches (for example `%term%`) are not served by ordinary
  B-tree indexes. Keep those searches constrained and review their plans before
  increasing data volume.

CSV exports are explicit export operations rather than list-page queries.
They remain unpaginated and materialize their results in memory today; add
streaming or an explicit export cap before using them with large pilot datasets.
Likewise, time-range analytics intentionally read all matching incidents for
their calculations. These are known remaining scalability limits, not
performance claims.

## Portability

- Use SQLAlchemy expressions and portable types (`Uuid`, JSON, and
  timezone-aware timestamps); avoid relying on SQLite dynamic typing.
- Do not use dialect-specific date functions such as `strftime` in application
  queries. `COALESCE`, comparisons, `lower`, `replace`, and `CAST` used by the
  ORM must work on both supported engines.
- Normalize email case in application code and enforce uniqueness with the
  portable `lower(email)` index; do not require PostgreSQL `citext`.
- Store booleans as SQLAlchemy booleans.
- Dialect-specific statements belong only in reviewed migrations or
  database-specific operational scripts, with equivalent behavior where the
  application supports both engines.

## Performance targets and measurement

| Operation | Target | Current evidence |
| --- | --- | --- |
| List incidents (25/page) | < 150 ms in the prototype | Not benchmarked on a representative dataset |
| Incident detail | < 200 ms | Not benchmarked on a representative dataset |
| Upload to queued job (excluding transfer) | < 500 ms | Not benchmarked on a representative dataset |
| Detection retention purge | Completes within the configured maintenance window | Not measured against pilot-scale data |

These are targets, not verified service-level claims. Record the database
engine/version, dataset size, query filters, page size, warm/cold cache state,
and timing distribution for each measurement.

Before pilot, review and retain plans for at least these three query shapes:

1. Incident page: site scope, optional status/priority/date filters, descending
   `(created_at, id)` cursor, and a bounded limit. Review
   `ix_incidents_site_created_id` and the applicable filter indexes.
2. Audit page: organisation scope, optional action/user/date filters,
   descending `(created_at, id)` cursor, and a bounded limit. Review
   `ix_audit_logs_org_created_id` and the filter-specific composites.
3. Video worker claim: queued processing jobs ordered by
   `(queued_at, id)` with a single-row limit. Review the existing job indexes
   against the actual locking query and contention profile.

Use `EXPLAIN QUERY PLAN` on SQLite and `EXPLAIN (ANALYZE, BUFFERS)` on a
non-production PostgreSQL dataset. No representative dataset or recorded plan
review is included in this repository yet; do not mark the plan-review item
complete based only on migration or unit tests. A schema-only SQLite check
reported:

- The incident page uses `ix_incidents_site_created_id`; when multiple site IDs
  are combined, SQLite also reports a temporary B-tree for the global order.
- The audit page uses `ix_audit_logs_org_created_at` as a covering index for
  the order/key projection.
- The worker claim uses `ix_processing_jobs_status` and a temporary B-tree for
  `(queued_at, id)`.

These are planner observations on an empty schema, not benchmark results or a
substitute for representative-data and PostgreSQL plan reviews.

## Anti-patterns

- Unbounded list queries and `OFFSET` pagination on high-volume tables.
- N+1 reads in list endpoints; use a projection or a bounded join/select-in
  query.
- Leading-wildcard `LIKE`/`ILIKE` on large datasets without a reviewed plan.
- Indexing JSON or low-selectivity columns without measured benefit.
- Persisting a derived value that can drift from its source of truth.

## Definition of done

- [x] Baseline indexes are present in the model and migration history.
- [x] Incident and audit list endpoints use cursor pagination on
  `(created_at, id)`.
- [ ] All repositories and analytical/export paths have been reviewed for
  bounded reads and minimal projections.
- [ ] Plans for the three query shapes above have been reviewed and recorded
  against representative SQLite and PostgreSQL datasets.
- [ ] The performance targets have been measured and results recorded; no
  target is currently certified.
