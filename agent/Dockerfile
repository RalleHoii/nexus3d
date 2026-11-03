# Nexus3d agent (ADR 0025): one static binary on distroless, non-root.
# Build: docker build -t nexus3d-agent agent/
# Built on the build machine's platform and cross-compiled (no emulation): amd64, arm64
# and armv7 from one runner.
FROM --platform=$BUILDPLATFORM golang:1.24-bookworm AS build
WORKDIR /src
COPY go.mod go.sum ./
RUN go mod download
COPY . .
ARG VERSION=dev
ARG TARGETOS
ARG TARGETARCH
ARG TARGETVARIANT
RUN CGO_ENABLED=0 GOOS=$TARGETOS GOARCH=$TARGETARCH GOARM=${TARGETVARIANT#v} \
    go build -trimpath -buildvcs=false -ldflags "-s -w -X main.version=${VERSION}" \
    -o /out/nexus3d-agent ./cmd/nexus3d-agent

FROM gcr.io/distroless/static-debian12:nonroot
COPY --from=build /out/nexus3d-agent /nexus3d-agent
# The key pair lives here; mount a volume so it survives updates.
VOLUME ["/data"]
ENV NEXUS3D_AGENT_DATA=/data
USER nonroot:nonroot
ENTRYPOINT ["/nexus3d-agent"]
