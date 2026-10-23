"""The Docker API on a Unix socket, as far as the agent may read it, for tests: one
container (nextcloud) whose state a test can change; every request is recorded.

As a program (end-to-end tests):

    python -m tests.fake_docker --socket /tmp/docker.sock
"""

import argparse
import json
import socketserver
import threading
from http.server import BaseHTTPRequestHandler
from typing import Any


class FakeDocker(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    """The Docker API on a Unix socket, as far as the agent may read it."""

    daemon_threads = True

    def __init__(self, path: str) -> None:
        self.requests: list[str] = []
        self.state = "running"
        self.changed = threading.Event()
        super().__init__(path, _DockerHandler)


class _DockerHandler(BaseHTTPRequestHandler):
    server: FakeDocker

    def address_string(self) -> str:
        return "docker"

    def log_message(self, format: str, *args: Any) -> None:
        pass

    def _json(self, body: Any) -> None:
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        if self.path.startswith("/v1.41/events"):
            self.send_response(200)
            self.end_headers()
            while True:
                self.server.changed.wait()
                self.server.changed.clear()
                self.wfile.write(b'{"status":"die"}\n')
                self.wfile.flush()
        self.server.requests.append(f"GET {self.path}")
        if self.path == "/v1.41/_ping":
            self._json("OK")
        elif self.path == "/v1.41/info":
            self._json({"Name": "pve-01", "ServerVersion": "29.0.0"})
        elif self.path == "/v1.41/containers/json?all=1":
            status = "Up 1 hour" if self.server.state == "running" else "Exited (1) 1 second ago"
            self._json(
                [
                    {
                        "Id": "a" * 64,
                        "Names": ["/nextcloud"],
                        "State": self.server.state,
                        "Status": status,
                    }
                ]
            )
        elif self.path == "/v1.41/networks":
            self._json([{"Name": "bridge"}])
        else:
            self.send_response(404)
            self.end_headers()

    def _refuse(self) -> None:
        self.server.requests.append(f"{self.command} {self.path}")
        self.send_response(405)
        self.end_headers()

    do_POST = do_PUT = do_DELETE = do_HEAD = _refuse


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--socket", required=True)
    args = parser.parse_args()
    FakeDocker(args.socket).serve_forever()
