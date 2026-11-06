#!/bin/sh
# The agent gateway passes only the agents' path, only from the listed addresses
# (CI job "gateways"; needs Docker, curl and Python). Run from the repository root.
set -eu
python3 -m http.server 18000 --bind 127.0.0.1 >/dev/null 2>&1 &  # stands for Nexus3d
upstream=$!
trap 'kill $upstream; docker rm -f gw >/dev/null 2>&1 || true' EXIT
start() {
  docker rm -f gw >/dev/null 2>&1 || true
  docker run -d --name gw --network host --read-only --tmpfs /tmp --tmpfs /data --tmpfs /config \
    --cap-drop ALL --cap-add NET_BIND_SERVICE --security-opt no-new-privileges:true \
    -e GATEWAY_NAME=http://127.0.0.1:18081 -e AGENT_IPS="$1" -e NEXUS3D_UPSTREAM=127.0.0.1:18000 \
    -v "$PWD/deploy/agent-gateway/Caddyfile:/etc/caddy/Caddyfile:ro" caddy:2.11.6 >/dev/null
  for _ in $(seq 1 40); do
    if docker logs gw 2>&1 | grep -q 'serving initial configuration'; then return; fi
    sleep 0.5
  done
  docker logs gw; exit 1
}
code() { curl -s -o /dev/null -w '%{http_code}' "$@" || true; }
start "198.51.100.1/32 127.0.0.1/32"
test "$(code http://127.0.0.1:18081/api/v1/agents/connect)" = 404   # reached the upstream
test "$(code http://127.0.0.1:18081/)" = 000                         # dropped
test "$(code http://127.0.0.1:18081/api/v1/health)" = 000
test "$(code http://127.0.0.1:18081/api/v1/agents/connect/x)" = 000
test "$(code -X POST http://127.0.0.1:18081/api/v1/agents/connect)" = 000
! curl -sI http://127.0.0.1:18081/api/v1/agents/connect | grep -i '^server:'
start "198.51.100.1/32"
test "$(code http://127.0.0.1:18081/api/v1/agents/connect)" = 000    # not from the list
echo "gateway ok"
