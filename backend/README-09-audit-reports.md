# README 09 — Audit Log, Reporting & Export APIs
# CyberSoul AlertEye Backend

## Audit log

Audit rows use ordered 64-bit IDs, require an organisation, and are append-only
through ORM guards and SQLite/PostgreSQL triggers. All application writes go
through `AuditRepository.record` from a service; unsupported action/object
types and sensitive details fail explicitly. API action names use the shared
taxonomy: `view`, `export`,
`status_change`, `assign`, `resolve`, `delete_request`, `footage_view`,
`footage_export`, `retention_change`, `permission_change`, `login`, `logout`,
`login_failed`, and `handover_ack`. Object types are `incident`, `evidence`,
`user`, `rule`, `source`, `site`, `org`, `handover`, and `auth`. Legacy action
and object names are preserved in sanitized `legacy_action` and
`legacy_object_type` details when normalized.

`GET /api/audit?user=&action=&object_type=&object_id=&from=&to=&site=&page=`
returns up to 100 entries per page, newest first. `from` is inclusive and `to`
is exclusive; both must include a timezone. `object_type` plus `object_id`
retrieves an object's history. Site-scoped roles see entries for authorized
operational objects and their own authentication events. Admins and managers
can see organisation events. A supplied site must be within the actor's
authorized sites.

`GET /api/audit/export.csv` applies the same filters and authorization. CSV is
UTF-8, RFC 4180 with CRLF rows and a stable header. The export itself is recorded
as `export` after the filtered rows are collected.

Audit details contain sanitized operational metadata. Credentials, tokens,
contact details, public URLs, and storage paths are rejected; free-form
deletion reasons remain on the reviewed request record and are represented in
the audit entry by their length only. Unknown or throttled login failures with
no account to scope them to are attached to a reserved internal
`System Audit Events` organisation and are not returned in tenant audit views.

Audit retention is separate from media and detection retention. Audit rows are
retained indefinitely by the current application, which exceeds the one-year
minimum. No audit purge API or job exists; the database triggers reject
deletion. Any future purge must have a reviewed request and record
`retention_change`. Monthly partitioning and configurable audit purging are
not implemented.

The pilot database role must be distinct from the migration/table-owner role
and must not inherit owner privileges. Deployment should grant the runtime
role only `SELECT`/`INSERT` on `audit_logs` (plus sequence usage) and revoke
`UPDATE`/`DELETE`. The application cannot verify PostgreSQL role grants;
`/api/security/posture` reports that control as `REQUIRED` until independently
reviewed.

## Reports

All report endpoints accept UTC `from` (inclusive), `to` (exclusive), and
`site` filters. Every metric includes a definition and `insufficient_data`.
Values are null when the current schema does not provide enough observations.

- `GET /api/reports/metrics`: incident frequency per selected site per week,
  alert burden counts, median verification time, response ownership, closure
  time, and evidence retrieval time.
- `GET /api/reports/quality`: operator review label counts and percentages,
  plus count differences from the preceding equal-length period. These are
  review labels, not model accuracy.
- `GET /api/reports/funnel`: current counts and median elapsed seconds for
  New → Assigned → Acknowledged → Investigating → Escalated → Resolved → Closed.
- `GET /api/reports/export.csv`: incident rows for the requested date/site
  filters, stable CSV columns, with per-incident `exported` timeline actions
  and org-wide audit events recorded.

Incident detail and action-timeline reads append a `viewed` action to that
incident's immutable timeline and a corresponding org-wide `view` audit event.
Each incident included in an incident CSV export receives an `exported`
timeline action; the audit log also records the per-incident export and the
filtered export request. The two logs have distinct scope: `incident_actions`
is the operational history for one incident, while `audit_logs` is the
organisation-wide security and accountability record.

The schema does not record evidence retrieval completion durations, so
`evidence_retrieval_median_s` is returned as null with
`insufficient_data: true`; no duration is inferred from access events. The
current data also has no shift schedule, so problem frequency is normalized by
selected sites and elapsed weeks rather than shifts.

The incident list accepts the same `from`, `to`, and `site` filters as the
reports CSV, so both use the same creation-time range and site scope. CSV cells
are escaped by the standard CSV writer and formula-leading values are prefixed
to prevent spreadsheet formula execution.
