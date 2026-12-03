# README 03 — Authentication, Users & Authorisation
# CyberSoul AlertEye Backend

## Purpose and current boundary

This is prototype-grade authentication for the single-instance Flask backend.
It provides password hashing, signed cookie sessions, backend role checks,
site assignments, and audit events. It is not a production identity system.
MFA, SSO, account recovery, email invitations, distributed throttling, CSRF
tokens, and session revocation are not implemented. Do not use it to protect
real customer footage or deploy as an enterprise identity service without a
security review and production hardening.

## Authentication method

- Passwords are hashed with bcrypt (work factor 12); plaintext is never stored.
- Login creates a Flask signed session cookie containing only the user ID.
  The user and their current active state and role are loaded from the database
  for every request; authorization does not trust role data from the cookie.
- Cookies are HTTP-only, SameSite Strict, Secure when `FLASK_ENV=pilot`,
  and expire after 12 hours. `SECRET_KEY` must come from the environment.
- Logout clears the browser cookie. A copied cookie cannot be revoked and may
  remain usable until expiry; disabling the account blocks it on the next
  request.
- Passwords must contain at least 12 characters for account creation/change
  and may use at most 72 UTF-8 bytes (bcrypt limit).
- Login errors use the same message for unknown email, wrong password, and
  inactive account. No email address is written to failed-login audit details.
- Email is case-insensitively unique within an organisation. Because this
  prototype login form does not select an organisation, a matching email in
  multiple organisations is treated as ambiguous and authentication fails
  closed.

## Roles and site scope

| Role | Access |
| --- | --- |
| Admin | User administration and all sites in the organisation |
| Manager | All sites in the organisation; no user administration endpoint |
| Operator | Assigned sites only |
| Viewer | Assigned sites only |

The `user_sites` join table stores operator/viewer assignments. Managers and
admins receive organisation-wide site access based on `sites.org_id`; changing
a user to either role clears explicit assignments. A site assignment is
accepted only when the site belongs to the acting admin's organisation.
Incident and evidence repository reads require a site ID set and return no
records for an empty set. Routes can use `@require_role(...)` and
`@require_site_scope` to enforce these checks before reading site data.
Assignments cascade when their user or site is deleted; sites referenced by
incidents or rules cannot be deleted until those references are removed through
the reviewed lifecycle. User API responses are explicit projections and never
include password hashes.

## Endpoints

| Method and route | Access | Behavior |
| --- | --- | --- |
| `POST /api/auth/login` | Public | Validates credentials and sets the session cookie |
| `POST /api/auth/logout` | Public | Audits signed-in logout and clears the cookie |
| `GET /api/auth/me` | Signed in | Returns the current user, role, and accessible sites |
| `POST /api/auth/change-password` | Signed in | Verifies current password, saves a new hash |
| `GET /api/users` | Admin | Lists users in the admin's organisation |
| `POST /api/users` | Admin | Creates a user with a supplied initial password (no email invite is sent) |
| `GET /api/users/:id` | Admin or self | Returns a user in the same organisation |
| `PATCH /api/users/:id` | Admin | Changes role, active state, and/or site assignments |
| `GET /api/auth/sites/:site_id/incidents` | Signed in with site access | Example site-scoped incident query |

Unauthenticated requests receive 401, disallowed roles/sites receive 403, and
user lookups outside the current organisation return 404. Responses use the
standard API error envelope.

## Audit events

The append-only `audit_logs` table records login success/failure, logout,
password change, user creation, active-state changes, role changes, and site
assignment changes. Failed logins use null user and organisation IDs so the
response and audit data do not reveal whether an email exists. Passwords and
submitted emails are not included in event details.

## Failed-login throttling

The login endpoint allows five failed attempts per client IP in a 15-minute
window, then returns 429. Successful login clears that IP's failure count.
This counter is in process memory: it resets on restart and is not shared by
multiple workers. The app uses the direct remote address and does not trust
forwarded IP headers by default. This is a basic prototype limit, not a
distributed brute-force defense.

## Configuration and deployment notes

Set a random, private `SECRET_KEY` and the database URL in the environment.
Only enable `SESSION_COOKIE_SECURE` behind HTTPS in pilot. TLS termination
is a deployment responsibility and is not claimed by this Flask app. Cookie
sessions have no CSRF token yet; any browser-facing production deployment must
add and verify CSRF protection before enabling state-changing requests.
Do not claim MFA, SSO, enterprise identity, or production-grade authentication.

Apply schema changes with `alembic upgrade head` or
`flask --app wsgi db upgrade`. Revision `0002_auth_scope` adds `user_sites` and
allows anonymous authentication audit events. Revision
`0009_core_identity_schema` adds the per-organisation email/site constraints
and assignment delete behavior.

To bootstrap a new organisation and its first administrator, apply migrations
then run this interactive command from `backend/` (the password is prompted
without echo and is never accepted as a command-line argument):

```powershell
python -m scripts.create_admin --organisation "Example Organisation" --email admin@example.com
```
