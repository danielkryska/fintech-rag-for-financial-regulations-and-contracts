SHELL := /bin/bash
.DEFAULT_GOAL := help

ENV ?= local
COMPOSE_FILE ?= local/docker-compose.yml
ENV_FILE ?= local/.env.local
MINISTACK_ENDPOINT ?= http://localhost:4566

# Poetry is often absent from a fresh shell on Windows. Use PATH when available,
# then fall back to the Python user-scripts directory from the documented setup.
POETRY ?= $(shell command -v poetry 2>/dev/null | head -n 1)
ifeq ($(strip $(POETRY)),)
POETRY := $(firstword $(wildcard $(HOME)/.local/bin/poetry.exe) $(wildcard $(HOME)/.local/bin/poetry) $(wildcard $(HOME)/AppData/Roaming/Python/Python*/Scripts/poetry.exe) $(wildcard /c/Users/*/.local/bin/poetry.exe) $(wildcard /c/Users/*/AppData/Roaming/Python/Python*/Scripts/poetry.exe))
endif

COMPOSE ?= $(shell command -v docker-compose 2>/dev/null | head -n 1)
ifeq ($(strip $(COMPOSE)),)
COMPOSE := $(shell { command -v docker >/dev/null 2>&1 && echo "docker compose"; } || { command -v podman >/dev/null 2>&1 && echo "podman compose"; } || echo docker-compose)
endif

# The v1 environment is local; each Terraform root is an environment folder under
# network/ and infrastructure/, so a second environment is a new folder, not a fork.
TF_ENV ?= envs/$(ENV)
TF_ROOTS := network/$(TF_ENV) infrastructure/$(TF_ENV)
TF_LOCAL_ENV := AWS_ACCESS_KEY_ID=test AWS_SECRET_ACCESS_KEY=test AWS_REGION=eu-central-1 AWS_DEFAULT_REGION=eu-central-1 AWS_EC2_METADATA_DISABLED=true TF_IN_AUTOMATION=1

.PHONY: help bootstrap up down ps logs compose-check check-poetry contracts fixtures lint test smoke ner-check tf-check tf-bootstrap tf-network tf-plan tf-apply identity-check lambda-build drawings-png index-rebuild glossary-seed classifier-publish llm-secret

help: ## Show the available targets.
	@grep -hE '^[a-zA-Z0-9_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-16s %s\n", $$1, $$2}'

bootstrap: ## Create local/.env.local with generated local secrets.
	@bash local/scripts/bootstrap.sh "$(ENV_FILE)" "local/.env.example"
	@if [ -f ui/.env.example ] && [ ! -f ui/.env.local ]; then cp ui/.env.example ui/.env.local; echo "bootstrap: wrote ui/.env.local"; fi

up: bootstrap ## Start MiniStack, Keycloak, OpenSearch, Valkey, the edge service, and the observability stack.
	$(COMPOSE) --env-file $(ENV_FILE) -f $(COMPOSE_FILE) up -d
	@echo "MiniStack http://localhost:4566  Keycloak http://localhost:8080"
	@echo "OpenSearch http://localhost:9200  Valkey localhost:6379  Edge http://localhost:8081"
	@echo "Reranker http://localhost:8090  Jaeger http://localhost:16686  Grafana http://localhost:3000"

down: ## Stop the local stack (volumes are kept).
	$(COMPOSE) --env-file $(ENV_FILE) -f $(COMPOSE_FILE) down

ps: ## Show local stack status.
	$(COMPOSE) --env-file $(ENV_FILE) -f $(COMPOSE_FILE) ps

logs: ## Follow local stack logs.
	$(COMPOSE) --env-file $(ENV_FILE) -f $(COMPOSE_FILE) logs -f --tail=100

compose-check: bootstrap ## Validate the compose file without starting it.
	$(COMPOSE) --env-file $(ENV_FILE) -f $(COMPOSE_FILE) config -q

check-poetry:
	@test -n "$(POETRY)" || { echo "Poetry not found; install Poetry or run make POETRY=/path/to/poetry"; exit 1; }
	@test -x "$(POETRY)" || command -v "$(POETRY)" >/dev/null 2>&1 || { echo "Poetry not executable: $(POETRY)"; exit 1; }

