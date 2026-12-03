"""Flask application factory for the AlertEye backend."""

from pathlib import Path
from typing import Any

from flask import Flask

from .config import config_for_environment
from .extensions import db, migrate


def create_app(config: Any | None = None) -> Flask:
    """Create and configure the Flask app without opening external services."""
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(config_for_environment())

    if config is not None:
        if isinstance(config, dict):
            app.config.from_mapping(config)
        else:
            app.config.from_object(config)

    if app.config["APP_ENV"] == "production" and not app.config.get("SECRET_KEY"):
        raise RuntimeError("SECRET_KEY must be set when APP_ENV=production")

    Path(app.instance_path).mkdir(parents=True, exist_ok=True)
    db.init_app(app)
    migrate.init_app(app, db)

    from .api import api_blueprint

    app.register_blueprint(api_blueprint, url_prefix="/api/v1")
    return app
