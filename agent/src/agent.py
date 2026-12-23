# agent.py

import logging
import queue
import threading
import time

from collector import iter_events
from config import load_config
from position import Position, load_position, save_position
from spool import DiskSpool, SpoolConfig, SpoolSender

LOGGER_NAME = "agent_logger"

# Most logs that can wait between reading and batching
# When the queue is full, reading pauses, so memory can't grow without limit
MAX_QUEUED_EVENTS = 1000

# Pause before the next try when there is nothing to send or a send failed
SEND_PAUSE_SECONDS = 1.0

# Put in the queue when the log stream ends
STREAM_ENDED = object()

# Configures application logging at startup
# Format: timestamp, log level, logger name (agent/collector/shipper/spool modules), message
def setup_logging(level: str) -> None:
    root = logging.getLogger()

    # Checks if logging was configured before (so that level can be reset later)
    # logging.basicConfig runs only once, so setup_logging(cfg.log_level)  won't update configuration
    if not root.handlers:
        logging.basicConfig(
            level=level,
            format="%(asctime)s %(name)s %(levelname)s %(message)s",
        )
    
    # Update log level
    root.setLevel(getattr(logging, level.upper(), logging.INFO))

# Runs in its own thread: waits for logs and passes them to the main loop
# A reading error is passed on too, so the main loop can stop with it
def read_events(cfg, events: queue.Queue, start: Position | None) -> None:
    try:
        for item in iter_events(cfg, start):
            events.put(item)
    except Exception as exc:  # noqa: BLE001 (the main loop raises it)
        events.put(exc)
    else:
        events.put(STREAM_ENDED)

# Runs in its own thread: sends saved batches, oldest first, until stop is set
# A slow or failing backend blocks only this thread, not saving
def send_batches(sender: SpoolSender, stop: threading.Event) -> None:
    logger = logging.getLogger(LOGGER_NAME)

    while not stop.is_set():
        try:
            flushed = sender.flush_once()
        except Exception:
            logger.exception("unexpected error while sending; will try again")
            flushed = False

        if flushed:
            logger.info("flushed one batch from spool to backend")
        else:
            stop.wait(SEND_PAUSE_SECONDS)

# MAIN agent loop
# Loads configuration, initializes disk storage and log sender
# Starts the reading and sending threads, then batches logs in memory and persists batches to disk
def run() -> None:

    # Log before config loads (makes config-loading logs visible)
    setup_logging("DEBUG")

    # Load runtime configuration (YAML)
    cfg = load_config()
    
    # Spool disk storage configuration (stores logs on disk when backend server is down)
    spool = DiskSpool(
        SpoolConfig(
            spool_dir=cfg.spool_dir,
            max_spool_files=cfg.spool_max_files,
            max_spool_bytes=cfg.spool_max_bytes,
        )
    )

    # Send from disk configuration (takes batches from disk and sends them to backend)
    # Includes retry and backoff logic
    sender = SpoolSender(
        spool=spool,
        server_url=cfg.backend_url,
        timeout_seconds=cfg.shipper_timeout_seconds,
        max_attempts=cfg.shipper_max_attempts,
        backoff_initial=cfg.shipper_backoff_initial_seconds,
        backoff_max=cfg.shipper_backoff_max_seconds,
    )

    # Final logging setup after config loads
    setup_logging(cfg.log_level)
    logger = logging.getLogger(LOGGER_NAME)
    logger.info("final log level applied: %s", cfg.log_level)

    # Startup log
    logger.info(
        "agent started backend_url=%s container=%s", 
        cfg.backend_url, 
        cfg.target_container
    )
    
    # Continue after the last log stored before a restart
    start = load_position(cfg.spool_dir)

    events = queue.Queue(maxsize=MAX_QUEUED_EVENTS)
    stop = threading.Event()

    # Daemon threads don't keep the agent running after the main loop ends
    threading.Thread(target=read_events, args=(cfg, events, start), daemon=True).start()
    threading.Thread(target=send_batches, args=(sender, stop), daemon=True).start()

    try:
        save_batches(cfg, events, spool)
    finally:
        stop.set()

# Batches logs in memory and saves each batch to disk
# Returns when the log stream ends, raises if reading failed
def save_batches(cfg, events: queue.Queue, spool: DiskSpool) -> None:
    logger = logging.getLogger(LOGGER_NAME)

    # In-memory buffer for batching events before writing to disk
    # Logs from this buffer can be lost if agent crashes
    buf = []

    # Position of the last log in the buffer
    position = None

    # Time of last flush to disk (monotonic: not affected by system clock changes)
    last_flush = time.monotonic()

    while True:
        # Wait for a log, but only until the next time-based flush is due
        timeout = None
        if buf:
            timeout = max(0, last_flush + cfg.batch_flush_seconds - time.monotonic())

        try:
            item = events.get(timeout=timeout)
        except queue.Empty:
            pass
        else:
            if item is STREAM_ENDED:
                return
            if isinstance(item, Exception):
                raise item
            event, position = item
            buf.append(event)

        now = time.monotonic()

        # Flush conditions: batch size reached or max time since last flush exceeded
        flush_due_to_size = len(buf) >= cfg.batch_max_events
        flush_due_to_time = (now - last_flush) >= cfg.batch_flush_seconds

        # If flush condition is met - persist batch to disk
        if buf and (flush_due_to_size or flush_due_to_time):
            batch = buf
            buf = [] # reset buffer
            last_flush = now

            # Save flush reason for debugging/observability
            reason = "size" if flush_due_to_size else "time"
            logger.info(
                "flushing batch to spool: reason=%s batch_size=%s",
                reason,
                len(batch),
            )

            # Persist batch to disk
            # Logs persisted cannot be lost
            path = spool.persist_batch(batch)

            # Only after the batch is saved: a crash in between can cause
            # duplicates, but no lost logs
            if position:
                save_position(cfg.spool_dir, position)

            logger.info(
                "batch persisted to spool: path=%s batch_size=%s",
                path,
                len(batch),
            )

if __name__ == "__main__":
    run()
