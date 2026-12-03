"""Liveness endpoint for process and deployment checks."""

from flask import Blueprint, jsonify

health_blueprint = Blueprint("health", __name__)


@health_blueprint.get("/health")
def health():
    return jsonify(status="ok"), 200