contracts: check-poetry ## Regenerate contract DTOs and the TypeScript types.
	cd backend && "$(POETRY)" run python -m rag.contracts.codegen

fixtures: check-poetry ## Regenerate the synthetic manual-upload fixtures.
	cd backend && "$(POETRY)" run python scripts/fixtures/generate_all.py

lint: check-poetry ## Run backend and UI lint and type checks.
	cd backend && "$(POETRY)" run ruff check .
	cd backend && "$(POETRY)" run ruff format --check .
	cd backend && "$(POETRY)" run mypy src
	@if [ -f ui/package.json ]; then cd ui && npm run lint; else echo "ui/package.json not present yet; skipping UI lint"; fi
	@if [ -f ui/package.json ]; then cd ui && npm run typecheck; else echo "ui/package.json not present yet; skipping UI typecheck"; fi

test: check-poetry ## Run backend unit tests (integration and UI excluded unless present).
	cd backend && "$(POETRY)" run pytest -m "not integration"
	@if [ -f ui/package.json ]; then cd ui && npm test -- --run; else echo "ui/package.json not present yet; skipping UI tests"; fi

smoke: check-poetry ## Run the fast smoke subset of the integration tests.
	cd backend && "$(POETRY)" run pytest -m smoke -q -rs

ner-check: ## Lint and test the local NER service in its own virtualenv.
	@if [ ! -x local/ner-service/.venv/Scripts/python.exe ] && [ ! -x local/ner-service/.venv/bin/python ]; then \
		echo "creating local/ner-service/.venv"; \
		python -m venv local/ner-service/.venv; \
		if [ -x local/ner-service/.venv/Scripts/python.exe ]; then NER_PY=local/ner-service/.venv/Scripts/python.exe; else NER_PY=local/ner-service/.venv/bin/python; fi; \
		"$$NER_PY" -m pip install --quiet --upgrade pip; \
		"$$NER_PY" -m pip install --quiet -r local/ner-service/requirements-dev.txt; \
	fi
	@cd local/ner-service && { if [ -x .venv/Scripts/python.exe ]; then NER_PY=.venv/Scripts/python.exe; else NER_PY=.venv/bin/python; fi; \
		"$$NER_PY" -m ruff check . && "$$NER_PY" -m ruff format --check . && "$$NER_PY" -m mypy app.py && "$$NER_PY" -m pytest -q; }

drawings-png: ## Re-export every architecture drawing to PNG within the draw.io canvas limit.
	./scripts/export-drawings.sh

index-rebuild: bootstrap ## Rebuild the chunks index into a new physical version (NEW_VERSION=n).
	@set -e; set -a; . "$(ENV_FILE)"; set +a; \
		cd backend && \
		AWS_ACCESS_KEY_ID=test AWS_SECRET_ACCESS_KEY=test \
		AWS_REGION=eu-central-1 AWS_DEFAULT_REGION=eu-central-1 \
		AWS_EC2_METADATA_DISABLED=true \
		CHUNKS_TABLE="$${CHUNKS_TABLE:-rag-chunks-local}" \
		$(POETRY) run python -m rag.index_writer.rebuild \
			--new-version "$(NEW_VERSION)" \
			$(if $(EMBEDDING_MODEL),--embedding-model "$(EMBEDDING_MODEL)")

glossary-seed: bootstrap check-poetry ## Seed the static glossary table from the committed fixture.
	@set -e; set -a; . "$(ENV_FILE)"; set +a; \
		cd backend && \
		AWS_ACCESS_KEY_ID=test AWS_SECRET_ACCESS_KEY=test \
		AWS_REGION=eu-central-1 AWS_DEFAULT_REGION=eu-central-1 \
		AWS_EC2_METADATA_DISABLED=true \
		GLOSSARY_TABLE="$${GLOSSARY_TABLE:-rag-glossary-local}" \
		GLOSSARY_VERSION="$${GLOSSARY_VERSION:-1}" \
		$(POETRY) run python scripts/seed_glossary.py

