"""Scheduled retention purge worker entry point."""

import logging
import signal
from threading import Event

from .. import create_app
from ..extensions import db
from ..logging_config import configure_logging
from ..services.retention import RetentionService

logger = logging.getLogger(__name__)


def run_retention_worker(stop: Event) -> None:
    app = create_app()
    configure_logging(app.config["LOG_LEVEL"])
    with app.app_context():
        while not stop.is_set():
            try:
                RetentionService(
                    db.session, app.extensions["evidence_storage"],
                ).purge_expired(
                    app.config["RETENTION_DAYS"],
                    detection_retention_days=app.config["DETECTION_RETENTION_DAYS"],
                )
            except Exception:
                logger.exception("retention_worker_iteration_failed")
            finally:
                db.session.remove()
            stop.wait(app.config["RETENTION_PURGE_INTERVAL_SECONDS"])


def main() -> None:
    stop = Event()
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    run_retention_worker(stop)


if __name__ == "__main__":
    main()
