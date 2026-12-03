"""HTTP layer: parse and validate input, invoke services, return DTOs."""

from flask import Blueprint

from .health import health_blueprint
from .evidence import evidence_blueprint
from .incidents import incidents_blueprint

api_blueprint = Blueprint("api", __name__)
api_blueprint.register_blueprint(health_blueprint)
api_blueprint.register_blueprint(evidence_blueprint, url_prefix="/evidence")
api_blueprint.register_blueprint(incidents_blueprint, url_prefix="/incidents")
