.PHONY: dev test migrate lint sh-backend sh-frontend down nuke demo-seed eval-classify eval-extract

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

# Creates a demo firm, client and engagement, then pushes synthetic sample documents
# through the full pipeline. Prints the login to use at http://localhost:3000.
demo-seed:
	docker compose run --rm backend python -m scripts.demo_seed

# Accuracy of the configured LLM_PROVIDER on the labeled synthetic eval set.
# With LLM_PROVIDER=anthropic this makes real (billed) API calls.
eval-classify:
	docker compose run --rm backend python -m scripts.eval --stage classify

eval-extract:
	docker compose run --rm backend python -m scripts.eval --stage extract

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
