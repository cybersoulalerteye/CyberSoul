"""Environment-based configuration. Secrets are never given defaults."""

import math
import os
from datetime import timedelta
from typing import TypeGuard

from dotenv import load_dotenv
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError, NoSuchModuleError

load_dotenv()


def _integer(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, str(default)))
    except ValueError as exc:
        raise RuntimeError(f"{name} must be an integer") from exc


def _number(name: str, default: float) -> float:
    try:
        value = float(os.environ.get(name, str(default)))
    except ValueError as exc:
        raise RuntimeError(f"{name} must be a number") from exc
    if not math.isfinite(value):
        raise RuntimeError(f"{name} must be a finite number")
    return value


def _boolean(name: str, default: bool) -> bool:
    value = os.environ.get(name, str(default)).strip().lower()
    if value not in {"true", "false"}:
        raise RuntimeError(f"{name} must be either true or false")
    return value == "true"


def resolve_sample_fps() -> float:
    """Resolve frame sampling rate from FRAME_SAMPLE_FPS (preferred) or WORKER_SAMPLE_FPS."""
    if "FRAME_SAMPLE_FPS" in os.environ:
        return _number("FRAME_SAMPLE_FPS", 2)
    if "WORKER_SAMPLE_FPS" in os.environ:
        return _number("WORKER_SAMPLE_FPS", 2)
    return 2.0


class BaseConfig:
    FLASK_ENV = "development"
    SECRET_KEY = os.environ.get("SECRET_KEY")
    GOOGLE_CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID", "").strip()
    SMTP_HOST = os.environ.get("SMTP_HOST", "").strip()
    SMTP_PORT = _integer("SMTP_PORT", 587)
    SMTP_SENDER = os.environ.get("SMTP_SENDER", "").strip()
    SMTP_USERNAME = os.environ.get("SMTP_USERNAME", "").strip()
    SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "")
    SMTP_USE_SSL = _boolean("SMTP_USE_SSL", False)
    SMTP_STARTTLS = _boolean("SMTP_STARTTLS", True)
    SQLALCHEMY_DATABASE_URI = os.environ.get("DATABASE_URL", "sqlite:///alerteye.db")
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True}
    MEDIA_ROOT = os.environ.get("MEDIA_ROOT", "./instance/media")
    MAX_UPLOAD_MB = _integer("MAX_UPLOAD_MB", 250)
    DETECTOR_BACKEND = os.environ.get("DETECTOR_BACKEND", "stub").lower()
    DETECTOR_MODEL_PATH = os.environ.get("DETECTOR_MODEL_PATH") or None
    DETECTOR_FIXTURE_PATH = os.environ.get("DETECTOR_FIXTURE_PATH") or None
    DETECTOR_CONF = _number(
        "DETECTOR_CONFIDENCE",
        _number("DETECTOR_CONF", 0.25),
    )
    DETECTOR_DEVICE = os.environ.get("DETECTOR_DEVICE", "cpu").strip()
    DETECTOR_IMGSZ = _integer("DETECTOR_IMGSZ", 640)
    TRACKER_BACKEND = os.environ.get("TRACKER_BACKEND", "none").strip().lower()
    LOG_LEVEL = os.environ.get("LOG_LEVEL", "INFO").upper()
    APP_VERSION = os.environ.get("APP_VERSION", "0.1.0")
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Strict"
    SESSION_COOKIE_SECURE = os.environ.get("FLASK_ENV", "development").lower() == "pilot"
    PERMANENT_SESSION_LIFETIME = timedelta(hours=12)
    WORKER_SAMPLE_FPS = resolve_sample_fps()
    FRAME_SAMPLE_FPS = WORKER_SAMPLE_FPS
    WORKER_CONCURRENCY = _integer("WORKER_CONCURRENCY", 1)
    WORKER_MAX_ATTEMPTS = _integer("WORKER_MAX_ATTEMPTS", 3)
    WORKER_POLL_SECONDS = _number("WORKER_POLL_SECONDS", 2)
    WORKER_PROGRESS_EVERY = _integer("WORKER_PROGRESS_EVERY", 10)
    RETENTION_DAYS = _integer("RETENTION_DAYS", 30)
    DETECTION_RETENTION_DAYS = _integer("DETECTION_RETENTION_DAYS", 30)
    RETENTION_PURGE_INTERVAL_SECONDS = _integer("RETENTION_PURGE_INTERVAL_SECONDS", 86400)
    BACKUP_STATUS_FILE = os.environ.get(
        "BACKUP_STATUS_FILE", "instance/backup-status.json"
    ).strip()
    BACKUP_MAX_AGE_HOURS = _integer("BACKUP_MAX_AGE_HOURS", 36)
    TLS_TERMINATED = _boolean("TLS_TERMINATED", False)
    BACKUP_RESTORE_LAST_TEST = os.environ.get("BACKUP_RESTORE_LAST_TEST", "").strip() or None
    ALLOW_UNCERTAIN_RESOLUTION = _boolean("ALLOW_UNCERTAIN_RESOLUTION", False)


