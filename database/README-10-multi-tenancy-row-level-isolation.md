# README 10 — Multi-Tenancy, Row-Level Isolation & Production Readiness
# CyberSoul AlertEye Database

## Purpose

Describe the current application-enforced tenant boundary and the remaining
work required for a controlled PostgreSQL pilot and any production-like
multi-tenant deployment. A passing application test is not a database isolation
guarantee.

## Tenancy model and current state

- Development and test use SQLite. Pilot configuration requires PostgreSQL.
- Tenant-owned root rows use `org_id` directly on `users`, `sites`, `incidents`,
  `rules`, and `audit_logs`.
- Related tenant data derives its scope through its owning foreign key:
  `video_sources` and `video_assets` reference a site; `processing_jobs`,
  `detections`, and deletion requests reference video assets; evidence and
  incident actions reference incidents; rule versions reference rules.
  Repository reads must join or constrain through the owning row and an
  authorized site/org context. Operational worker tasks and heartbeats are
  deployment-wide records, not tenant-owned records.
- Org-aware login is not available. Login by email fails closed if the email
  identifies users in more than one organisation.
- Application-level scope is enforced on incident, media, and audit reads.
  Cross-organisation denial tests cover those API paths. This does not prove
  that every current or future query is correctly scoped.
- PostgreSQL Row-Level Security (RLS) is **PLANNED**, not implemented. Until it
  is built and validated, the database does not independently enforce tenant
  isolation. Production multi-tenancy is not certified.

Keep the org/site foreign-key columns indexed. Direct organization indexes
exist on `users`, `sites`, `rules`, and `incidents` (including its
`(org_id, site_id, status)` composite), and `audit_logs` has an
`(org_id, created_at)` index. Related tables index the foreign keys used to
reach their tenant owner. Before adding an index, review the query and measure
its write/storage trade-off; see [README 09](README-09-indexes-performance-query-conventions.md).

## Organization-scope rules

- Tenant-facing services obtain allowed sites from the authenticated user's
  organization and site assignments. Empty site scope returns no rows.
- List and detail access must apply organization/site predicates in SQL before
  pagination. Do not fetch a global result set and filter it in Python.
- Evidence/media authorization derives from the owning asset's site; audit
  history is constrained by `audit_logs.org_id` and, for site-scoped users, by
  the referenced operational object's site.
- Never trust a client-supplied `org_id` or site identifier without resolving
  it against the authenticated user's organization and permissions.
- When a table contains both `org_id` and a site/owner foreign key, writes
  must ensure those owners belong to the same organization. Reads must not
  treat an inconsistent row as authorized merely because one foreign key is
  accessible.
- Every new tenant-scoped repository method requires an explicit tenant or
  authorized-site context. A missing scope is a defect, not an org-wide
  default.

## RLS adoption plan — planned

RLS is not part of the current application or migrations. When adopted:

1. Inventory tenant-owned tables and establish a reliable tenant ownership
   path for each one. Add direct `org_id` columns only where joins cannot
   reliably enforce the ownership path; backfill before making them required.
2. Add reviewed PostgreSQL migrations with a deny-by-default policy for each
   tenant-owned table. A policy may use
   `org_id = NULLIF(current_setting('app.org_id', true), '')::uuid`; a missing
   tenant context must match no tenant rows.
3. Set tenant context with transaction-local state (for example
   `SET LOCAL app.org_id = ...`) for every request/job transaction. Never leave
   a tenant setting on a pooled connection after the transaction ends.
4. Run the application as a dedicated non-superuser role without
   `BYPASSRLS`. Do not rely on table-owner behavior; test ownership and
   `FORCE ROW LEVEL SECURITY` requirements explicitly.
5. Test reads and writes across two organizations through both the app and
   direct SQL using the application role. Include missing-context, wrong-org,
   pooled-connection reuse, background-job, and rollback cases.
6. Roll out in stages: deploy compatible schema, verify policies in a
   non-production PostgreSQL environment, then enable enforcement before any
   production-like multi-tenant use.

Until these steps are implemented, tested, and reviewed, the posture control
`postgres_rls` remains `REQUIRED`.

## Production-readiness checklist

`GET /api/security/posture` exposes the controls below. `CONFIGURED` means a
specific code control has tests or an operator has supplied a verifiable
deployment attestation. It is not a certification. Deployment properties
that the running process cannot inspect stay `REQUIRED`.

| Checklist item | Posture control | Current state |
| --- | --- | --- |
| SQLite/PostgreSQL migration compatibility | `postgresql_migrations` | REQUIRED for target deployment; migration checks in CI do not attest a pilot upgrade |
| Dedicated non-superuser database role | `database_app_role` | REQUIRED |
| Audit role has INSERT/SELECT only | `audit_db_privileges` | REQUIRED; ORM/database append-only protections do not replace role grants |
| Application org/site scoping | `application_tenant_scoping` | CONFIGURED for tested incident, media, and audit paths; not a universal proof |
| PostgreSQL RLS | `postgres_rls` | REQUIRED; planned, not implemented |
| Current database and media backups plus restore test | `backup_restore` | REQUIRED until current verified status is recorded |
| Pool sizing / external connection pool | `connection_pooling` | REQUIRED; target connection limits are not attested |
| Slow-query logging and long-query monitoring | `slow_query_monitoring` | REQUIRED |
| Retention worker schedule and logs | `retention_schedule` | REQUIRED; worker exists, production schedule is unverified |
| Integrity report schedule and review | `integrity_report_schedule` | REQUIRED; report script exists, schedule is unverified |
| Encryption at rest | `encryption_at_rest` | REQUIRED until verified with the deployment provider |
| Secret manager for database credentials | `secret_management` | REQUIRED; runtime/source-control status cannot prove secret-manager use |

Other controls, including TLS termination and external alerting, are also
reported in the posture API. Overall status remains `REQUIRED` while any
required deployment control is unresolved. See
[backend README 10](../backend/README-10-config-security-deployment-testing.md)
for the full security posture.

## Migration safety

- Make schema changes backward-compatible where possible: add nullable
  columns, backfill, then constrain in a later reviewed step.
- Do not run destructive migrations against a pilot without a verified backup
  and explicit approval.
- Provide a downgrade for reversible migrations. If a change is intentionally
  one-way, document the reason and recovery procedure in the revision and its
  runbook.
- Test upgrades and downgrades against SQLite and PostgreSQL where supported;
  CI compatibility is not a substitute for an approved target-environment
  change.

## Claims boundary

Do not claim multi-tenant isolation, RLS enforcement, verified encryption at
rest, or production readiness until the relevant controls are implemented,
tested on the target configuration, and dated. The database stores recorded
assets and operational metadata; it is not a live-camera integration claim.

## Definition of done

- [x] Root tenant tables carry indexed `org_id`; related tenant tables have
  documented ownership paths and indexed foreign keys.
- [x] Cross-organisation denial tests cover incidents, evidence/media, and
  audit reads.
- [ ] Dedicated least-privilege app role and audit grants verified on pilot.
- [ ] RLS adoption plan implemented and tested, or strict application scoping
  independently reviewed across every tenant-facing query.
- [x] Posture API exposes tested application scoping separately from
  production isolation and reports unverified deployment controls as REQUIRED.
- [x] RLS is documented as PLANNED; no production multi-tenant claim is made.
- [ ] Target deployment checklist is fully green, reviewed, and dated.
