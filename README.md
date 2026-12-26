<div align="center">

# CyberSoul AlertEye

**Recorded-video incident review and operational monitoring**

![Prototype](https://img.shields.io/badge/status-prototype-6F1D3B?style=for-the-badge)
![Frontend](https://img.shields.io/badge/frontend-React%20%2B%20TypeScript-842A4A?style=for-the-badge)
![Backend](https://img.shields.io/badge/backend-Flask-9B3A5A?style=for-the-badge)
![Video boundary](https://img.shields.io/badge/video-recorded%20evidence%20only-54152A?style=for-the-badge)

*A human-reviewed workflow for recorded evidence: detections become explainable incident candidates, operators review them, and teams track the resulting work.*

</div>

> [!IMPORTANT]
> AlertEye is a prototype. It processes uploaded recorded video; live camera ingestion is not established. Detection output is not a finding of intent or wrongdoing. Operators review incident candidates, and the product makes no detector quality or prevention claim. Do not use this prototype as a life-safety notification system or with real customer footage without the required deployment, privacy, security, and operational controls.

## The maroon palette

The interface and this guide use a layered maroon palette, from deep wine surfaces to soft rose accents.

| Shade | Hex | Swatch |
| --- | --- | --- |
| Ink | `#2C0B16` | <img alt="Ink maroon" src="https://img.shields.io/badge/-%20-2C0B16?style=flat-square"> |
| Oxblood | `#3A1020` | <img alt="Oxblood" src="https://img.shields.io/badge/-%20-3A1020?style=flat-square"> |
| Merlot | `#4A1026` | <img alt="Merlot" src="https://img.shields.io/badge/-%20-4A1026?style=flat-square"> |
| Garnet | `#5B1730` | <img alt="Garnet" src="https://img.shields.io/badge/-%20-5B1730?style=flat-square"> |
| Wine | `#6F1D3B` | <img alt="Wine" src="https://img.shields.io/badge/-%20-6F1D3B?style=flat-square"> |
| Mulberry | `#842A4A` | <img alt="Mulberry" src="https://img.shields.io/badge/-%20-842A4A?style=flat-square"> |
| Rosewood | `#9B3A5A` | <img alt="Rosewood" src="https://img.shields.io/badge/-%20-9B3A5A?style=flat-square"> |
| Dusty rose | `#B25573` | <img alt="Dusty rose" src="https://img.shields.io/badge/-%20-B25573?style=flat-square"> |
| Blush | `#D08096` | <img alt="Blush" src="https://img.shields.io/badge/-%20-D08096?style=flat-square"> |

## Contents

- [What AlertEye does](#what-alerteye-does)
- [Project status and trust boundaries](#project-status-and-trust-boundaries)
- [Capabilities](#capabilities)
- [Application routes](#application-routes)
- [Architecture](#architecture)
- [Recorded-video workflow](#recorded-video-workflow)
- [Data model](#data-model)
- [Technology](#technology)
- [Run locally](#run-locally)
- [Configuration](#configuration)
- [Database and migrations](#database-and-migrations)
- [Workers and maintenance tools](#workers-and-maintenance-tools)
- [Testing](#testing)
- [Security and privacy](#security-and-privacy)
- [Documentation map](#documentation-map)
- [Contributing](#contributing)
- [License](#license)

## What AlertEye does

AlertEye is an operational review workspace for recorded video evidence. A user uploads a clip, a background worker samples frames and runs a detector, and transparent rules can group detections into a candidate incident. Operators can assign, label, investigate, resolve, and audit that work. Monitoring pages show queue and processing state; security pages show implemented controls and requirements honestly.

The core workflow is designed around traceability:

1. A scoped user uploads an allowed recorded-video file.
2. The API validates the file and stores it under a generated private storage key.
3. A processing job records the detector version (`model_id`) selected for that upload.
4. A worker processes sampled frames using the registered stub or YOLO adapter.
5. Raw detections remain separate from rule-based incident candidates.
6. An operator reviews the candidate and records a label and actions.
7. Incident, evidence-access, configuration, and export activity is audited.

## Project status and trust boundaries

| Area | Current state |
| --- | --- |
| Product stage | Prototype foundation with a controlled-pilot configuration path; deployment readiness is not certified. |
| Video | Uploaded recorded evidence only. RTSP/ONVIF and live camera ingestion are not established. |
| Detector | Deterministic stub by default; optional local YOLO adapter behind a registry and evaluation gate. |
| Incidents | Rule-based candidates. Detector confidence is stored as detection context and is not mapped to incident priority. |
| Review | Human review labels are explicit. Resolution requires an allowed review label. |
| Notifications | Planned/partial. A screen does not mean a channel is configured or that an alert was delivered. |
| Authentication | Flask prototype uses bcrypt and signed sessions with server-side role/site checks. It is not enterprise identity. |
| Tenancy | Application scoping exists; production-grade database isolation/RLS is still required. |
| Security posture | The API reports controls and requirements. `Configured` is not a certification or deployment attestation. |
| Evaluation | Offline and internal. Reports require dataset/method context and do not generalize automatically. |

## Capabilities

### Frontend workspace

The React application provides a shared shell, login flow, reusable UI primitives, and operational pages for dashboards, incidents, evidence, sources, rules, reports, and settings. Security and Monitoring pages are integrated through Vite aliases so they share the shell and common components.

### Backend API

The Flask application factory exposes health, authentication, user, source, evidence, job, incident, rule, report, audit, and security-posture endpoints. Routes validate and map HTTP requests; services own business rules; repositories own data access; adapters isolate storage, detection, and tracking.

### Security module

The Security UI covers posture overview, authentication, encryption, footage retention/deletion, upload controls, tenancy, audit, recovery, and integrations/compliance. The separate `security/` Python package contains an RS256 JWT/FastAPI authentication service intended for host integration; it is not the same thing as the Flask prototype session implementation.

### Monitoring module

The Monitoring UI covers live operations (operational queue state), source processing health, jobs, alert review labels, event feed, site activity, handover, system health, and notification delivery status. Monitoring is not a detector-quality dashboard.

## Application routes

All routes are served by the frontend app shell. Authenticated pages redirect unsigned-in users to `/login`.

| Area | Routes |
| --- | --- |
| Access | `/login` |
| Operations | `/dashboard`, `/incidents`, `/incidents/:id`, `/evidence`, `/evidence/upload`, `/sources`, `/rules`, `/reports`, `/settings` |
| Monitoring | `/monitor`, `/monitor/sources`, `/monitor/jobs`, `/monitor/quality`, `/monitor/feed`, `/monitor/heatmap`, `/monitor/handover`, `/monitor/system`, `/monitor/notifications` |
| Security | `/security`, `/security/auth`, `/security/encryption`, `/security/footage`, `/security/uploads`, `/security/tenancy`, `/security/audit`, `/security/recovery`, `/security/integrations` |
| Developer preview | `/dev/components` |

### Main API surface

The backend API is rooted at `/api`:

| Resource | Purpose |
| --- | --- |
| `/api/health` | Application and database liveness. |
| `/api/auth/*`, `/api/users` | Login/session, current identity, password changes, and admin user operations. |
| `/api/sources` | Site-scoped recorded-video source references. |
| `/api/evidence` | Upload, list, metadata, private media stream, and reviewed deletion requests. |
| `/api/jobs` | Processing status and retry of failed jobs. |
| `/api/incidents` | Candidate incidents, labels, assignment, status changes, notes, actions, and CSV export. |
| `/api/rules` | Rule management and dry-run preview. |
| `/api/reports/*` | Operational metrics, review-label summaries, funnels, and CSV export. |
| `/api/audit` | Filtered append-only audit history and CSV export. |
| `/api/security/posture` | Honest security-control status. |

See [backend/API.md](backend/API.md) for the current API contract, filters, response details, and product boundaries.

## Architecture

```text
CyberSoul repository
├── frontend/       React shell, shared components, API client, authentication state
├── security/       Security module UI and separate FastAPI/JWT service package
├── monitoring/     Monitoring pages, badges, metrics, and trust components
├── backend/        Flask API, services, repositories, workers, rules, storage, ML
├── database/       Engine strategy, lifecycle, performance, and tenant isolation docs
├── .github/        CI workflows
├── CONTRIBUTING.md Database and code contribution guidance
└── README.md       This project guide
```

Backend layering:

```text
HTTP routes → services → repositories → SQLAlchemy models
                    ↘ storage / detection / tracking adapters
workers → detector adapter → detections → rule engine → incident candidates
```

- **Routes** parse, validate, call services, and return response DTOs.
- **Services** enforce transitions, authorization, workflows, and transactions.
- **Repositories** perform scoped data access without business decisions.
- **Models and migrations** define portable relational structure.
- **Workers** claim jobs, update progress, and persist detections and failures.
- **Adapters** isolate local media storage, YOLO/stub detection, and tracking.

## Recorded-video workflow

1. **Upload:** `POST /api/evidence` accepts MP4, MOV, or WebM, checks the container signature, rejects invalid names and oversized content, and creates a `video_assets` row plus a queued job transactionally. `MAX_UPLOAD_MB` defaults to 250.
2. **Private storage:** the original filename is metadata only. Disk/object keys are generated and not returned by the API. Every media request re-authenticates and checks organisation/site scope; responses are private and non-cacheable.
3. **Job claim:** a worker conditionally claims a queued job and records attempts, progress, heartbeat, and sanitized error codes.
4. **Frame sampling:** OpenCV reads the recorded clip. `FRAME_SAMPLE_FPS` defaults to 2; frame timestamps come from source video time, not wall-clock time.
5. **Detection:** `DETECTOR_BACKEND=stub` uses deterministic development fixtures. Optional `yolo` uses a local registered model file. Only normalized person/vehicle/other classes are retained according to the adapter mapping; unknown classes are dropped.
6. **Tracking and rules:** optional ByteTrack or the IoU/time fallback associates detections. Rules evaluate configured event types (currently restricted-zone intrusion), persistence, cooldown, time windows, and priority factors.
7. **Incident candidate:** multiple detections can produce one candidate. Priority is rule-based and has a human-readable reason; model confidence does not decide it.
8. **Review and audit:** an operator labels and handles the candidate. Resolution requires a review label. Mutations, views, exports, and media access write audit records.
9. **Retry and provenance:** explicit retry creates a new job while preserving history and the original `model_id`. Job and incident records can be traced through the append-only model registry.

### Model registry and evaluation

`backend/ml/models/registry.json` tracks metadata, including the deterministic `stub-v1`. Model weights are not committed. Non-stub models must be placed under `backend/ml/models/`, registered with a versioned identifier, match their stored SHA-256, and link to a completed internal evaluation report before uploads can queue against them.

```powershell
cd backend
python -m scripts.model_registry list
python -m scripts.model_registry register `
  --id yolov8n-coco-v1 `
  --path ml/models/yolov8n-coco-v1.onnx `
  --format onnx `
  --source "pretrained COCO" `
  --eval-report reports/eval_2026-12-03T120000Z.json
```

The evaluation harness is an offline tool. Its report records dataset identity, permissions, labels, thresholds, method, results, and limitations. Reports are internal-only by default. A result is not a general product claim.

## Data model

Core relational entities include:

| Domain | Entities |
| --- | --- |
| Organisation and access | `organisations`, `users`, `user_sites`, `sites` |
| Video ingestion | `video_sources`, `video_assets`, `processing_jobs`, `worker_heartbeats`, `worker_tasks` |
| Detection and incidents | `detections`, `incidents`, `evidence`, `incident_actions` |
| Rules | `rules`, immutable `rule_versions` |
| Accountability | append-only `audit_logs` |
| Privacy lifecycle | `evidence_deletion_requests` and retention records |

Timestamps are UTC. Application queries apply site/organisation scope. SQLite supports development and tests; PostgreSQL is the controlled-pilot target. Database-level row security and production-grade tenant isolation remain required work.

## Technology

| Layer | Technologies |
| --- | --- |
| Web | React 18, TypeScript 5, Vite 6, React Router, lucide-react |
| API | Python 3.11+, Flask 3, SQLAlchemy 2, Flask-Migrate/Alembic, Pydantic 2 |
| Data | SQLite for local/test; PostgreSQL + psycopg for pilot |
| Video/ML | OpenCV, optional Ultralytics YOLO, optional tracking adapters |
| Security service package | FastAPI, PyJWT/cryptography, boto3 integration for AWS Secrets Manager |
| Validation | pytest, Ruff, mypy, TypeScript build |
| Serving direction | Gunicorn behind a TLS-terminating reverse proxy; separate video and retention workers |

## Run locally

Prerequisites: Node.js/npm, Python 3.11 or newer, and Git. Video processing additionally needs the optional vision dependencies and a usable OpenCV video backend. Run the frontend and backend in separate terminals.

### 1. Start the Flask API

```powershell
cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
Copy-Item .env.example .env
```

Set a private local `SECRET_KEY` in `backend/.env`, then apply migrations and run the API:

```powershell
flask --app wsgi db upgrade
flask --app wsgi run --debug
```

The development API is normally available at `http://127.0.0.1:5000`. A fresh database can be bootstrapped with an administrator after migrations:

```powershell
python -m scripts.create_admin --organisation "Example Organisation" --email admin@example.com
```

### 2. Start the frontend

```powershell
cd frontend
npm install
npm run dev
```

Open the local URL printed by Vite (normally `http://localhost:5173`). The Vite proxy forwards `/api` requests to the local backend; configure the proxy target if your Flask server uses another address.

### 3. Optional recorded-video worker

In another terminal, activate the backend environment and start the job worker:

```powershell
cd backend
.venv\Scripts\Activate.ps1
python -m app.workers
```

For optional YOLO and video dependencies, install `requirements-vision.txt`. Keep model files private and register them before selecting `DETECTOR_BACKEND=yolo`.

### 4. Optional retention worker

```powershell
cd backend
.venv\Scripts\Activate.ps1
python -m app.workers.retention
```

The retention worker handles the configured raw-detection retention policy and records worker-task status. Media retention eligibility and reviewed deletion are separate processes; do not treat the retention period as an automatic unreviewed deletion permission.

## Configuration

The full variable reference is in [backend/.env.example](backend/.env.example) and [backend/README-10-config-security-deployment-testing.md](backend/README-10-config-security-deployment-testing.md).

| Variable | Default | Meaning |
| --- | --- | --- |
| `FLASK_ENV` | `development` | Supported values: `development`, `test`, `pilot`. There is no certified production mode. |
| `SECRET_KEY` | Required | Flask signing secret; never commit it. |
| `DATABASE_URL` | `sqlite:///alerteye.db` | SQLite locally; PostgreSQL is required when `FLASK_ENV=pilot`. |
| `MEDIA_ROOT` | `./instance/media` | Private media root. |
| `MAX_UPLOAD_MB` | `250` | Upload size limit. |
| `DETECTOR_BACKEND` | `stub` | `stub` or registered local `yolo`. |
| `DETECTOR_MODEL_PATH` | Empty | Local registered model path for YOLO. |
| `DETECTOR_CONF` | `0.25` | Detector threshold. It does not set incident priority. |
| `FRAME_SAMPLE_FPS` | `2` | Recorded frame sample rate. |
| `WORKER_CONCURRENCY` | `1` | Video worker concurrency. |
| `WORKER_MAX_ATTEMPTS` | `3` | Maximum automatic attempts. |
| `RETENTION_DAYS` | `30` | Media retention eligibility window. |
| `DETECTION_RETENTION_DAYS` | `30` | Raw detection retention window. |
| `TLS_TERMINATED` | `false` | Operator attestation, not an automatic TLS test. |

Other variables configure tracker, detector input size/device, worker polling/progress, logging, backup posture, uncertain-resolution behavior, and app version. Read the linked full configuration reference before deploying.

## Database and migrations

Migrations are managed through Flask-Migrate/Alembic. Do not modify a deployed schema by hand.

```powershell
cd backend
flask --app wsgi db upgrade
flask --app wsgi db check
```

SQLite is for local/test use. `FLASK_ENV=pilot` requires PostgreSQL. Migration changes must remain portable and be reviewed against both engines. Seed data is sample-only:

```powershell
python -m scripts.seed
```

See the [schema reference](backend/README-02-database-schema.md), [database strategy](database/README-01-database-strategy.md), [backup and lifecycle guide](database/README-08-backups-restore-data-lifecycle.md), [query conventions](database/README-09-indexes-performance-query-conventions.md), and [tenant isolation plan](database/README-10-multi-tenancy-row-level-isolation.md).

## Workers and maintenance tools

| Command (run from `backend/`) | Use |
| --- | --- |
| `python -m app.workers` | Process queued recorded-video jobs. |
| `python -m app.workers.retention` | Purge expired raw detection rows and record status. |
| `python -m scripts.create_admin --organisation NAME --email EMAIL` | Interactively bootstrap an initial admin. |
| `python -m scripts.seed` | Load clearly marked sample/demo data. |
| `python -m scripts.model_registry list` | List registry metadata. |
| `python -m scripts.evaluate_detector --help` | Show offline evaluation options. |
| `python -m scripts.database_backup --help` | Show database backup/restore commands. |
| `python -m scripts.media_backup --help` | Show media backup/restore commands. |
| `python -m scripts.integrity_report` | Reconcile stored metadata and media objects. |

Backups, restore evidence, retention, and integrity scheduling must be reviewed for the target environment. The repository does not assert that a production restore has been performed.

## Testing

Run checks from `backend/`:

```powershell
.venv\Scripts\python.exe -m pytest
.venv\Scripts\ruff.exe check app tests migrations scripts
.venv\Scripts\mypy.exe
```

The test suite covers API contracts, validation, access controls, incident transitions, rules, worker behavior, detector adapters, sampling, evaluation reports, provenance, migrations, and data lifecycle operations. Evaluation metrics are not used as a CI quality gate. The frontend production build checks TypeScript and bundles the application:

```powershell
cd frontend
npm run build
```

CI configuration lives in `.github/workflows/`. Passing migration CI is not a production deployment or security certification.

## Security and privacy

- Keep `.env`, signing keys, model files, footage, customer manifests, and evaluation reports out of Git.
- Use only footage with documented permission and apply the retention and deletion policy for the deployment.
- Uploads are recorded files; no live camera claim is made.
- Every media request is authenticated, site-scoped, and audited; storage paths are not returned.
- User roles are `admin`, `manager`, `operator`, and `viewer`; operator/viewer access is site-scoped.
- Deletion is a reviewed request. Approval requires a different administrator and is irreversible for media.
- Audit history is append-only in the application and protected by database integrity controls; the production database role still requires independent least-privilege verification.
- MFA, SSO, production identity, PostgreSQL row-level security, verified TLS termination, encrypted backup storage, and operational monitoring require additional configuration or implementation.
- Do not use incident candidates as autonomous accusations or punitive actions. Human review remains part of the operational workflow.

## Documentation map

| Guide | What it covers |
| --- | --- |
| [Backend architecture and configuration](backend/README-01-app-skeleton.md) | Flask factory, layers, settings, error envelope, health, local setup. |
| [Backend data schema](backend/README-02-database-schema.md) | Entities, constraints, migration conventions, sample seed. |
| [Authentication and authorization](backend/README-03-authentication.md) | Sessions, password hashing, roles, site scoping, current limits. |
| [Incident lifecycle](backend/README-04-incident-lifecycle.md) | Status map, labels, assignment, audit, candidate creation. |
| [Evidence storage](backend/README-05-evidence-storage.md) | Validation, private media, permissions, deletion workflow. |
| [Frame sampling and preprocessing](backend/README-05-frame-sampling-preprocessing.md) | Recorded-frame sampling, preprocessing, timestamps, resource limits. |
| [Rule engine](backend/README-06-rule-engine.md) | Zone rules, persistence, cooldown, priority explanations. |
| [Detection worker](backend/README-07-detection-worker.md) | Job claims, adapters, pipeline, retries, progress, logs. |
| [Detector evaluation](backend/README-08-detector-evaluation.md) | Offline labelled-data method, reports, permissions, limitations. |
| [Audit, reports, exports](backend/README-09-audit-reports.md) | Append-only audit, report definitions, filtered CSV output. |
| [Deployment and hardening](backend/README-10-config-security-deployment-testing.md) | Pilot deployment, posture, backups, retention, security requirements. |
| [ML registry and provenance](backend/ml/README-09-model-registry-provenance.md) | Model versioning, file hashes, job/incident traceability. |
| [ML guardrails and testing](backend/ml/README-10-ml-guardrails-testing.md) | Review boundaries, test strategy, copy guardrails. |
| [Database strategy](database/README-01-database-strategy.md) | SQLite/PostgreSQL use and schema conventions. |
| [Database lifecycle and backups](database/README-08-backups-restore-data-lifecycle.md) | Retention, backup, restore, and lifecycle procedures. |
| [Database performance](database/README-09-indexes-performance-query-conventions.md) | Indexes and query patterns. |
| [Database tenancy](database/README-10-multi-tenancy-row-level-isolation.md) | Isolation strategy and remaining requirements. |
| [Security authentication package](security/README-01-jwt-auth.md) | Separate RS256/FastAPI package and host integration steps. |
| [Monitoring module](monitoring/README.md) | Operator monitoring UI structure and trust copy. |
| [Contributing](CONTRIBUTING.md) | Database change workflow and repository conventions. |

## Contributing

Open an issue or pull request with the change and its scope. For database work, update the SQLAlchemy model, create and inspect an Alembic migration, preserve SQLite/PostgreSQL portability, update the schema docs, and run the relevant checks. See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

See [LICENSE](LICENSE).
