# README 04 — Incident Lifecycle Service
# CyberSoul AlertEye Backend

## Purpose and current boundary

This service creates and manages operational incidents from recorded evidence
or accepted detections. All reads and mutations are site-scoped and audited.
Detection confidence is not used for priority and is not returned by this API.
The evidence rows created by this prototype store a logical source-asset and
time-range reference; the API does not extract or copy a clip file.

## Endpoints

| Method and route | Behavior |
| --- | --- |
| `GET /api/incidents` | List with `status`, `label`, `priority`, `site`, `q`, and `limit` filters |
| `GET /api/incidents/:id` | Detail, evidence metadata, action timeline, and related IDs |
| `POST /api/incidents` | Create from an evidence clip (`video_asset_id`, clip bounds) or detection group |
| `PATCH /api/incidents/:id/status` | Apply one allowed status transition; optional note |
| `PATCH /api/incidents/:id/label` | Record a review label; duplicate requires a same-site related incident |
| `POST /api/incidents/:id/assign` | Assign an eligible active user; changes `new` to `assigned` |
| `POST /api/incidents/:id/notes` | Add a plain-text timeline note |
| `POST /api/incidents/:id/escalate` | Escalate from `investigating` with a reason |
| `GET /api/incidents/:id/actions` | Read-only timeline |
| `GET /api/incidents/:id/export.csv` | Export a single incident |
| `GET /api/incidents/export.csv` | Export the current list filters |

All endpoints require authentication. Admin, Manager, and Operator can mutate;
Viewer is read-only. Every incident read applies the caller's authorized site
IDs inside the repository. Inaccessible incident IDs return 404.

Incidents have UUID primary keys and unique short codes. The API continues to
use the short code in `id`, routes, action references, and CSV exports; evidence
and incident-action foreign keys use the internal UUID.

## Status machine

```text
new → assigned → acknowledged → investigating → escalated → investigating
                                              ↘ resolved → closed
```

Explicit transitions are: `new → assigned`; `assigned → acknowledged`;
`acknowledged → investigating`; `investigating → escalated|resolved`;
`escalated → investigating|resolved`; and `resolved → closed`. Assignment
requires an owner before status can become `assigned`. Any invalid transition
returns 409 with the current state and allowed next states. `closed` is
terminal; no further incident mutations are allowed.

Resolution requires a `genuine` or `duplicate` review label. By default an
`uncertain` label cannot be resolved. An operator may enable the explicit
prototype setting `ALLOW_UNCERTAIN_RESOLUTION=true`; in that mode, resolving
an uncertain incident also requires a non-empty note. False-positive labels
do not satisfy the resolution rule.

## Review labels and duplicates

Labels are `genuine`, `false_positive`, `duplicate`, and `uncertain`. They are
operator judgments, not model accuracy. Each label is written to the incident
and to an immutable `incident_actions` timeline entry with actor, timestamp,
and from/to values. A duplicate label requires a related incident from the same
site; the duplicate incident stores the related incident's short code in
`related_incident_ids_json`. The related incident is not mutated.

Detection groups must use one asset, share one tracker (or one untracked label),
and fit within the same 30-second frame-time bucket. The current schema has no
detection-to-rule foreign key, so the deduplication key uses site, asset, event
type, tracker/label, and time bucket. The unique `dedupe_group_key` index makes
repeated submissions of the same group return the existing incident. Rule
selection is independent: an enabled matching event-type rule is required, a
site-specific rule takes precedence over a global rule, and the selected rule
supplies the priority and human-readable reason. Detection confidence never
affects priority.

An incident has no foreign key to raw detection rows. Evidence is represented
by the asset and clip time range, while detection IDs used during creation are
retained only in the action payload.

Raw detections are retained separately for 30 days by default
(`DETECTION_RETENTION_DAYS`); this purge does not remove incidents or audit
history.

## Audit and data handling

Every create, transition, label, assignment, note, escalation, incident detail
or timeline view, and CSV export adds an `audit_logs` row with actor, event, IP
when supplied, and relevant details. Incident views and exports also append
`viewed`/`exported` entries to `incident_actions`. That table is append-only at
the ORM and database levels; it stores action type, from/to values, optional
payload, optional user (null for system actions), and timestamp. Payloads must
not contain storage paths, secrets, or public media URLs. The org-wide
`audit_logs` records security-relevant events; `incident_actions` is the
incident-scoped operational timeline. Notes and status reasons reject HTML
markup and are returned as plain text in JSON; clients must not render them as
HTML. CSV string cells are escaped against spreadsheet formula input.

## Errors

- 404: incident or site-scoped object not found.
- 409: invalid transition, already assigned, closed incident, or resolution rule.
- 422: request validation, invalid evidence/detection group, missing rule, or
  invalid owner/related incident.
- 403: caller lacks role or site access.

## Data migration

Revision `0011_incident_detection_schema` migrates existing short-code incident
IDs to UUID primary keys, preserves the codes for API compatibility, and
backfills organisation ownership and UUID foreign keys. It also adds the
incident/detection constraints and indexes. Apply it with `alembic upgrade
head` or `flask --app wsgi db upgrade` from `backend/`.

## Verification

`tests/test_incidents.py` covers detection-group deduplication and invalid
status transitions. Run the backend suite from `backend/` with `pytest`.
