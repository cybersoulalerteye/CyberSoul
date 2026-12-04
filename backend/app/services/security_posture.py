"""Runtime security posture reporting without deployment overclaims."""

from datetime import date

from flask import current_app


def security_posture() -> dict:
    """Return control statuses; infrastructure controls require operator attestations."""
    tls_configured = bool(current_app.config["TLS_TERMINATED"])
    backup_test = current_app.config.get("BACKUP_RESTORE_LAST_TEST")
    backup_current = False
    if backup_test:
        tested_on = date.fromisoformat(backup_test)
        backup_current = (date.today() - tested_on).days <= 90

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
            "id": "organization_tenancy",
            "status": "REQUIRED",
            "details": "Prototype organization scoping is not certified as production multi-tenancy.",
        },
        {
            "id": "retention_and_deletion",
            "status": "CONFIGURED",
            "details": "Retention purge and dual-person reviewed deletion are implemented; operators must schedule the worker.",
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
            "id": "backup_restore",
            "status": "CONFIGURED" if backup_current else "REQUIRED",
            "details": "A restore test within 90 days must be recorded in BACKUP_RESTORE_LAST_TEST.",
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
    return {"status": overall, "controls": controls}