classifier-publish: bootstrap check-poetry ## Publish the classifier fixtures to the local model store.
	@set -e; set -a; . "$(ENV_FILE)"; set +a; \
		cd backend && \
		AWS_ACCESS_KEY_ID=test AWS_SECRET_ACCESS_KEY=test \
		AWS_REGION=eu-central-1 AWS_DEFAULT_REGION=eu-central-1 \
		AWS_EC2_METADATA_DISABLED=true \
		AWS_ENDPOINT_URL="$${AWS_ENDPOINT_URL:-http://localhost:4566}" \
		$(POETRY) run python scripts/publish_models.py \
			--source-dir tests/fixtures/classifier_models \
			--bucket "$${CLASSIFIER_MODEL_BUCKET:-rag-classifier-models-local}" \
			--version "$${CLASSIFIER_MODEL_VERSION:-1}"

llm-secret: bootstrap check-poetry ## Write the local LLM API key into the MiniStack secret.
	@set -e; set -a; . "$(ENV_FILE)"; set +a; \
		cd backend && \
		AWS_ACCESS_KEY_ID=test AWS_SECRET_ACCESS_KEY=test \
		AWS_REGION=eu-central-1 AWS_DEFAULT_REGION=eu-central-1 \
		AWS_EC2_METADATA_DISABLED=true \
		AWS_ENDPOINT_URL="$${AWS_ENDPOINT_URL:-http://localhost:4566}" \
		$(POETRY) run python ../local/scripts/seed_llm_secret.py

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
		restore() { if [ -f network/$(TF_ENV)/backend.tf.bootstrap ]; then mv network/$(TF_ENV)/backend.tf.bootstrap network/$(TF_ENV)/backend.tf; fi; }; \
		trap restore EXIT; \
		mv network/$(TF_ENV)/backend.tf network/$(TF_ENV)/backend.tf.bootstrap; \
		$(TF_LOCAL_ENV) terraform -chdir=network/$(TF_ENV) init -input=false; \
		$(TF_LOCAL_ENV) terraform -chdir=network/$(TF_ENV) apply -target=module.state_bucket -auto-approve -input=false; \
		restore; \
		trap - EXIT; \
		$(TF_LOCAL_ENV) terraform -chdir=network/$(TF_ENV) init -migrate-state -force-copy -input=false; \
	fi

tf-network: ## Apply the network root (state bucket and VPC) through the local S3 backend.
	$(TF_LOCAL_ENV) terraform -chdir=network/$(TF_ENV) init -reconfigure -input=false
	$(TF_LOCAL_ENV) terraform -chdir=network/$(TF_ENV) apply -auto-approve -input=false

lambda-build: check-poetry ## Stage the Lambda dependency layer; Terraform packs the zips.
	@bash local/scripts/stage_lambda_deps.sh "$(POETRY)"

tf-plan: bootstrap lambda-build ## Plan the infrastructure root with local TF_VAR secrets.
	@set -a; . "$(ENV_FILE)"; set +a; \
		TF_VAR_keycloak_admin="$${KEYCLOAK_ADMIN:-admin}" \
		TF_VAR_keycloak_admin_password="$${KEYCLOAK_ADMIN_PASSWORD:?missing}" \
		TF_VAR_ingest_client_secret="$${RAG_INGEST_CLIENT_SECRET:?missing}" \
		TF_VAR_bff_client_secret="$${RAG_BFF_CLIENT_SECRET:?missing}" \
		TF_VAR_pii_hydration_client_secret="$${RAG_PII_HYDRATION_CLIENT_SECRET:?missing}" \
		TF_VAR_query_prep_client_secret="$${RAG_QUERY_PREP_CLIENT_SECRET:?missing}" \
		TF_VAR_retrieve_client_secret="$${RAG_RETRIEVE_CLIENT_SECRET:?missing}" \
		TF_VAR_context_builder_client_secret="$${RAG_CONTEXT_BUILDER_CLIENT_SECRET:?missing}" \
		TF_VAR_answer_client_secret="$${RAG_ANSWER_CLIENT_SECRET:?missing}" \
		TF_VAR_valkey_password="$${VALKEY_PASSWORD:?missing}" \
		$(TF_LOCAL_ENV) terraform -chdir=infrastructure/$(TF_ENV) init -reconfigure -input=false; \
		TF_VAR_keycloak_admin="$${KEYCLOAK_ADMIN:-admin}" \
		TF_VAR_keycloak_admin_password="$${KEYCLOAK_ADMIN_PASSWORD:?missing}" \
		TF_VAR_ingest_client_secret="$${RAG_INGEST_CLIENT_SECRET:?missing}" \
		TF_VAR_bff_client_secret="$${RAG_BFF_CLIENT_SECRET:?missing}" \
		TF_VAR_pii_hydration_client_secret="$${RAG_PII_HYDRATION_CLIENT_SECRET:?missing}" \
		TF_VAR_query_prep_client_secret="$${RAG_QUERY_PREP_CLIENT_SECRET:?missing}" \
		TF_VAR_retrieve_client_secret="$${RAG_RETRIEVE_CLIENT_SECRET:?missing}" \
		TF_VAR_context_builder_client_secret="$${RAG_CONTEXT_BUILDER_CLIENT_SECRET:?missing}" \
		TF_VAR_answer_client_secret="$${RAG_ANSWER_CLIENT_SECRET:?missing}" \
		TF_VAR_valkey_password="$${VALKEY_PASSWORD:?missing}" \
		$(TF_LOCAL_ENV) terraform -chdir=infrastructure/$(TF_ENV) plan -input=false

