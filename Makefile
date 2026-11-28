.PHONY: setup build up down test integration terminal logs
setup:
	python3 -m demo.setup_env
build: setup
	docker build -t orders-sandbox:local -f infrastructure/Sandboxfile .
	docker compose build init launcher
up: build
	docker compose up -d
down:
	docker compose down
test: build
	docker compose run --rm --no-deps -e DATABASE_URL= init python -m pytest -q
integration: build
	docker compose run --rm verify
terminal: build
	python3 -m demo.terminal high_value
logs:
	docker compose logs -f worker
