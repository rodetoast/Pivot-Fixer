"""Bounded local events. Event fields must not contain paths or host output."""
from datetime import datetime, timezone
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
from uuid import uuid4

APP_ID = "pivot-fixer"
VERSION = "v0.3.3"
SESSION_ID = uuid4().hex
logger = logging.getLogger(APP_ID)
logger.addHandler(logging.NullHandler())
logger.propagate = False


def user_data_dir():
    local = os.environ.get("LOCALAPPDATA")
    return (Path(local) if local else Path.home() / ".local" / "share") / "Southpaw Games" / APP_ID


def configure_logging(directory=None):
    try:
        directory = Path(directory) if directory is not None else user_data_dir() / "logs"
        directory.mkdir(parents=True, exist_ok=True)
        if not any(isinstance(h, RotatingFileHandler) for h in logger.handlers):
            handler = RotatingFileHandler(directory / "events.jsonl", maxBytes=512 * 1024,
                                          backupCount=2, encoding="utf-8")
            logger.addHandler(handler)
            logger.setLevel(logging.INFO)
        return True
    except OSError:
        return False


def event(stage, status, **fields):
    record = {"time": datetime.now(timezone.utc).isoformat(), "app_id": APP_ID,
              "version": VERSION, "session_id": SESSION_ID, "stage": stage, "status": status,
              "level": "WARNING" if status in {"failed", "partial"} else "INFO", **fields}
    logger.log(logging.WARNING if record["level"] == "WARNING" else logging.INFO,
               json.dumps(record, ensure_ascii=True))


def read_recent_events(directory):
    try:
        with (Path(directory) / "events.jsonl").open("rb") as stream:
            size = stream.seek(0, os.SEEK_END)
            stream.seek(max(0, size - 65536))
            if size > 65536:
                stream.readline()
            return stream.read(65536).decode("utf-8", errors="replace")
    except OSError:
        return ""
