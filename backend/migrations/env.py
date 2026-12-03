"""Alembic environment shared by Flask-Migrate and the Alembic CLI."""

from logging.config import fileConfig
from pathlib import Path

from alembic import context
from dotenv import load_dotenv
from flask import current_app

load_dotenv()

config = context.config
if config.config_file_name is not None:
    logging_config = Path(config.config_file_name)
    if not logging_config.is_file():
        logging_config = Path(__file__).resolve().parents[1] / "alembic.ini"
    if not logging_config.is_file():
        raise FileNotFoundError(f"Alembic logging configuration is missing: {logging_config}")
    fileConfig(str(logging_config))

from app import create_app  # noqa: E402
from app.extensions import db  # noqa: E402
import app.models  # noqa: E402,F401


def run_migrations() -> None:
    try:
        flask_app = current_app._get_current_object()
        app_context = None
    except RuntimeError:
        flask_app = create_app()
        app_context = flask_app.app_context()
        app_context.push()

    try:
        # Use Flask-SQLAlchemy's resolved URL so SQLite relative paths point at
        # the same instance database for both Flask-Migrate and Alembic CLI.
        database_url = db.engine.url.render_as_string(hide_password=False)
        config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
        target_metadata = db.metadata

        if context.is_offline_mode():
            context.configure(
                url=database_url,
                target_metadata=target_metadata,
                literal_binds=True,
                dialect_opts={"paramstyle": "named"},
                compare_type=True,
            )
            with context.begin_transaction():
                context.run_migrations()
        else:
            with db.engine.connect() as connection:
                context.configure(
                    connection=connection,
                    target_metadata=target_metadata,
                    compare_type=True,
                    render_as_batch=database_url.startswith("sqlite"),
                )
                with context.begin_transaction():
                    context.run_migrations()
    finally:
        if app_context is not None:
            app_context.pop()


run_migrations()
