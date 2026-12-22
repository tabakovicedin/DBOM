
import logging
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path


LOG_DIR = Path("/var/log/dbom")
LOG_FILE = LOG_DIR / "dbom.log"

LOG_FORMAT = (
    "%(asctime)s [%(levelname)s] %(message)s"
)


def get_logger(name="dbom"):
    """
    Configure DBOM file logging.

    Keeps the current log and six daily archives,
    covering approximately seven calendar days.
    """
    LOG_DIR.mkdir(parents=True, exist_ok=True)

    logger = logging.getLogger(name)
    logger.setLevel(logging.INFO)
    logger.propagate = False

    if logger.handlers:
        return logger

    handler = TimedRotatingFileHandler(
        LOG_FILE,
        when="midnight",
        interval=1,
        backupCount=6,
        encoding="utf-8",
        delay=True,
    )

    handler.setFormatter(logging.Formatter(LOG_FORMAT))
    logger.addHandler(handler)

    return logger
