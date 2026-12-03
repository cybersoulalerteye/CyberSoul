"""Flask application factory for the AlertEye backend."""

import logging
from pathlib import Path
from typing import Any
from uuid import UUID

from flask import Flask, g, session

from .config import config_for_environment
from .errors import register_error_handlers
from .extensions import db, migrate


def create_app(config: Any | None = None) -> Flask:
    """Create the application; external services are not contacted at startup."""
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(config_for_environment())

    if config is not None:
        if isinstance(config, dict):
            app.config.from_mapping(config)
        else:
            app.config.from_object(config)

    app.config["SESSION_COOKIE_SECURE"] = bool(
        app.config.get("SESSION_COOKIE_SECURE")
        or app.config.get("FLASK_ENV") == "production"
    )

    if not app.config.get("SECRET_KEY"):
        raise RuntimeError("SECRET_KEY is required; set it in the environment")
    if app.config["DETECTOR_BACKEND"] not in {"stub", "yolo"}:
        raise RuntimeError("DETECTOR_BACKEND must be either 'stub' or 'yolo'")
    if not 0 <= app.config["DETECTOR_CONF"] < 1 or app.config["DETECTOR_IMGSZ"] < 32:
        raise RuntimeError("Detector confidence and image-size settings are invalid")
    if not app.config["DETECTOR_DEVICE"]:
        raise RuntimeError("DETECTOR_DEVICE cannot be blank")
    if app.config["MAX_UPLOAD_MB"] <= 0:
        raise RuntimeError("MAX_UPLOAD_MB must be a positive integer")
    if app.config["WORKER_SAMPLE_FPS"] <= 0 or app.config["WORKER_CONCURRENCY"] < 1:
        raise RuntimeError("Worker sample rate and concurrency must be positive")
    if app.config["WORKER_MAX_ATTEMPTS"] < 1 or app.config["WORKER_POLL_SECONDS"] <= 0:
        raise RuntimeError("Worker retry and polling settings must be positive")

    Path(app.instance_path).mkdir(parents=True, exist_ok=True)
    # Allow bounded multipart headers/fields in addition to the file-size cap.
    app.config["MAX_CONTENT_LENGTH"] = app.config["MAX_UPLOAD_MB"] * 1024 * 1024 + 1024 * 1024
    app.logger.setLevel(getattr(logging, app.config["LOG_LEVEL"], logging.INFO))

    from . import models  # noqa: F401  # Register ORM tables before Alembic inspects metadata.

    from .storage.local import LocalEvidenceStorage

    app.extensions["evidence_storage"] = app.config.get("EVIDENCE_STORAGE") or LocalEvidenceStorage(
        app.config["MEDIA_ROOT"]
    )

    db.init_app(app)
    migrate.init_app(app, db)
    register_error_handlers(app)

    from .models import User

    @app.before_request
    def resolve_current_user() -> None:
        """Resolve the cookie identity against current database state each request."""
        user_id = session.get("user_id")
        try:
            user_uuid = UUID(user_id) if user_id else None
        except (TypeError, ValueError):
            user_uuid = None
            session.clear()
        g.current_user = db.session.get(User, user_uuid) if user_uuid else None
        if g.current_user is not None and not g.current_user.is_active:
            session.clear()
            g.current_user = None

    from .routes import api_blueprint

    from .routes.auth import auth_blueprint, users_blueprint

    api_blueprint.register_blueprint(auth_blueprint, url_prefix="/auth")
    api_blueprint.register_blueprint(users_blueprint, url_prefix="/users")

    app.register_blueprint(api_blueprint, url_prefix="/api")
    return app
