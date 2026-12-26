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
priority, enablement, and an optional site. Polygon writes require at least
three distinct points and reject self-intersections. Time windows use `days`
from Sunday (`0`) through Saturday (`6`) and `from`/`to` in `HH:MM`; legacy
`start`/`end` input remains accepted. Omitting `days` means every day. Overnight
windows continue into the next day, with the selected day applying to the
window's start. Persistence is an integer from 0 to 3600 seconds, and cooldown
is an integer from 0 to 86400 seconds. Site rules take precedence over
organisation-wide rules. Rule records require an organisation; operators and
viewers can read only rules for their assigned sites.

## Rule versions and priority history

Rule creation stores version 1 in `rule_versions`. A material update increments
`rules.version` and appends a full configuration snapshot; a no-op update does
not create a new version. Snapshots are retained for audit rather than
overwritten. The `version` is included in rule API responses.

Each rule-driven incident stores `rule_id`, `rule_version`, its human-readable
`priority_reason`, and the structured `priority_factors_json` used when it was
created. The referenced version snapshot is retained even after the current
rule changes. Existing incidents are linked to version 1 when their creation
action identifies a matching rule; unknown historical references remain
unlinked rather than being guessed.

Priority begins with the rule's configured baseline. A restricted-zone factor
can raise Low to Medium; an active time window and persistence meeting a
positive threshold add factors, and two or more factors raise the result to
High. Factors and the resulting reason are stored at incident creation, not
recomputed for later reads. Detector confidence is never a factor.

## Evaluation

`app.rules.priority.evaluate_detections` accepts `list[TrackedDetection]`
(`{label, confidence, bbox, frame_ts_s, tracker_id}`) for one recorded asset,
ordered by `frame_ts_s`, without importing detector or YOLO modules. The ML
module provides detection context only and never creates incidents or decides
priority or false-positive disposition.

`evaluate_detections` checks the detection center against the polygon, requires
the `person` label for this event type, associates tracked rows by `tracker_id`,
and associates untracked boxes with IoU/time matching. It emits zero or one
incident candidate per qualifying track within the configured `cooldown_s`
grouping window (with a 30-second minimum matching the incident dedupe window).
Candidates below the configured `persistence_s` threshold are omitted, and an
empty detection list validly emits zero candidates. Detector confidence is
filtered at the detector boundary (`DETECTOR_CONFIDENCE` / `DETECTOR_CONF`),
stored on `detections`, and never read as a rule threshold or priority factor.
False-positive incidents remain expected downstream review items that operators
label `false_positive`. The preview route accepts normalized `bbox` objects
(`x,y,w,h`, `x1,y1,x2,y2`, `left,top,width,height`, or `center_x,center_y`)
with optional `confidence` and returns the same candidate explanations without
creating incidents. Persisted detections use `x,y,w,h`.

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
site-specific rules from their site's organisation. Revision
`0013_rule_versioning` enforces rule bounds, captures rule snapshots, and adds
incident rule-version references. Run `alembic upgrade head` from `backend/`.
