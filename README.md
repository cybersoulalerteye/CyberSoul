# CyberSoul AlertEye

AlertEye is organized into four top-level areas:

| Folder | Contents |
| --- | --- |
| `frontend/` | React application shell, shared UI components, and shared mock data. |
| `backend/` | Flask application factory, configuration, API modules, and database migrations. |
| `security/` | Security/authentication service code and the Security module UI. |
| `monitoring/` | Monitoring pages, shared monitoring guardrail components, and their styles. |

The frontend shell loads the Security and Monitoring modules through the
`@security` and `@monitoring` aliases configured in Vite and TypeScript. Shared
frontend code is available to both modules through `@frontend`.

## Run the frontend

```powershell
cd frontend
npm install
npm run dev
```

## Build the frontend

```powershell
cd frontend
npm run build
```

## Run the backend

```powershell
cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
Copy-Item .env.example .env
# Set SECRET_KEY in .env before starting the app.
flask --app wsgi run --debug
```

Backend settings and environment variables are documented in
[backend/README-01-app-skeleton.md](backend/README-01-app-skeleton.md).
The database schema and migrations are documented in
[backend/README-02-database-schema.md](backend/README-02-database-schema.md).
Database environments and cross-engine conventions are documented in
[database/README-01-database-strategy.md](database/README-01-database-strategy.md);
see [CONTRIBUTING.md](CONTRIBUTING.md) for schema contribution rules.
Authentication, users, and site authorization are documented in
[backend/README-03-authentication.md](backend/README-03-authentication.md).
Incident lifecycle and transition rules are documented in
[backend/README-04-incident-lifecycle.md](backend/README-04-incident-lifecycle.md).
Evidence upload, private storage, and media access controls are documented in
[backend/README-05-evidence-storage.md](backend/README-05-evidence-storage.md).
YOLO model configuration and the offline labelled-video evaluation harness are
documented in [backend/README-08-detector-evaluation.md](backend/README-08-detector-evaluation.md).
Recorded-video processing and retry behavior are documented in
[backend/README-07-detection-worker.md](backend/README-07-detection-worker.md).
Configuration, security posture, deployment, backup/restore, and testing are
documented in
[backend/README-10-config-security-deployment-testing.md](backend/README-10-config-security-deployment-testing.md).
Authentication, users, and site authorization are documented in
[backend/README-03-authentication.md](backend/README-03-authentication.md).

## Security service

Security service dependencies and authentication code are under `security/`.
See [security/README-01-jwt-auth.md](security/README-01-jwt-auth.md) for the
authentication module notes.
