# position.py

import json
import logging
import os
from dataclasses import asdict, dataclass
from datetime import datetime

LOGGER_NAME = "position_logger"
logger = logging.getLogger(LOGGER_NAME)

FILE_NAME = "position.json"

# Last log that is stored on disk, so a restarted agent can continue after it
@dataclass(frozen=True)
class Position:
    container_id: str
    time: str   # Docker's time of the log, e.g. 2026-01-31T10:20:30.123456789Z
    count: int  # how many logs with this time are stored (parts of a long line share one time)

    # Time in whole seconds, rounded down
    def seconds(self) -> int:
        return int(datetime.fromisoformat(self.time[:19] + "+00:00").timestamp())

# Returns the saved position, or None if there is none or the file is damaged
def load_position(spool_dir: str) -> Position | None:
    path = os.path.join(spool_dir, FILE_NAME)
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        position = Position(str(data["container_id"]), str(data["time"]), int(data["count"]))
        position.seconds() # fails if the time is damaged
    except FileNotFoundError:
        return None
    except (ValueError, KeyError, TypeError):
        logger.warning("damaged position file, reading logs from the beginning: path=%s", path)
        return None
    return position

# Saves the position atomically: a crash can't leave a half-written file
def save_position(spool_dir: str, position: Position) -> None:
    path = os.path.join(spool_dir, FILE_NAME)
    tmp_path = os.path.join(spool_dir, f".tmp_{FILE_NAME}")
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(asdict(position), f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp_path, path)
