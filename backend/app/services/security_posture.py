"""Runtime security posture reporting without deployment overclaims."""

from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from flask import current_app

from .backup_status import read_backup_status


def security_posture() -> dict:
    """Return control statuses; infrastructure controls require operator attestations."""
    tls_configured = bool(current_app.config["TLS_TERMINATED"])
    backup_status = read_backup_status(Path(current_app.config["BACKUP_STATUS_FILE"]))
    restore_dates = [
        tested_on for tested_on in (
            backup_status.last_restore_test_at,
            date.fromisoformat(current_app.config["BACKUP_RESTORE_LAST_TEST"])
            if current_app.config.get("BACKUP_RESTORE_LAST_TEST") else None,
        ) if tested_on is not None
    ]
    last_restore_test_at = max(restore_dates) if restore_dates else None
    today = date.today()
    restore_test_current = (
        last_restore_test_at is not None
        and 0 <= (today - last_restore_test_at).days <= 90
    )
    last_backup_at = backup_status.last_backup_at
    database_backup_age = (
        datetime.now(timezone.utc) - last_backup_at
        if last_backup_at is not None else None
    )
    last_media_backup_at = backup_status.last_media_backup_at
    media_backup_age = (
        datetime.now(timezone.utc) - last_media_backup_at
        if last_media_backup_at is not None else None
    )
    maximum_backup_age = timedelta(
        hours=current_app.config["BACKUP_MAX_AGE_HOURS"]
    )
    backup_current = (
        database_backup_age is not None
        and timedelta(0) <= database_backup_age <= maximum_backup_age
        and media_backup_age is not None
        and timedelta(0) <= media_backup_age <= maximum_backup_age
    )

    controls = [
        {
            "id": "password_hashing",
            "status": "CONFIGURED",
            "details": "Account passwords are stored as bcrypt hashes.",
        },
        {
            "id": "protected_routes",
            "status": "CONFIGURED",
            "details": "Protected API routes require a signed-in user and role.",
        },
        {
            "id": "rbac_site_scope",
            "status": "CONFIGURED",
            "details": "Role and site access are checked server-side.",
        },
        {
            "id": "secret_management",
            "status": "REQUIRED",
            "details": "Provision SECRET_KEY through a secret manager; source-control status is not verifiable at runtime.",
        },
        {
            "id": "tls_termination",
            "status": "CONFIGURED" if tls_configured else "REQUIRED",
            "details": "TLS must terminate at the deployment reverse proxy; TLS_TERMINATED is an operator attestation.",
        },
        {
            "id": "upload_and_media_access",
            "status": "CONFIGURED",
            "details": "Uploads are validated and generated keys are stored privately; media routes authorize each request.",
        },
        {
            "id": "application_tenant_scoping",
            "status": "CONFIGURED",
            "details": "Incident, evidence, and audit reads enforce organisation/site scope in the application and have cross-organisation denial tests; PostgreSQL RLS is not enabled.",
        },
        {
            "id": "organization_tenancy",
            "status": "REQUIRED",
            "details": "Application scoping is tested, but production multi-tenant isolation is not certified; PostgreSQL RLS and deployment validation remain planned.",
        },
        {
            "id": "postgres_rls",
            "status": "REQUIRED",
            "details": "PostgreSQL Row-Level Security is planned and is not enabled.",
        },
        {
            "id": "postgresql_migrations",
            "status": "REQUIRED",
            "details": "PostgreSQL migration compatibility is covered by CI; target-environment migration execution and review are not attested here.",
        },
        {
            "id": "database_app_role",
            "status": "REQUIRED",
            "details": "A dedicated non-superuser application database role must be provisioned and verified for the deployment.",
        },
        {
            "id": "retention_and_deletion",
            "status": "CONFIGURED",
            "details": "Raw detections are purged by policy; media is only reported as eligible until a different administrator approves deletion.",
        },
        {
            "id": "audit_events",
            "status": "CONFIGURED",
            "details": "Audit events use constrained, append-only rows and record view, export, and change activity.",
        },
        {
            "id": "audit_db_privileges",
            "status": "REQUIRED",
            "details": "Pilot runtime-role UPDATE/DELETE grants must be revoked and verified separately from database triggers.",
        },
        {
            "id": "connection_pooling",
            "status": "REQUIRED",
            "details": "Deployment connection limits and pooling must be configured and verified for the target PostgreSQL service.",
        },
        {
            "id": "slow_query_monitoring",
            "status": "REQUIRED",
            "details": "Slow-query logging and long-running query monitoring must be configured in the database deployment.",
        },
        {
            "id": "retention_schedule",
            "status": "REQUIRED",
            "details": "The retention worker exists; its production schedule and operational logging must be verified by the operator.",
        },
        {
            "id": "integrity_report_schedule",
            "status": "REQUIRED",
            "details": "The report-only integrity script exists; its recurring schedule and report review must be verified by the operator.",
        },
        {
            "id": "encryption_at_rest",
            "status": "REQUIRED",
            "details": "Encryption at rest is a deployment-provider control and has not been verified for a target environment.",
        },
        {
            "id": "backup_restore",
            "status": (
                "CONFIGURED" if backup_current and restore_test_current else "REQUIRED"
            ),
            "details": (
                "Database and media backups within BACKUP_MAX_AGE_HOURS and a "
                "restore test within 90 days are required."
            ),
        },
        {
            "id": "monitoring_and_retries",
            "status": "REQUIRED",
            "details": "Worker retries and structured logs exist; external monitoring and alerting are deployment responsibilities.",
        },
        {
            "id": "human_review",
            "status": "CONFIGURED",
            "details": "Rules may create incidents, but consequential incident lifecycle actions require an authenticated user.",
        },
    ]
    overall = (
        "CONFIGURED"
        if all(control["status"] == "CONFIGURED" for control in controls)
        else "REQUIRED"
    )
    return {
        "status": overall,
        "controls": controls,
        "backups": {
            "last_successful_database_backup_at": (
                last_backup_at.isoformat() if last_backup_at else None
            ),
            "last_successful_media_backup_at": (
                last_media_backup_at.isoformat() if last_media_backup_at else None
            ),
            "database_backup_engine": backup_status.backup_engine,
            "last_restore_test_at": (
                last_restore_test_at.isoformat() if last_restore_test_at else None
            ),
        },
    }
