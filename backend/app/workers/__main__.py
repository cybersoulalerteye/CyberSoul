"""Start the configurable polling worker pool."""

import signal
from threading import Event

from ..logging_config import configure_logging
from .. import create_app
from .video import run_workers


def main() -> None:
    app = create_app()
    configure_logging(app.config["LOG_LEVEL"])
    stop = Event()
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    run_workers(app, stop)


if __name__ == "__main__":
    main()
