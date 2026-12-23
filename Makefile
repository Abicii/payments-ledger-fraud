.PHONY: up down build logs migrate lint test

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
