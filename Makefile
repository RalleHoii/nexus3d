.PHONY: setup dev dev-backend dev-web check check-backend check-web secrets

GITLEAKS_VERSION := 8.30.1

setup:
	cd backend && uv sync
	cd web && pnpm install --frozen-lockfile

dev:
	$(MAKE) -j2 dev-backend dev-web

dev-backend:
	cd backend && uv run uvicorn nexus3d.main:app --reload --host 127.0.0.1 --port 8000

dev-web:
	cd web && pnpm dev

check: check-backend check-web

check-backend:
	cd backend && uv run ruff format --check . && uv run ruff check . && uv run mypy && uv run lint-imports && uv run pytest

check-web:
	cd web && pnpm lint && pnpm typecheck && pnpm test && pnpm build

# Requires the gitleaks binary on PATH (version $(GITLEAKS_VERSION) in CI).
secrets:
	gitleaks git --config .gitleaks.toml --redact --verbose .
