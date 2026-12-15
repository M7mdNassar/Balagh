import json
import logging
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return json.dumps(
            {
                "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(),
                "level": record.levelname,
                "logger": record.name,
                "message": record.getMessage(),
                **record.__dict__.get("fields", {}),
            }
        )


def configure_logging(log_file: Path | None = None) -> None:
    # Pool warnings can include unredacted connection errors. Runtime handlers
    # report acquisition failures by exception class, without DSN details.
    logging.getLogger("psycopg.pool").setLevel(logging.ERROR)
    logger = logging.getLogger("balagh")
    handler = (
        RotatingFileHandler(log_file, maxBytes=2_000_000, backupCount=3, encoding="utf-8")
        if log_file
        else logging.StreamHandler()
    )
    handler.setFormatter(JsonFormatter())
    for previous in logger.handlers:
        previous.close()
    logger.handlers = [handler]
    logger.setLevel(logging.INFO)
    logger.propagate = False
