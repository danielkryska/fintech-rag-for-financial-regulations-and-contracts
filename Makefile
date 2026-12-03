# Local development, checks, and Terraform entry points for the RAG showcase.
SHELL := /bin/bash
.DEFAULT_GOAL := help

ENV ?= local
COMPOSE_FILE ?= local/docker-compose.yml
ENV_FILE ?= local/.env.local
MINISTACK_ENDPOINT ?= http://localhost:4566

# uv is often absent from a fresh shell on Windows. Use PATH when available,
# then fall back to the Python user-scripts directory from the documented setup.
UV ?= $(shell command -v uv 2>/dev/null | head -n 1)
ifeq ($(strip $(UV)),)
UV := $(firstword $(wildcard $(HOME)/AppData/Local/Packages/PythonSoftwareFoundation.Python.*/LocalCache/local-packages/Python*/Scripts/uv.exe) $(wildcard /c/Users/*/AppData/Local/Packages/PythonSoftwareFoundation.Python.*/LocalCache/local-packages/Python*/Scripts/uv.exe))
endif

# Compose: prefer standalone docker-compose, then docker compose, then podman compose.
COMPOSE ?= $(shell command -v docker-compose 2>/dev/null | head -n 1)
ifeq ($(strip $(COMPOSE)),)
COMPOSE := $(shell { command -v docker >/dev/null 2>&1 && echo "docker compose"; } || { command -v podman >/dev/null 2>&1 && echo "podman compose"; } || echo docker-compose)
endif

# The v1 environment is local; both Terraform roots are applied here.
TF_ROOTS := network infrastructure
TF_LOCAL_ENV := AWS_ACCESS_KEY_ID=test AWS_SECRET_ACCESS_KEY=test AWS_REGION=eu-central-1 AWS_DEFAULT_REGION=eu-central-1 AWS_EC2_METADATA_DISABLED=true TF_IN_AUTOMATION=1

.PHONY: help bootstrap up down ps logs compose-check check-uv contracts lint test tf-check tf-bootstrap tf-network tf-plan tf-apply identity-check lambda-build drawings-png

help: ## Show the available targets.
	@grep -hE '^[a-zA-Z0-9_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-16s %s\n", $$1, $$2}'

bootstrap: ## Create local/.env.local with generated local secrets.
	@bash local/scripts/bootstrap.sh "$(ENV_FILE)" "local/.env.example"

up: bootstrap ## Start MiniStack, Keycloak, OpenSearch, and the observability stack.
	$(COMPOSE) --env-file $(ENV_FILE) -f $(COMPOSE_FILE) up -d
	@echo "MiniStack http://localhost:4566  Keycloak http://localhost:8080"
	@echo "OpenSearch http://localhost:9200  Jaeger http://localhost:16686  Grafana http://localhost:3000"

down: ## Stop the local stack (volumes are kept).
	$(COMPOSE) --env-file $(ENV_FILE) -f $(COMPOSE_FILE) down

ps: ## Show local stack status.
	$(COMPOSE) --env-file $(ENV_FILE) -f $(COMPOSE_FILE) ps

logs: ## Follow local stack logs.
	$(COMPOSE) --env-file $(ENV_FILE) -f $(COMPOSE_FILE) logs -f --tail=100

compose-check: bootstrap ## Validate the compose file without starting it.
	$(COMPOSE) --env-file $(ENV_FILE) -f $(COMPOSE_FILE) config -q

check-uv:
	@test -n "$(UV)" || { echo "uv not found; install uv or run make UV=/path/to/uv"; exit 1; }
	@test -x "$(UV)" || command -v "$(UV)" >/dev/null 2>&1 || { echo "uv not executable: $(UV)"; exit 1; }

contracts: check-uv ## Regenerate contract DTOs and the TypeScript types.
	cd backend && "$(UV)" run python -m rag.contracts.codegen

lint: check-uv ## Run backend lint and type checks (UI when it exists).
	cd backend && "$(UV)" run ruff check .
	cd backend && "$(UV)" run ruff format --check .
	cd backend && "$(UV)" run mypy src
	@if [ -f ui/package.json ]; then cd ui && npm run lint; else echo "ui/package.json not present yet; skipping UI lint"; fi

