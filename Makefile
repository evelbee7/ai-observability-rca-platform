# RCA Platform — common workflows.
# Requires: docker (with compose v2), and host Python 3.11+ with
# `pip install -e .[dev]` for the local test/lint/doctor targets.

COMPOSE := docker compose -f docker/docker-compose.yml

.PHONY: help up down ps logs rebuild migrate model doctor benchmark rca test lint frontend-dev

help:
	@echo "make up             - build & start the whole stack (detached)"
	@echo "make down           - stop the stack"
	@echo "make logs s=api     - follow logs of a service (default: rca-engine)"
	@echo "make migrate        - re-run ClickHouse migrations (idempotent)"
	@echo "make model          - pull the LLM into the ollama volume"
	@echo "make doctor         - health-check every component from the host"
	@echo "make benchmark      - run the fault-injection accuracy benchmark"
	@echo "make rca s=payment  - one-shot RCA analysis from the CLI"
	@echo "make test           - unit tests (pure logic, no services needed)"
	@echo "make lint           - ruff lint"

up:
	$(COMPOSE) up -d --build

down:
	$(COMPOSE) down

ps:
	$(COMPOSE) ps

logs:
	$(COMPOSE) logs -f $(if $(s),$(s),rca-engine)

migrate:
	$(COMPOSE) run --rm db-migrate

model:
	$(COMPOSE) up ollama-init

doctor:
	python scripts/doctor.py

benchmark:
	$(COMPOSE) --profile tools run --rm benchmark

rca:
	$(COMPOSE) --profile tools run --rm rca-cli \
		python scripts/rca_cli.py --service $(if $(s),$(s),payment)

test:
	python -m pytest

lint:
	python -m ruff check .

frontend-dev:
	cd frontend && npm run dev
