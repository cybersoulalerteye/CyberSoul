"""Start the configurable polling worker pool."""

import logging
import signal
from threading import Event

from .. import create_app
from .video import run_workers


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    app = create_app()
    stop = Event()
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    run_workers(app, stop)


if __name__ == "__main__":
    main()