tf-apply: bootstrap lambda-build ## Apply the infrastructure root with local TF_VAR secrets.
	@set -a; . "$(ENV_FILE)"; set +a; \
		TF_VAR_keycloak_admin="$${KEYCLOAK_ADMIN:-admin}" \
		TF_VAR_keycloak_admin_password="$${KEYCLOAK_ADMIN_PASSWORD:?missing}" \
		TF_VAR_ingest_client_secret="$${RAG_INGEST_CLIENT_SECRET:?missing}" \
		TF_VAR_bff_client_secret="$${RAG_BFF_CLIENT_SECRET:?missing}" \
		TF_VAR_pii_hydration_client_secret="$${RAG_PII_HYDRATION_CLIENT_SECRET:?missing}" \
		TF_VAR_query_prep_client_secret="$${RAG_QUERY_PREP_CLIENT_SECRET:?missing}" \
		TF_VAR_retrieve_client_secret="$${RAG_RETRIEVE_CLIENT_SECRET:?missing}" \
		TF_VAR_context_builder_client_secret="$${RAG_CONTEXT_BUILDER_CLIENT_SECRET:?missing}" \
		TF_VAR_answer_client_secret="$${RAG_ANSWER_CLIENT_SECRET:?missing}" \
		TF_VAR_valkey_password="$${VALKEY_PASSWORD:?missing}" \
		$(TF_LOCAL_ENV) terraform -chdir=infrastructure/$(TF_ENV) init -reconfigure -input=false; \
		TF_VAR_keycloak_admin="$${KEYCLOAK_ADMIN:-admin}" \
		TF_VAR_keycloak_admin_password="$${KEYCLOAK_ADMIN_PASSWORD:?missing}" \
		TF_VAR_ingest_client_secret="$${RAG_INGEST_CLIENT_SECRET:?missing}" \
		TF_VAR_bff_client_secret="$${RAG_BFF_CLIENT_SECRET:?missing}" \
		TF_VAR_pii_hydration_client_secret="$${RAG_PII_HYDRATION_CLIENT_SECRET:?missing}" \
		TF_VAR_query_prep_client_secret="$${RAG_QUERY_PREP_CLIENT_SECRET:?missing}" \
		TF_VAR_retrieve_client_secret="$${RAG_RETRIEVE_CLIENT_SECRET:?missing}" \
		TF_VAR_context_builder_client_secret="$${RAG_CONTEXT_BUILDER_CLIENT_SECRET:?missing}" \
		TF_VAR_answer_client_secret="$${RAG_ANSWER_CLIENT_SECRET:?missing}" \
		TF_VAR_valkey_password="$${VALKEY_PASSWORD:?missing}" \
		$(TF_LOCAL_ENV) terraform -chdir=infrastructure/$(TF_ENV) apply -auto-approve -input=false

identity-check: ## Verify the Keycloak realm, users, clients, mappers, and token lifetimes.
	@bash local/scripts/check-identity.sh "$(ENV_FILE)"
