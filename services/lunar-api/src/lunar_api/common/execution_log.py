"""Emit one searchable JSON object for each business execution event."""

import json
import logging
from datetime import UTC, datetime

LOGGER_NAME = "lunar_api.execution"
logger = logging.getLogger(LOGGER_NAME)


def log_event(application: str, event: str, **fields) -> None:
    if logger.isEnabledFor(logging.INFO):
        payload = {
            "timestamp": datetime.now(UTC).isoformat(timespec="milliseconds"),
            "application": application,
            "event": event,
            **{key: value for key, value in fields.items() if value is not None},
        }
        logger.info("%s", json.dumps(payload, separators=(",", ":")))
