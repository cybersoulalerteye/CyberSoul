"""Environment-specific backend configuration."""

import os


class BaseConfig:
    APP_ENV = "development"
    SECRET_KEY = os.environ.get("SECRET_KEY") or "development-only-change-me"
    SQLALCHEMY_DATABASE_URI = os.environ.get("DATABASE_URL", "sqlite:///cybersoul.db")
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True}


class DevelopmentConfig(BaseConfig):
    DEBUG = True


class TestingConfig(BaseConfig):
    APP_ENV = "testing"
    TESTING = True
    SECRET_KEY = "testing-only"
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    SQLALCHEMY_ENGINE_OPTIONS = {}


class ProductionConfig(BaseConfig):
    APP_ENV = "production"
    DEBUG = False
    SECRET_KEY = os.environ.get("SECRET_KEY")


def config_for_environment() -> type[BaseConfig]:
    """Select a configuration class from APP_ENV, defaulting to development."""
    environment = os.environ.get("APP_ENV", "development").strip().lower()
    configs: dict[str, type[BaseConfig]] = {
        "development": DevelopmentConfig,
        "testing": TestingConfig,
        "production": ProductionConfig,
    }
    try:
        return configs[environment]
    except KeyError as exc:
        raise RuntimeError(
            "APP_ENV must be one of: development, testing, production"
        ) from exc
