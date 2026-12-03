"""Security configuration status endpoint."""

from flask import Blueprint, jsonify

from ..services.security_posture import security_posture

security_blueprint = Blueprint("security", __name__)


@security_blueprint.get("/security/posture")
def posture():
    return jsonify(security_posture())
