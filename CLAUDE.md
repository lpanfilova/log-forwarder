# Log Forwarder

## About
A log forwarding agent written in Python. It reads a Docker container's logs,
batches them, saves each batch to disk (the "spool"), and sends it to an HTTP
backend with retries. The demo app and mock backend are only for local use.

## Folders
- `agent/`: the agent. Code is in `agent/src/`, settings in `agent/config.yaml`.
  - `agent.py`: main loop
  - `collector.py`: reads logs
  - `spool.py`: saves batches to disk and sends the oldest first
  - `shipper.py`: HTTP requests and retries
  - `observability/`: Prometheus metrics
- `demo-app/`: Node.js app that writes sample logs.
- `mock-backend/`: FastAPI server that accepts batches and prints their size.

## Commands
- Run everything: `docker compose up --build`
- Watch the agent: `docker compose logs -f agent`
- See metrics: `curl http://localhost:9000/metrics`
- Stop: `docker compose down` (adding `-v` also deletes the saved batches)
- Check: `make check` runs ruff and pytest (the first run creates `.venv`). To test
  the whole flow, run the project and look for "batch delivered successfully" in
  the agent's logs.

## Workflow
Do only the stage I ask for, then stop.

1. Collect: "create an issue for X"
   Draft it with: problem, change, "Done when", and one label
   (bug, feature or harness). Create it after I approve.
   Don't make a branch or change code.
2. Choose: "work on #7"
   Read the issue, show a short plan, wait for approval.
3. Build: after I approve the plan
   Create a branch from the latest main: <number>-<short-name>.
   Change only what the issue needs. Commit on this branch.
   Run the checks and show me the result.
   Then push and open a PR with "Closes #<number>". List any failing checks
   in the PR. Never merge.
4. Fix: "fix the PR"
   Read my PR comments, fix them on the same branch and push.

When I say I merged a PR, check that its commits are in `main`, then delete its
local branch. GitHub deletes the remote branch itself.
If I close a PR without merging it, do nothing until I tell you what to do next.
Work on one issue at a time. Never commit on main.
If you find another problem, suggest an issue. Don't fix it.
Small documentation fixes don't need an issue, but still need a PR.
These rules also apply when a skill says something different.

## Things to know
- Importing `agent.py`, `collector.py`, `shipper.py` or `spool.py` starts a web
  server on port 9000 (`observability/server.py`). The import fails if the port
  is in use.
- Modules import each other by plain name (`from spool import ...`), so
  `agent/src` must be the working directory or on the Python path.
- `spool.max_files` and `spool.max_bytes` have no defaults. The agent crashes at
  startup if either is missing from the config.
- After a restart, the agent continues after the last log it saved to disk. The
  position is in `position.json` in the spool folder. If the file is missing or
  damaged, or the container was recreated, it reads from the beginning.
- If the target container stops, is recreated or doesn't exist yet, the agent
  keeps trying to connect, at most 10 seconds apart. It warns at once, then once
  a minute. It stops only if it can't reach Docker at startup.
- The agent finds its target by container name. `target_container` in the config
  must match `container_name` in `docker-compose.yml`.
- The agent mounts the Docker socket, which gives it broad access to the host.