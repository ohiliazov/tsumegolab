.DEFAULT_GOAL := help
PI ?= pi@ohiliazov-pi5.local
ANSIBLE_PLAYBOOK := $(shell command -v ansible-playbook || echo uvx --from ansible-core ansible-playbook)

.PHONY: help
help: ## Show this help
	@grep -hE '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | \
		awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-12s\033[0m %s\n", $$1, $$2}'

.PHONY: serve
serve: ## Run the web UI locally
	uv run tsumegolab serve

.PHONY: check
check: ## Lint and test
	uv run ruff check src tests
	uv run ruff format --check src tests
	uv run pytest -q

.PHONY: pi-setup
pi-setup: ## Set up the Pi: tunnel, DNS, auto-deploy timer, first deploy (idempotent)
	cd ansible && $(ANSIBLE_PLAYBOOK) pi.yml

.PHONY: deploy
deploy: ## Deploy origin/main to the Pi now instead of waiting for the timer
	ssh $(PI) '~/tsumegolab/deploy/update.sh --force'

.PHONY: pi-logs
pi-logs: ## Tail the app's logs on the Pi
	ssh $(PI) 'docker compose -f ~/tsumegolab/compose.prod.yaml logs -f --tail 100'

.PHONY: pi-password
pi-password: ## Print the web UI password
	@ssh $(PI) "sed -n 's/^TSUMEGOLAB_PASSWORD=//p' ~/tsumegolab/.env.prod"
