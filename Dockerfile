# syntax=docker/dockerfile:1
# Nexus3d container image: the API and the built web console in one process.
#
# Behind a TLS-inspecting proxy, pass its CA for the build only (not stored in the image):
#   docker buildx build --secret id=ca_bundle,src=/path/to/ca.pem -t nexus3d:local .

FROM node:22-slim AS web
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

FROM python:3.13-slim AS app
RUN --mount=type=secret,id=ca_bundle,required=false \
    if [ -f /run/secrets/ca_bundle ]; then export PIP_CERT=/run/secrets/ca_bundle; fi \
    && pip install --no-cache-dir uv==0.11.32 \
    && useradd --system --uid 10001 --home-dir /nonexistent --shell /usr/sbin/nologin nexus3d \
    && mkdir /data && chown nexus3d /data
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/app/.venv
COPY backend/pyproject.toml backend/uv.lock ./
RUN --mount=type=secret,id=ca_bundle,required=false \
    if [ -f /run/secrets/ca_bundle ]; then export SSL_CERT_FILE=/run/secrets/ca_bundle; fi \
    && uv sync --locked --no-dev --no-install-project
COPY backend/ ./
RUN --mount=type=secret,id=ca_bundle,required=false \
    if [ -f /run/secrets/ca_bundle ]; then export SSL_CERT_FILE=/run/secrets/ca_bundle; fi \
    && uv sync --locked --no-dev --no-editable && rm -rf /root/.cache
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
