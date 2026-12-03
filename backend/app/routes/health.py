"""Health route; delegates database work to a service and repository."""

from flask import Blueprint, current_app, jsonify

from ..schemas.health import HealthResponse
from ..services.health import HealthService

health_blueprint = Blueprint("health", __name__)


@health_blueprint.get("/health")
def health():
    # CURRENT: report database health only after the repository check succeeds.
    HealthService().check()
    response = HealthResponse(
        status="ok", version=current_app.config["APP_VERSION"], db="ok"
    )
    return jsonify(response.model_dump()), 200
