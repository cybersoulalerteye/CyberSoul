"""Flask application factory for the AlertEye backend."""

import logging
from pathlib import Path
from typing import Any

from flask import Flask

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

    if not app.config.get("SECRET_KEY"):
        raise RuntimeError("SECRET_KEY is required; set it in the environment")
    if app.config["DETECTOR_BACKEND"] not in {"stub", "yolo"}:
        raise RuntimeError("DETECTOR_BACKEND must be either 'stub' or 'yolo'")
    if app.config["MAX_UPLOAD_MB"] <= 0:
        raise RuntimeError("MAX_UPLOAD_MB must be a positive integer")

    Path(app.instance_path).mkdir(parents=True, exist_ok=True)
    app.config["MAX_CONTENT_LENGTH"] = app.config["MAX_UPLOAD_MB"] * 1024 * 1024
    app.logger.setLevel(getattr(logging, app.config["LOG_LEVEL"], logging.INFO))

    from . import models  # noqa: F401  # Register ORM tables before Alembic inspects metadata.

    db.init_app(app)
    migrate.init_app(app, db)
    register_error_handlers(app)

    from .routes import api_blueprint

    app.register_blueprint(api_blueprint, url_prefix="/api")
    return app
