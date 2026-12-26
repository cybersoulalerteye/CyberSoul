# README 03 — Authentication, Users & Authorisation
# CyberSoul AlertEye Backend

## Purpose and current boundary

This is prototype-grade authentication for the single-instance Flask backend.
It provides password hashing, organisation signup, signed cookie sessions,
optional Google Identity Services sign-in, backend role checks, site
assignments, and audit events. It is not a production identity system.
MFA, enterprise SSO, account recovery, email invitations, distributed
throttling, CSRF tokens, and session revocation are not implemented. Do not use it to protect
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
- New passwords must contain at least 12 characters, uppercase and lowercase
  letters, a number, and a symbol. Whitespace is rejected. Passwords may use at
  most 72 UTF-8 bytes (bcrypt limit). The signup form can generate an 18-character
  password with these properties.
- `POST /api/auth/register` creates a new organisation and its first admin
  in the database, hashes the password, audits account creation, and sends a
  six-digit email verification code. Sign-in is blocked until the code is
  verified. Email addresses are normalized to lowercase and unique across all
  organisations, with a database unique index as the final guard.
- Verification codes expire after 10 minutes, allow at most five guesses, and
  can be resent once per minute. Only an HMAC digest is stored. SMTP must be
  configured for email/password registration and administrator-created users.
- Google sign-in is optional. The browser obtains a Google ID credential and
  the backend verifies its audience, issuer, expiry, and verified email before
  looking up or creating a database user. A Google signup creates an
  organisation and admin using the organisation name entered in the form.
  Existing accounts can be linked by their verified email. Google-only users
  receive a random unusable password hash; they can sign in with Google.
- Login errors use the same message for unknown email, wrong password, and
  inactive account. An account with a correct password but unverified email is
  directed to verification. No email address is written to failed-login audit
  details.
- Email is case-insensitively unique across the database, so authentication
  resolves to one account without an organisation selector.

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
| `POST /api/auth/register` | Public | Creates an organisation and first admin, then sends an email verification code |
| `POST /api/auth/verify-email` | Public | Verifies the six-digit code and sets the session cookie |
| `POST /api/auth/verification/resend` | Public | Resends an OTP, with a generic response and 60-second cooldown |
| `GET /api/auth/google/config` | Public | Reports whether Google sign-in has a server client ID configured |
| `POST /api/auth/google` | Public | Verifies a Google ID credential, links/creates a database user, and sets the session cookie |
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
For Google sign-in, set `GOOGLE_CLIENT_ID` in the backend environment and the
same public ID as `VITE_GOOGLE_CLIENT_ID` in `frontend/.env.local`. In Google
Cloud Console, register the development origins used by the browser, such as
`http://localhost:5173` and `http://127.0.0.1:5173`. The frontend ID is public;
do not put a client secret in frontend configuration. Email/password signup
and sign-in work without Google configuration, but email/password registration
requires SMTP settings: `SMTP_HOST`, `SMTP_PORT`, and `SMTP_SENDER`; optional
credentials use `SMTP_USERNAME` and `SMTP_PASSWORD`. `SMTP_STARTTLS=true` is
the default. Google accounts are accepted only when Google's verified email
claim is true. Do not claim MFA, enterprise SSO, or production-grade
authentication.

Apply schema changes with `alembic upgrade head` or
`flask --app wsgi db upgrade`. Revision `0002_auth_scope` adds `user_sites` and
allows anonymous authentication audit events. Revision
`0009_core_identity_schema` adds the per-organisation email/site constraints
and assignment delete behavior. Revision `0019_user_google_identity` adds the
unique Google subject field used for identity lookup. Revision
`0020_unique_email_and_email_otp` adds global case-insensitive email uniqueness
and the verification state/code metadata.

To bootstrap a new organisation and its first administrator, apply migrations
then run this interactive command from `backend/` (the password is prompted
without echo and is never accepted as a command-line argument):

```powershell
python -m scripts.create_admin --organisation "Example Organisation" --email admin@example.com
```
