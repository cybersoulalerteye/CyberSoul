"""HTTP layer: parse and validate input, invoke services, return DTOs."""

from flask import Blueprint

from .health import health_blueprint
from .evidence import evidence_blueprint
from .incidents import incidents_blueprint
from .rules import rules_blueprint
from .jobs import jobs_blueprint
from .reports import reports_blueprint
from .sources import sources_blueprint
from .monitor import monitor_blueprint

def create_api_blueprint() -> Blueprint:
    """Create a fresh API blueprint for each app-factory invocation."""
    api_blueprint = Blueprint("api", __name__)
    api_blueprint.register_blueprint(health_blueprint)
    api_blueprint.register_blueprint(evidence_blueprint, url_prefix="/evidence")
    api_blueprint.register_blueprint(incidents_blueprint, url_prefix="/incidents")
    api_blueprint.register_blueprint(rules_blueprint, url_prefix="/rules")
    api_blueprint.register_blueprint(jobs_blueprint, url_prefix="/jobs")
    api_blueprint.register_blueprint(reports_blueprint)
    api_blueprint.register_blueprint(sources_blueprint, url_prefix="/sources")
    api_blueprint.register_blueprint(monitor_blueprint, url_prefix="/monitor")
    return api_blueprint
