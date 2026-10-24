.PHONY: eval-llm eval-proposals setup dev dev-backend dev-web check check-backend check-web check-agent check-api api-types e2e secrets

GITLEAKS_VERSION := 8.30.1

setup:
	cd backend && uv sync
	cd web && pnpm install --frozen-lockfile

dev:
	$(MAKE) -j2 dev-backend dev-web

dev-backend:
	cd backend && uv run uvicorn nexus3d.main:app --reload --host 127.0.0.1 --port 8000 --ws-max-size 4194304

dev-web:
	cd web && pnpm dev

check: check-backend check-web check-api check-agent

# The lock files must match their manifests: the image build installs them frozen.
check-backend:
	cd backend && uv lock --check && uv run ruff format --check . && uv run ruff check . && uv run mypy && uv run lint-imports && uv run pytest

check-web:
	cd web && pnpm install --frozen-lockfile --prefer-offline --ignore-scripts && pnpm lint && pnpm typecheck && pnpm test && pnpm build

check-agent:
	cd agent && test -z "$$(gofmt -l .)" && go vet ./... && go test -race ./...

# End-to-end tests in Chromium (starts its own backend and frontend).
e2e:
	cd web && pnpm e2e

# Golden-scenario evaluation with the configured AI provider (NEXUS3D_LLM_*).
# Calls the provider's API and costs money; ARGS="--rules-only" evaluates without AI.
eval-llm:
	cd backend && uv run python -m nexus3d.evaluation $(ARGS)

# Injection cases for inventory proposals (ADR 0024), with the configured AI provider;
# ARGS="--obedient" uses a scripted model that follows every injected instruction.
eval-proposals:
	cd backend && uv run python -m nexus3d.proposal_evaluation $(ARGS)

# Regenerate the OpenAPI document and the TypeScript types derived from it.
api-types:
	cd backend && uv run python -m nexus3d.openapi > openapi.json
	cd web && pnpm gen:api

# Fails if the committed contract or types are out of date.
check-api: api-types
	git diff --exit-code -- backend/openapi.json web/src/api/schema.ts

# Requires the gitleaks binary on PATH (version $(GITLEAKS_VERSION) in CI).
secrets:
	gitleaks git --config .gitleaks.toml --redact --verbose .