class DevelopmentConfig(BaseConfig):
    DEBUG = True


class TestingConfig(BaseConfig):
    FLASK_ENV = "test"
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    SQLALCHEMY_ENGINE_OPTIONS = {}


class PilotConfig(BaseConfig):
    FLASK_ENV = "pilot"
    DEBUG = False


def config_for_environment() -> type[BaseConfig]:
    """Select configuration by FLASK_ENV, defaulting to development."""
    environment = os.environ.get("FLASK_ENV", "development").strip().lower()
    configs: dict[str, type[BaseConfig]] = {
        "development": DevelopmentConfig,
        "test": TestingConfig,
        "pilot": PilotConfig,
    }
    try:
        return configs[environment]
    except KeyError as exc:
        raise RuntimeError(
            "FLASK_ENV must be one of: development, test, pilot"
        ) from exc


def validate_config(config: dict) -> None:
    """Reject missing or unsafe settings before the application serves requests."""
    def is_finite_number(value: object) -> TypeGuard[int | float]:
        return (
            isinstance(value, (int, float))
            and not isinstance(value, bool)
            and math.isfinite(value)
        )

    def is_integer(value: object) -> TypeGuard[int]:
        return isinstance(value, int) and not isinstance(value, bool)

    environment = config.get("FLASK_ENV")
    if environment not in {"development", "test", "pilot"}:
        raise RuntimeError("FLASK_ENV must be one of: development, test, pilot")
    secret_key = config.get("SECRET_KEY")
    if not isinstance(secret_key, str) or not secret_key.strip():
        raise RuntimeError("SECRET_KEY is required; set it in the environment")
    database_uri = str(config.get("SQLALCHEMY_DATABASE_URI", "")).strip()
    if not database_uri:
        raise RuntimeError("DATABASE_URL cannot be blank")
    try:
        database_url = make_url(database_uri)
        database_url.get_dialect()
    except (ArgumentError, NoSuchModuleError) as exc:
        raise RuntimeError("DATABASE_URL must be a valid SQLAlchemy URL") from exc
    if environment == "pilot" and database_url.get_backend_name() != "postgresql":
        raise RuntimeError("DATABASE_URL must use PostgreSQL when FLASK_ENV=pilot")
    if not str(config.get("MEDIA_ROOT", "")).strip():
        raise RuntimeError("MEDIA_ROOT cannot be blank")
    if not is_integer(config.get("SMTP_PORT")) or not 1 <= config["SMTP_PORT"] <= 65535:
        raise RuntimeError("SMTP_PORT must be between 1 and 65535")
    if config.get("DETECTOR_BACKEND") not in {"stub", "yolo"}:
        raise RuntimeError("DETECTOR_BACKEND must be either 'stub' or 'yolo'")
    if config["DETECTOR_BACKEND"] == "yolo" and not str(
        config.get("DETECTOR_MODEL_PATH") or ""
    ).strip():
        raise RuntimeError("DETECTOR_MODEL_PATH is required when DETECTOR_BACKEND=yolo")
    if config.get("TRACKER_BACKEND") not in {"none", "bytetrack"}:
        raise RuntimeError("TRACKER_BACKEND must be either 'none' or 'bytetrack'")
    if str(config.get("LOG_LEVEL", "")) not in {
        "DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL",
    }:
        raise RuntimeError("LOG_LEVEL must be a valid Python logging level")
    confidence = config.get("DETECTOR_CONF")
    image_size = config.get("DETECTOR_IMGSZ")
    if (
        not is_finite_number(confidence)
        or not 0 <= confidence < 1
        or not is_integer(image_size)
        or image_size < 32
    ):
        raise RuntimeError("Detector confidence and image-size settings are invalid")
    if not str(config.get("DETECTOR_DEVICE", "")).strip():
        raise RuntimeError("DETECTOR_DEVICE cannot be blank")
    if not is_integer(config.get("MAX_UPLOAD_MB")) or config["MAX_UPLOAD_MB"] <= 0:
        raise RuntimeError("MAX_UPLOAD_MB must be a positive integer")
    if (
        not is_finite_number(config.get("WORKER_SAMPLE_FPS"))
        or config["WORKER_SAMPLE_FPS"] <= 0
        or not is_integer(config.get("WORKER_CONCURRENCY"))
        or config["WORKER_CONCURRENCY"] < 1
    ):
        raise RuntimeError("Worker sample rate and concurrency must be positive")
    if "FRAME_SAMPLE_FPS" in config and (
        not is_finite_number(config.get("FRAME_SAMPLE_FPS"))
        or config["FRAME_SAMPLE_FPS"] <= 0
    ):
        raise RuntimeError("FRAME_SAMPLE_FPS must be a positive number")
    if (
        not is_integer(config.get("WORKER_MAX_ATTEMPTS"))
        or config["WORKER_MAX_ATTEMPTS"] < 1
    ):
        raise RuntimeError("WORKER_MAX_ATTEMPTS must be a positive integer")
    if (
        not is_finite_number(config.get("WORKER_POLL_SECONDS"))
        or config["WORKER_POLL_SECONDS"] <= 0
    ):
        raise RuntimeError("WORKER_POLL_SECONDS must be a positive number")
    if not is_integer(config.get("WORKER_PROGRESS_EVERY")) or config["WORKER_PROGRESS_EVERY"] < 1:
        raise RuntimeError("WORKER_PROGRESS_EVERY must be a positive integer")
    if not is_integer(config.get("RETENTION_DAYS")) or config["RETENTION_DAYS"] < 1:
        raise RuntimeError("RETENTION_DAYS must be a positive integer")
    if (
        not is_integer(config.get("DETECTION_RETENTION_DAYS"))
        or config["DETECTION_RETENTION_DAYS"] < 1
    ):
        raise RuntimeError("DETECTION_RETENTION_DAYS must be a positive integer")
    if (
        not is_integer(config.get("RETENTION_PURGE_INTERVAL_SECONDS"))
        or config["RETENTION_PURGE_INTERVAL_SECONDS"] < 60
    ):
        raise RuntimeError("RETENTION_PURGE_INTERVAL_SECONDS must be at least 60")
    if not str(config.get("BACKUP_STATUS_FILE", "")).strip():
        raise RuntimeError("BACKUP_STATUS_FILE cannot be blank")
    if (
        not is_integer(config.get("BACKUP_MAX_AGE_HOURS"))
        or config["BACKUP_MAX_AGE_HOURS"] < 1
    ):
        raise RuntimeError("BACKUP_MAX_AGE_HOURS must be a positive integer")
    if not isinstance(config.get("TLS_TERMINATED"), bool):
        raise RuntimeError("TLS_TERMINATED must be a boolean")
    if not isinstance(config.get("ALLOW_UNCERTAIN_RESOLUTION"), bool):
        raise RuntimeError("ALLOW_UNCERTAIN_RESOLUTION must be a boolean")
    if not str(config.get("APP_VERSION", "")).strip():
        raise RuntimeError("APP_VERSION cannot be blank")
    test_date = config.get("BACKUP_RESTORE_LAST_TEST")
    if test_date is not None:
        from datetime import date

        try:
            parsed = date.fromisoformat(test_date)
        except (TypeError, ValueError) as exc:
            raise RuntimeError("BACKUP_RESTORE_LAST_TEST must be an ISO date (YYYY-MM-DD)") from exc
        if parsed > date.today():
            raise RuntimeError("BACKUP_RESTORE_LAST_TEST cannot be in the future")
