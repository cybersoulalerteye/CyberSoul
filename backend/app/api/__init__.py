"""Versioned HTTP endpoints."""

from flask import Blueprint

from .health import health_blueprint

api_blueprint = Blueprint("api_v1", __name__)
api_blueprint.register_blueprint(health_blueprint)