test: check-uv ## Run backend unit tests (integration and UI excluded unless present).
	cd backend && "$(UV)" run pytest -m "not integration"
	@if [ -f ui/package.json ]; then cd ui && npm test -- --run; else echo "ui/package.json not present yet; skipping UI tests"; fi

drawings-png: ## Re-export every architecture drawing to PNG at --scale 3.
	./scripts/export-drawings.sh

tf-check: ## Run terraform fmt/validate and tflint on both roots.
	terraform fmt -check -recursive network infrastructure
	@set -e; for d in $(TF_ROOTS); do \
		echo "== $$d =="; \
		$(TF_LOCAL_ENV) terraform -chdir=$$d init -backend=false -input=false >/dev/null; \
		$(TF_LOCAL_ENV) terraform -chdir=$$d validate; \
	done
	tflint --init --config "$(CURDIR)/infrastructure/.tflint.hcl"
	tflint --recursive --config "$(CURDIR)/infrastructure/.tflint.hcl"

# The state bucket is chicken-and-egg: use local state for the first apply, then
# migrate that state into the bucket. The temporary move is restored on failure.
tf-bootstrap: ## Create the Terraform state bucket through the network root (one-time).
	@if curl -fsS -o /dev/null "$(MINISTACK_ENDPOINT)/rag-tfstate-local" 2>/dev/null; then \
		echo "state bucket rag-tfstate-local already exists; skipping bootstrap"; \
	else \
		set -e; \
		restore() { if [ -f network/backend.tf.bootstrap ]; then mv network/backend.tf.bootstrap network/backend.tf; fi; }; \
		trap restore EXIT; \
		mv network/backend.tf network/backend.tf.bootstrap; \
		$(TF_LOCAL_ENV) terraform -chdir=network init -input=false; \
		$(TF_LOCAL_ENV) terraform -chdir=network apply -target=module.state_bucket -auto-approve -input=false; \
		restore; \
		trap - EXIT; \
		$(TF_LOCAL_ENV) terraform -chdir=network init -migrate-state -force-copy -input=false; \
	fi

tf-network: ## Apply the network root (state bucket and VPC) through the local S3 backend.
	$(TF_LOCAL_ENV) terraform -chdir=network init -reconfigure -input=false
	$(TF_LOCAL_ENV) terraform -chdir=network apply -auto-approve -input=false

lambda-build: check-uv ## Build the Lambda artifact (local MiniStack musl/Python 3.13).
	@bash local/scripts/build_lambda.sh "$(UV)"

tf-plan: bootstrap lambda-build ## Plan the infrastructure root with local TF_VAR secrets.
	@set -a; . "$(ENV_FILE)"; set +a; \
		TF_VAR_keycloak_admin="$${KEYCLOAK_ADMIN:-admin}" \
		TF_VAR_keycloak_admin_password="$${KEYCLOAK_ADMIN_PASSWORD:?missing}" \
		$(TF_LOCAL_ENV) terraform -chdir=infrastructure init -reconfigure -input=false; \
		TF_VAR_keycloak_admin="$${KEYCLOAK_ADMIN:-admin}" \
		TF_VAR_keycloak_admin_password="$${KEYCLOAK_ADMIN_PASSWORD:?missing}" \
		$(TF_LOCAL_ENV) terraform -chdir=infrastructure plan -input=false

tf-apply: bootstrap lambda-build ## Apply the infrastructure root with local TF_VAR secrets.
	@set -a; . "$(ENV_FILE)"; set +a; \
		TF_VAR_keycloak_admin="$${KEYCLOAK_ADMIN:-admin}" \
		TF_VAR_keycloak_admin_password="$${KEYCLOAK_ADMIN_PASSWORD:?missing}" \
		$(TF_LOCAL_ENV) terraform -chdir=infrastructure init -reconfigure -input=false; \
		TF_VAR_keycloak_admin="$${KEYCLOAK_ADMIN:-admin}" \
		TF_VAR_keycloak_admin_password="$${KEYCLOAK_ADMIN_PASSWORD:?missing}" \
		$(TF_LOCAL_ENV) terraform -chdir=infrastructure apply -auto-approve -input=false

identity-check: ## Verify the Keycloak realm, users, clients, mappers, and token lifetimes.
	@bash local/scripts/check-identity.sh "$(ENV_FILE)"
