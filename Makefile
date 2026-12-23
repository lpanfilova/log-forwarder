PYTHON ?= python3
BIN := .venv/bin

.PHONY: check

# Run both tools, even if the first one fails.
check: .venv/installed
	@status=0; \
	$(BIN)/ruff check . || status=1; \
	$(BIN)/pytest agent/tests || status=1; \
	exit $$status

.venv/installed: agent/requirements.txt agent/requirements-dev.txt
	$(PYTHON) -m venv .venv
	$(BIN)/pip install -q -r agent/requirements-dev.txt
	touch $@
