# README 01 — Backend Architecture & Conventions
# CyberSoul AlertEye Backend

## Purpose

Define the backend skeleton, layering, configuration, and coding conventions
that every other backend README depends on.

## Stack

- Python 3.11+
- Flask application factory
- SQLite for development and tests; PostgreSQL is required for the controlled
  pilot
- SQLAlchemy and Alembic through Flask-SQLAlchemy and Flask-Migrate
- Pydantic request and response DTOs
- OpenCV and Ultralytics for the optional recorded-video worker
- pytest

## Layering

```text
app/
  routes/         # HTTP only: parse, validate, call service, return DTO
  services/       # Business logic, transactions, orchestration
  repositories/  # SQLAlchemy data access only
  models/         # SQLAlchemy ORM models
  schemas/        # Pydantic request/response DTOs
  workers/        # Background job entry points
  rules/          # Rule engine and priority computation
  detection/      # Detector and tracking adapters
  storage/        # Media storage abstraction
  integrations/   # NVR/VMS adapters (stubs until tested)
  config.py       # Environment-based configuration
  extensions.py   # SQLAlchemy, migrations, and other Flask extensions
  errors.py       # Typed errors and API error handlers
tests/            # pytest app fixture and endpoint contract checks
migrations/       # Generated and maintained with Flask-Migrate
scripts/          # Maintenance and clearly labeled sample-data scripts
requirements.txt
requirements-dev.txt
requirements-vision.txt
wsgi.py            # Gunicorn entry point
```

Dependencies point inward through the application layers: routes call
services; services coordinate repositories and adapters; repositories query
models. Schemas are boundary DTOs. Models and repositories do not import
services or routes. Workers call services rather than duplicating business
logic. Flask request and response objects stay in `routes/`.

## Rules

- Routes contain HTTP parsing, validation, service calls, and response mapping
  only.
- Services do not import Flask request or response APIs.
- Repositories contain database access, not business rules.
- Storage, detector, and NVR/VMS calls go through adapters.
- Raw detections are stored separately from incidents; multiple detections may
  contribute to one incident.
- Keep module imports within the direction above; review import boundaries when
  adding a module.

## Configuration

Copy `.env.example` to `.env` for local development. `.env` is ignored by Git.
`SECRET_KEY` is required and has no default. `DATABASE_URL` defaults to
`sqlite:///alerteye.db` when omitted.

| Variable | Default | Purpose |
| --- | --- | --- |
| `FLASK_ENV` | `development` | `development`, `test`, or `pilot`; no production mode is certified |
| `SECRET_KEY` | Required | Flask signing key; supply through the environment or secret store |
| `DATABASE_URL` | `sqlite:///alerteye.db` | SQLAlchemy database URL |
| `MEDIA_ROOT` | `./instance/media` | Private root managed by the storage adapter |
| `MAX_UPLOAD_MB` | `250` | Per-file upload limit; enforced while accepting the upload |
| `DETECTOR_BACKEND` | `stub` | `stub` or `yolo` |
| `DETECTOR_MODEL_PATH` | Empty | Model path used by a configured detector adapter |
| `DETECTOR_FIXTURE_PATH` | Empty | Optional timestamped JSON fixture for the stub detector |
| `TRACKER_BACKEND` | `none` | `none` (IoU/time fallback) or `bytetrack` |
| `LOG_LEVEL` | `INFO` | Python logging level |
| `APP_VERSION` | `0.1.0` | Version returned by the health endpoint |

## Error model

API errors use this JSON envelope:

```json
{ "error": { "code": "incident_not_found", "message": "...", "details": {} } }
```

HTTP status mapping: 400 validation, 401 unauthenticated, 403 forbidden, 404
not found, 409 invalid transition, 413 upload too large, 422 unprocessable,
and 500 unexpected server errors. Internal exception details are logged and
are not returned to clients.

## Evidence labels

- `CURRENT` — supported by current code
- `PLANNED` — intended, not built
- `HYPOTHESIS` — needs validation
- `NOT_CLAIMED` — must not be presented as existing

## Health endpoint

`GET /api/health` returns `{ "status": "ok", "version": "...", "db": "ok" }`
after checking the database connection. An unavailable database returns a
503 error envelope.

## Local setup

From `backend/`:

```powershell
Copy-Item .env.example .env
# Set a local SECRET_KEY in .env before starting the app.
python -m pip install -r requirements-dev.txt
flask --app wsgi run --debug
```

Create a local signing key with
`python -c "import secrets; print(secrets.token_hex(32))"`. PostgreSQL uses the
`psycopg` driver included in `requirements.txt`. Vision dependencies are
optional and isolated in `requirements-vision.txt`.

For pilot WSGI serving, run Gunicorn behind a TLS-terminating reverse proxy and
provide `FLASK_ENV=pilot`, `SECRET_KEY`, and `DATABASE_URL` through the
deployment environment. See `README-10-config-security-deployment-testing.md`;
no production mode is certified.

## Database migrations

The initial schema is in `migrations/versions/0001_initial.py`. Apply it with
`alembic upgrade head` or `flask --app wsgi db upgrade`. Generate later reviewed
revisions with `flask --app wsgi db migrate -m "describe schema change"`, then
apply them with `flask --app wsgi db upgrade`. See
`README-02-database-schema.md` for the schema and seed command.

## Tests

`tests/conftest.py` provides an isolated app and test client. Run the backend
suite from `backend/` with `pytest`.

## Authentication boundary

The Flask API uses signed session cookies with the user ID reloaded from the
database on every request. Passwords use bcrypt. See
`README-03-authentication.md` for roles, site scoping, audit events, and the
prototype limits of this implementation.

The site-scoped incident lifecycle is documented in
`README-04-incident-lifecycle.md`.
