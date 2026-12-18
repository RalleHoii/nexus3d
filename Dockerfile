# syntax=docker/dockerfile:1
# Nexus3d container image: the API and the built web console in one process.
#
# Behind a TLS-inspecting proxy, pass its CA for the build only (not stored in the image):
#   docker buildx build --secret id=ca_bundle,src=/path/to/ca.pem -t nexus3d:local .

FROM --platform=$BUILDPLATFORM node:25-slim AS web
WORKDIR /src/web
RUN corepack enable
COPY web/package.json web/pnpm-lock.yaml ./
RUN --mount=type=secret,id=ca_bundle,required=false \
    if [ -f /run/secrets/ca_bundle ]; then export NODE_EXTRA_CA_CERTS=/run/secrets/ca_bundle; fi \
    && pnpm install --frozen-lockfile
COPY web/ ./
# Shown in the console (Account) so one can tell which version runs.
ARG SOURCE_COMMIT=""
RUN SOURCE_COMMIT="$SOURCE_COMMIT" pnpm build

# Builds the virtual environment; uv and pip stay in this stage.
FROM python:3.13-slim AS backend
RUN --mount=type=secret,id=ca_bundle,required=false \
    if [ -f /run/secrets/ca_bundle ]; then export PIP_CERT=/run/secrets/ca_bundle; fi \
    && pip install --no-cache-dir uv==0.11.32
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/app/.venv UV_PYTHON_DOWNLOADS=never
COPY backend/pyproject.toml backend/uv.lock ./
RUN --mount=type=secret,id=ca_bundle,required=false \
    if [ -f /run/secrets/ca_bundle ]; then export SSL_CERT_FILE=/run/secrets/ca_bundle; fi \
    && uv sync --locked --no-dev --no-install-project
COPY backend/ ./
RUN --mount=type=secret,id=ca_bundle,required=false \
    if [ -f /run/secrets/ca_bundle ]; then export SSL_CERT_FILE=/run/secrets/ca_bundle; fi \
    && uv sync --locked --no-dev --no-editable

# What runs: Python, the environment and the console; no package manager, no pip, no
# uv, no bash (finding 6 of the test of 2026-11-05). The same base as the build stage,
# so the environment's interpreter path is the same.
FROM python:3.13-slim AS app
RUN useradd --system --uid 10001 --home-dir /nonexistent --shell /usr/sbin/nologin nexus3d \
    && mkdir /data && chown nexus3d /data \
    && python -m pip uninstall --yes --quiet pip \
    && rm -rf /usr/local/lib/python3.13/ensurepip /usr/local/bin/pip* /usr/local/bin/idle* \
    && dpkg --purge --force-remove-essential --force-depends apt bash > /dev/null \
    && rm -rf /var/lib/apt /var/cache/apt /etc/apt /var/log/apt /usr/share/doc \
              /usr/bin/dpkg* /usr/bin/apt* /var/lib/dpkg
WORKDIR /app
COPY --from=backend /app/.venv /app/.venv
COPY --from=web /src/web/dist /app/web

USER 10001
ENV PATH=/app/.venv/bin:$PATH \
    NEXUS3D_HOST=0.0.0.0 \
    NEXUS3D_PORT=8000 \
    NEXUS3D_DATABASE_URL=sqlite:////data/nexus3d.db \
    NEXUS3D_WEB_DIR=/app/web
VOLUME ["/data"]
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=2)"]
CMD ["nexus3d"]
