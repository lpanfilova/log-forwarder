# collector.py

import logging
import time
from collections.abc import Iterator

import docker
from docker.errors import DockerException, NotFound
from docker.utils.socket import SocketError
from observability import metrics
from position import Position

# Set logging with LOGGER_NAME
LOGGER_NAME = "collector_logger"
logger = logging.getLogger(LOGGER_NAME)

# Pause before connecting again, doubled after each try without new logs
RECONNECT_FIRST_SECONDS = 1
RECONNECT_MAX_SECONDS = 10

# How often to repeat the warning while there is no connection
WARNING_INTERVAL_SECONDS = 60

# Log iterator
# Streams logs from:
# - target container
# - local test service
# Yields each log with its position (None for test logs)
# Continues after the start position, if there is one
def iter_events(cfg, start: Position | None) -> Iterator[tuple[dict, Position | None]]:
    
    mode = cfg.run_mode

    logger.info("collector starting in mode=%s", mode)
    
    if mode == "local_test":
        yield from _iter_local_test_events(cfg)
    else:
        yield from _iter_stream_container_logs(cfg.target_container, start)

# Streams logs from a Docker container and never ends
# Waits for the container if it doesn't exist, and connects again when the stream ends
# Raises only if Docker itself can't be reached at startup
def _iter_stream_container_logs(
        target_container: str,
        start: Position | None,
) -> Iterator[tuple[dict, Position]]:

    logger.info("connecting to docker for target_container=%s", target_container)

    try:
        client = docker.DockerClient(base_url="unix://var/run/docker.sock")
    except DockerException:
        logger.exception("failed to connect to docker")
        raise

    position = start
    delay = RECONNECT_FIRST_SECONDS
    since_warning = None # seconds since the last warning, None if there was none yet

    while True:
        try:
            # Search by name each time: a recreated container has a new ID
            container = client.containers.get(target_container)
            for event, last_read in _read_container_logs(container, target_container, position):
                position = last_read
                delay = RECONNECT_FIRST_SECONDS
                since_warning = None
                yield event, position
            problem = "log stream ended"
        except NotFound:
            problem = "container not found"
        except (DockerException, SocketError, OSError) as exc:
            problem = f"connection failed: {exc!r}"

        # Warn at once, then only once in a while
        if since_warning is None or since_warning >= WARNING_INTERVAL_SECONDS:
            logger.warning(
                "no logs from target container, will keep trying: target_container=%s problem=%s",
                target_container,
                problem,
            )
            since_warning = 0

        time.sleep(delay)
        since_warning += delay
        delay = min(delay * 2, RECONNECT_MAX_SECONDS)

# Reads one container's logs until the stream ends and converts them into structured logs
# Continues after the start position, if it belongs to this container
def _read_container_logs(
        container,
        target_container: str,
        start: Position | None,
) -> Iterator[tuple[dict, Position]]:

    # A recreated container has a new ID and a new log
    if start and start.container_id != container.id:
        start = None

    # A stopped container only repeats its old log, so don't report it on every try
    if container.status == "running":
        logger.info(
            "docker log stream established: target_container=%s continue_after=%s",
            target_container,
            start.time if start else "beginning",
        )

    options = {}
    if start:
        options["since"] = start.seconds()

    last_time = None
    count = 0

    for raw in container.logs(stream=True, follow=True, timestamps=True, **options):
        line = raw.decode("utf-8", errors="replace").rstrip("\n")

        # Each line starts with its time
        # Docker splits long lines into parts with the same time, so count them
        log_time = line.split(" ", 1)[0]
        count = count + 1 if log_time == last_time else 1
        last_time = log_time

        # Docker starts from the whole second, so skip logs that are already stored
        if start and (log_time, count) <= (start.time, start.count):
            continue

        event = {
            "service": target_container,
            "source": "stdout",
            "message": line,
            "ts_collected": time.time(),
        }

        metrics.logs_collected.inc()
        
        yield event, Position(container.id, log_time, count)

# Generates test logs for local testing
def _iter_local_test_events(cfg) -> Iterator[tuple[dict, None]]:
    
    interval = float(getattr(cfg, "run_local_test_interval_seconds", 2))
    i = 0

    logger.info("local_test log generator started: interval_seconds=%s", interval)

    while True:
        i += 1
        
        event = {
            "service": "local_test",
            "source": "stdout",
            "message": f"test log {i}",
            "ts_collected": time.time(),
        }
        
        metrics.logs_collected.inc()
        yield event, None
        time.sleep(interval)