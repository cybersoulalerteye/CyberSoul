# Backend README 01 — Application Skeleton & Configuration

## Purpose

Define the Flask application factory, environment configuration, and module
layout for backend features.

## Stack

- Python 3.11+
- Flask application factory
- SQLite for the prototype; PostgreSQL for production-like deployments
- SQLAlchemy and Flask-Migrate (Alembic)
- OpenCV and Ultralytics for the optional recorded-video worker
- Gunicorn for production WSGI serving

## Layout

```text
backend/
  app/
    api/              # Versioned HTTP blueprints
    config.py         # Development, testing, and production configuration
    extensions.py     # SQLAlchemy and migration extensions
    __init__.py       # create_app()
  migrations/         # Created and maintained with Flask-Migrate
  requirements.txt
  requirements-vision.txt
  wsgi.py              # Gunicorn entry point
security/              # Authentication service and Security UI
monitoring/            # Monitoring UI module
frontend/              # React shell and shared UI
```

## Configuration

`APP_ENV` selects `development`, `testing`, or `production` and defaults to
`development`. `DATABASE_URL` selects the SQLAlchemy database URL and defaults
to an instance-local SQLite database. Set `SECRET_KEY` through the environment
or a deployment secret store; production startup fails when it is missing.
The development fallback key is only for local work. Never deploy it or commit
secret values. Copy `.env.example` to `.env` for local configuration; `.env` is
ignored by Git.

## Local run

From `backend/`, install `requirements.txt`, then run:

```powershell
Copy-Item .env.example .env
python -m pip install -r requirements.txt
flask --app wsgi run --debug
```

The liveness endpoint is `GET /api/v1/health`. Vision dependencies are kept in
`requirements-vision.txt` so the web app does not install model packages unless
the recorded-video worker needs them.

For production WSGI serving, use `gunicorn wsgi:app` and provide `APP_ENV`,
`SECRET_KEY`, and `DATABASE_URL` through the deployment environment.

## Migrations

Initialize migrations once with `flask --app wsgi db init`, then create and
apply revisions with `flask --app wsgi db migrate -m "describe schema change"`
and `flask --app wsgi db upgrade`. Review generated revisions before applying.

## Authentication integration boundary

The existing `security/auth` package exposes FastAPI integration. This Flask
factory does not auto-mount those routes; an explicit adapter or service
boundary is needed before treating them as part of this Flask API.
