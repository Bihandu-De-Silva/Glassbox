.DEFAULT_GOAL := help
.PHONY: help setup check lint test security format demo data train audit up

# Advisories without a fixed release, reviewed on 2026-12-27. Spec section 15.2 blocks a merge
# only when a fix exists. Remove an entry as soon as one does.
#   CVE-2026-92786   lightgbm: memory corruption from a crafted model file. We load only
#                    bundles we built, after checking their hashes (ADR-002).
#   CVE-2026-137940  pillow: crash in ImageMath, which we do not use.
UNFIXED := CVE-2026-92786 CVE-2026-137940

help: ## Show the available commands
	@awk 'BEGIN {FS = ":.*## "} /^[a-z-]+:.*## / {printf "  make %-10s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

setup: ## Install everything and enable the Git hooks
	uv sync --locked
	uv run pre-commit install

check: lint test security ## Run everything CI checks

lint: ## Hooks, formatting, types and module boundaries
	uv run pre-commit run --all-files
	uv run mypy
	uv run lint-imports

test: ## Tests with coverage
	uv run pytest --cov

security: ## Secrets in the history and known vulnerabilities
	uv run pre-commit run gitleaks-history --hook-stage manual --all-files
	uv export --quiet --locked --all-groups --no-emit-project --output-file .cache/requirements.txt
	uv run pip-audit --disable-pip --require-hashes --requirement .cache/requirements.txt $(addprefix --ignore-vuln ,$(UNFIXED))

format: ## Fix formatting and simple lint errors
	uv run ruff check --fix
	uv run ruff format

# Which source of configs/data.yaml `make data` and `make train` read
SOURCE ?= real

# Commands from section 16.3 of the spec. Each works from its milestone on.
demo: ## (M1) Synthetic data, small model, API and UI
	uv run glassbox demo

data: ## (M2) Validate, clean and split the real data; SOURCE=synthetic for invented data
	uv run glassbox data prepare --source $(SOURCE)

train: ## (M3) Tune, train, calibrate, evaluate and log; SOURCE=synthetic for invented data
	uv run glassbox model train --source $(SOURCE)

audit: ## (M5) Fairness report of MODEL, a promoted bundle or the run of a refused model
	uv run glassbox model report $(MODEL)

up: ## (M8) Run with Docker Compose
	@echo "make up arrives with milestone M8."; exit 1
