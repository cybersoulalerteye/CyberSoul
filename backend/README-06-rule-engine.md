# README 06 — Rule Engine & Prioritisation
# CyberSoul AlertEye Backend

## Routes

| Method and route | Behavior |
| --- | --- |
| `GET /api/rules` | List organisation rules visible to the caller's sites |
| `POST /api/rules` | Admin/Manager create a site rule; Admin may create an organisation-wide rule |
| `GET /api/rules/:id` | Read one rule in the caller's organisation and site scope |
| `PATCH /api/rules/:id` | Admin/Manager update fields or enable/disable; audited |
| `POST /api/rules/:id/preview` | Dry-run detections and explain candidate decisions; no writes |

Rules support `restricted_zone_intrusion`, a normalized polygon in `[0,1]`
coordinates, persistence and cooldown seconds, an optional local-time window,
priority, enablement, and an optional site. Polygons require at least three
distinct points and reject self-intersections. Site rules take precedence over
organisation-wide rules. Rule records are scoped to an organisation; operators
and viewers can read only rules for their assigned sites.

## Evaluation

`app.rules.priority.evaluate_detections` accepts recorded detections ordered by
frame timestamp. It checks the detection center against the polygon, requires
the `person` label for this event type, associates tracked rows by tracker ID,
and associates untracked boxes with IoU/time matching. It emits at most one
candidate per qualifying track within the configured cooldown grouping window
(with a 30-second minimum matching the incident dedupe window). Candidates below
the configured persistence threshold are omitted. The preview route accepts
normalized `bbox` objects (`x,y,w,h`, `x1,y1,x2,y2`,
`left,top,width,height`, or `center_x,center_y`) and returns the same candidate
explanations without creating incidents. Persisted detections use `x,y,w,h`.

The incident lifecycle service uses the selected enabled rule and records a
human-readable `priority_reason`. Priority uses rule configuration, restricted
zone, after-hours window, and persistence factors only. Detector confidence is
not read by prioritisation. Cooldown is expressed in seconds on the rule and
same-track repeated detections in a batch are grouped into one candidate; the
incident service's dedupe key also prevents repeated submissions for the same
asset, track, and time bucket.

This rule engine supports recorded evidence processing only. A person
detection is not an inference about intent or wrongdoing. Violence and
accident detection are outside this MVP scope.

## Audit and migration

Rule creation and updates are written to `audit_logs`. Revision
`0005_rule_tenancy` adds organisation scoping to rules and backfills existing
site-specific rules from their site's organisation. Run `alembic upgrade head`
from `backend/`.
