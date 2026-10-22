"""A minimal SMTP server that keeps what it receives, for tests (no TLS, no relay).

As a program (end-to-end tests) it also takes webhook calls (any ``POST`` on the
webhook port, answered ``200 ok``) and answers ``GET /messages`` on an HTTP port with
what it received so far, as JSON ``{"mails": [...], "webhooks": [...]}``:

    python -m tests.smtp_sink --smtp-port 2525 --http-port 2526 --webhook-port 2527
"""

import argparse
import asyncio
import json
import threading
from dataclasses import dataclass, field
from email import message_from_bytes, policy


@dataclass
class Received:
    sender: str
    recipients: list[str]
    subject: str
    body: str


@dataclass
class SmtpSink:
    host: str = "127.0.0.1"
    port: int = 0
    messages: list[Received] = field(default_factory=list)
    _server: asyncio.Server | None = None

    async def _session(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        def reply(line: str) -> None:
            writer.write(f"{line}\r\n".encode())

        reply("220 sink.example ESMTP")
        sender = ""
        recipients: list[str] = []
        while line := await reader.readline():
            command = line.decode(errors="replace").strip()
            verb = command.split(" ", 1)[0].upper()
            if verb in ("EHLO", "HELO"):
                reply("250 sink.example")
            elif verb == "MAIL":
                sender, recipients = command.split(":", 1)[1].strip(" <>"), []
                reply("250 OK")
            elif verb == "RCPT":
                recipients.append(command.split(":", 1)[1].strip(" <>"))
                reply("250 OK")
            elif verb == "DATA":
                reply("354 End data with <CR><LF>.<CR><LF>")
                await writer.drain()
                data = bytearray()
                while (chunk := await reader.readline()) not in (b".\r\n", b""):
                    data += chunk[1:] if chunk.startswith(b"..") else chunk
                mail = message_from_bytes(bytes(data), policy=policy.default)
                body = mail.get_body(("plain",))
                self.messages.append(
                    Received(
                        sender=sender,
                        recipients=recipients,
                        subject=str(mail["Subject"]),
                        body=body.get_content() if body else "",
                    )
                )
                reply("250 OK")
            elif verb == "QUIT":
                reply("221 Bye")
                await writer.drain()
                break
            else:
                reply("502 Not implemented")
            await writer.drain()
        writer.close()

    async def start(self) -> None:
        self._server = await asyncio.start_server(self._session, self.host, self.port)
        self.port = self._server.sockets[0].getsockname()[1]

    def run_in_thread(self) -> "SmtpSink":
        """Start on a background event loop; returns once it listens."""
        ready = threading.Event()

        def run() -> None:
            loop = asyncio.new_event_loop()
            loop.run_until_complete(self.start())
            ready.set()
            loop.run_forever()

        threading.Thread(target=run, daemon=True).start()
        ready.wait(5)
        return self


async def _request(reader: asyncio.StreamReader) -> tuple[str, bytes]:
    head = (await reader.readuntil(b"\r\n\r\n")).decode(errors="replace")
    length = 0
    for line in head.split("\r\n")[1:]:
        name, _, value = line.partition(":")
        if name.strip().lower() == "content-length":
            length = int(value.strip())
    body = await reader.readexactly(length) if length else b""
    return head.split("\r\n", 1)[0], body


async def _serve(smtp_port: int, http_port: int, webhook_port: int) -> None:
    sink = SmtpSink(port=smtp_port)
    await sink.start()
    webhooks: list[object] = []

    async def hook(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        _, body = await _request(reader)
        webhooks.append(json.loads(body or b"null"))
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok")
        await writer.drain()
        writer.close()

    async def http(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await _request(reader)
        body = json.dumps(
            {"mails": [m.__dict__ for m in sink.messages], "webhooks": webhooks}
        ).encode()
        head = (
            "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
            f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n"
        )
        writer.write(head.encode() + body)
        await writer.drain()
        writer.close()

    hooks = await asyncio.start_server(hook, "127.0.0.1", webhook_port)
    server = await asyncio.start_server(http, "127.0.0.1", http_port)
    async with server, hooks:
        await server.serve_forever()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--smtp-port", type=int, required=True)
    parser.add_argument("--http-port", type=int, required=True)
    parser.add_argument("--webhook-port", type=int, required=True)
    args = parser.parse_args()
    asyncio.run(_serve(args.smtp_port, args.http_port, args.webhook_port))
