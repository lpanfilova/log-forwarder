# Log Agent

A log forwarding agent written in Python. It streams logs from a Docker container, batches them, stores each batch on disk, and delivers it to an HTTP backend with retries.

## How it works

```
container logs -> collector -> in-memory batch -> disk spool -> shipper -> backend
```

- **Collector** follows the target container's log stream through the Docker API.
- **Batching** flushes by size or by time, whichever limit is reached first.
- **Disk spool** writes each batch atomically as a JSONL file before sending it. Batches stay on disk until they are delivered, so they survive backend outages and agent restarts. When the spool exceeds its limits, the oldest batches are dropped first.
- **Shipper** retries timeouts, connection errors and temporary HTTP errors using exponential backoff with jitter. Batches rejected with a permanent error, such as 400, are dropped so they don't block the queue.
- **Metrics** are exposed in Prometheus format.

## Run it

You need Docker with Docker Compose.

```bash
docker compose up --build
```

This starts the agent with two helper services:

| Service | Purpose | Port |
| --- | --- | --- |
| `agent` | Collects and forwards logs; metrics at <http://localhost:9000/metrics> | 9000 |
| `demo-app` | Node.js app that emits sample structured logs | 8888 |
| `mock-backend` | FastAPI endpoint that accepts batches and prints their size | 8001 |

To see the spool at work, stop the backend, wait a little, and start it again:

```bash
docker compose stop mock-backend
docker compose start mock-backend
docker compose logs -f agent
```

The agent mounts the Docker socket to read container logs. This gives it broad access to the Docker host, so run it only in environments you trust.

## Configuration

Settings are in [`agent/config.yaml`](agent/config.yaml). Set `CONFIG_PATH` to use another file.

| Setting | Meaning |
| --- | --- |
| `backend_url` | Where batches are sent |
| `target_container` | Name of the container to follow |
| `batch.*` | Flush size and interval |
| `shipper.*` | Request timeout, retry attempts and backoff |
| `spool.*` | Spool directory and limits on files and bytes |
| `run.mode` | `docker`, or `local_test` to generate logs without Docker |
| `log.level` | Agent log level |
