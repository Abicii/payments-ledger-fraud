.PHONY: up down build logs migrate lint test prune-idempotency

up:
	docker compose up -d --build

down:
	docker compose down

build:
	docker compose build

logs:
	docker compose logs -f payments-api

migrate:
	docker compose exec payments-api alembic upgrade head

lint:
	ruff check .

test:
	pytest services/payments-api

prune-idempotency:
	docker compose exec payments-api python -m app.jobs.prune_idempotency_keys
