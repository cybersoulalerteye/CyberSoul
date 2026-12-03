"""Environment-based configuration. Secrets are never given defaults."""

import os
from datetime import timedelta


class BaseConfig:
    FLASK_ENV = "development"
    SECRET_KEY = os.environ.get("SECRET_KEY")
    SQLALCHEMY_DATABASE_URI = os.environ.get("DATABASE_URL", "sqlite:///alerteye.db")
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True}
    MEDIA_ROOT = os.environ.get("MEDIA_ROOT", "./media")
    MAX_UPLOAD_MB = int(os.environ.get("MAX_UPLOAD_MB", "250"))
    DETECTOR_BACKEND = os.environ.get("DETECTOR_BACKEND", "stub").lower()
    DETECTOR_MODEL_PATH = os.environ.get("DETECTOR_MODEL_PATH") or None
    DETECTOR_CONF = float(os.environ.get("DETECTOR_CONF", "0.25"))
    DETECTOR_DEVICE = os.environ.get("DETECTOR_DEVICE", "cpu").strip()
    DETECTOR_IMGSZ = int(os.environ.get("DETECTOR_IMGSZ", "640"))
    LOG_LEVEL = os.environ.get("LOG_LEVEL", "INFO").upper()
    APP_VERSION = os.environ.get("APP_VERSION", "0.1.0")
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Strict"
    SESSION_COOKIE_SECURE = os.environ.get("FLASK_ENV", "development").lower() == "production"
    PERMANENT_SESSION_LIFETIME = timedelta(hours=12)
    ALLOW_UNCERTAIN_RESOLUTION = os.environ.get("ALLOW_UNCERTAIN_RESOLUTION", "false").lower() == "true"
    WORKER_SAMPLE_FPS = float(os.environ.get("WORKER_SAMPLE_FPS", "2"))
    WORKER_CONCURRENCY = int(os.environ.get("WORKER_CONCURRENCY", "1"))
    WORKER_MAX_ATTEMPTS = int(os.environ.get("WORKER_MAX_ATTEMPTS", "3"))
    WORKER_POLL_SECONDS = float(os.environ.get("WORKER_POLL_SECONDS", "2"))
    WORKER_PROGRESS_EVERY = int(os.environ.get("WORKER_PROGRESS_EVERY", "10"))


class DevelopmentConfig(BaseConfig):
    DEBUG = True


class TestingConfig(BaseConfig):
    FLASK_ENV = "testing"
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    SQLALCHEMY_ENGINE_OPTIONS = {}


class ProductionConfig(BaseConfig):
    FLASK_ENV = "production"
    DEBUG = False


def config_for_environment() -> type[BaseConfig]:
    """Select configuration by FLASK_ENV, defaulting to development."""
    environment = os.environ.get("FLASK_ENV", "development").strip().lower()
    configs: dict[str, type[BaseConfig]] = {
        "development": DevelopmentConfig,
        "testing": TestingConfig,
        "production": ProductionConfig,
    }
    try:
        return configs[environment]
    except KeyError as exc:
        raise RuntimeError(
            "FLASK_ENV must be one of: development, testing, production"
        ) from exc
