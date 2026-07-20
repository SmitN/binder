.PHONY: dev test migrate lint sh-backend sh-frontend down nuke

dev:
	docker compose up --build

test:
	docker compose --profile test run --rm test pytest

migrate:
	docker compose run --rm backend alembic upgrade head

lint:
	docker compose run --rm backend ruff check app tests
	docker compose run --rm backend mypy app
	docker compose run --rm frontend npm run lint

sh-backend:
	docker compose run --rm backend bash

sh-frontend:
	docker compose run --rm frontend bash

down:
	docker compose down

nuke:
	@echo "This deletes ALL local data: postgres, redis, minio, node_modules, .next volumes."
	@read -p "Are you sure? [y/N] " confirm && [ "$$confirm" = "y" ] || exit 1
	docker compose down -v
