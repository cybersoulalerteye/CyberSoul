"""Flask application factory for the AlertEye backend."""

import logging
import os
from pathlib import Path
from typing import Any
from uuid import UUID

from flask import Flask, g, session

from .config import config_for_environment, resolve_sample_fps, validate_config
from .errors import register_error_handlers
from .extensions import db, migrate


def create_app(config: Any | None = None) -> Flask:
    """Create the application; external services are not contacted at startup."""
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(config_for_environment())
    if "FRAME_SAMPLE_FPS" in os.environ or "WORKER_SAMPLE_FPS" in os.environ:
        sample_fps = resolve_sample_fps()
        app.config["WORKER_SAMPLE_FPS"] = sample_fps
        app.config["FRAME_SAMPLE_FPS"] = sample_fps

    if config is not None:
        if isinstance(config, dict):
            app.config.from_mapping(config)
            if "FRAME_SAMPLE_FPS" in config and "WORKER_SAMPLE_FPS" not in config:
                app.config["WORKER_SAMPLE_FPS"] = config["FRAME_SAMPLE_FPS"]
            elif "WORKER_SAMPLE_FPS" in config and "FRAME_SAMPLE_FPS" not in config:
                app.config["FRAME_SAMPLE_FPS"] = config["WORKER_SAMPLE_FPS"]
        else:
            app.config.from_object(config)
            if hasattr(config, "FRAME_SAMPLE_FPS") and not hasattr(config, "WORKER_SAMPLE_FPS"):
                app.config["WORKER_SAMPLE_FPS"] = config.FRAME_SAMPLE_FPS
            elif hasattr(config, "WORKER_SAMPLE_FPS") and not hasattr(config, "FRAME_SAMPLE_FPS"):
                app.config["FRAME_SAMPLE_FPS"] = config.WORKER_SAMPLE_FPS

    validate_config(app.config)
    app.config["SESSION_COOKIE_SECURE"] = bool(
        app.config.get("SESSION_COOKIE_SECURE") or app.config.get("FLASK_ENV") == "pilot"
    )

    Path(app.instance_path).mkdir(parents=True, exist_ok=True)
    # Allow bounded multipart headers/fields in addition to the file-size cap.
    app.config["MAX_CONTENT_LENGTH"] = app.config["MAX_UPLOAD_MB"] * 1024 * 1024 + 1024 * 1024
    app.logger.setLevel(getattr(logging, app.config["LOG_LEVEL"], logging.INFO))
    from .logging_config import configure_logging

    configure_logging(app.config["LOG_LEVEL"])
    app.logger.handlers.clear()
    app.logger.propagate = True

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

    from .routes import create_api_blueprint

    from .routes.auth import auth_blueprint, users_blueprint

    api_blueprint = create_api_blueprint()
    api_blueprint.register_blueprint(auth_blueprint, url_prefix="/auth")
    api_blueprint.register_blueprint(users_blueprint, url_prefix="/users")
    from .routes.security import security_blueprint

    api_blueprint.register_blueprint(security_blueprint)

    app.register_blueprint(api_blueprint, url_prefix="/api")
    return app
