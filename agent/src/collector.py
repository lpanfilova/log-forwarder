# collector.py

import logging
import time
from collections.abc import Iterator

import docker
from docker.errors import DockerException, NotFound
from observability import metrics
from position import Position

# Set logging with LOGGER_NAME
LOGGER_NAME = "collector_logger"
logger = logging.getLogger(LOGGER_NAME)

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

# Stream logs from a Docker container and convert them into structured logs
def _iter_stream_container_logs(
        target_container: str,
        start: Position | None,
) -> Iterator[tuple[dict, Position]]:

    logger.info("connecting to docker for target_container=%s", target_container)

    try:
        client = docker.DockerClient(base_url="unix://var/run/docker.sock")
        container = client.containers.get(target_container)
    except NotFound:
        logger.exception("target container not found: target_container=%s", target_container)
        raise
    except DockerException:
        logger.exception("failed to connect to docker or container=%s", target_container)
        raise

    logger.info("docker log stream established for target_container=%s", target_container)

    # A recreated container has a new ID and a new log
    if start and start.container_id != container.id:
        logger.info("container was recreated, reading its logs from the beginning")
        start = None

    options = {}
    if start:
        logger.info("continuing after the last stored log: time=%s", start.time)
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