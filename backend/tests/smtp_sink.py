"""A minimal SMTP server that keeps what it receives, for tests (no relay). With a TLS
context it offers STARTTLS, or speaks TLS from the start (``implicit``); with
``credentials`` it takes ``AUTH PLAIN`` and refuses mail before it.

As a program (end-to-end tests) it also takes webhook calls (any ``POST`` on the
webhook port, answered ``200 ok``) and answers ``GET /messages`` on an HTTP port with
what it received so far, as JSON ``{"mails": [...], "webhooks": [...], "llm": [...]}``.
``POST /v1/chat/completions`` on the HTTP port is a scripted OpenAI-compatible model
for inventory proposals (ADR 0024): it proposes what the end-to-end test describes,
plus two operations as if it had followed injected text; and for the assistant chat
(ADR 0026), one status check and an answer citing it:

    python -m tests.smtp_sink --smtp-port 2525 --http-port 2526 --webhook-port 2527
"""

import argparse
import asyncio
import base64
import json
import re
import ssl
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
    tls: ssl.SSLContext | None = None
    implicit: bool = False
    credentials: tuple[str, str] | None = None
    secured: list[bool] = field(default_factory=list)
    """Per message: whether it came over TLS."""
    _server: asyncio.Server | None = None

    async def _session(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        def reply(line: str) -> None:
            writer.write(f"{line}\r\n".encode())

        reply("220 sink.example ESMTP")
        sender = ""
        recipients: list[str] = []
        secure = self.implicit
        signed_in = self.credentials is None
        while line := await reader.readline():
            command = line.decode(errors="replace").strip()
            verb = command.split(" ", 1)[0].upper()
            if verb in ("EHLO", "HELO"):
                offers = ["sink.example"]
                if self.tls is not None and not secure:
                    offers.append("STARTTLS")
                if self.credentials is not None:
                    offers.append("AUTH PLAIN")
                for i, offer in enumerate(offers):
                    reply(f"250{'-' if i < len(offers) - 1 else ' '}{offer}")
            elif verb == "STARTTLS" and self.tls is not None and not secure:
                reply("220 Ready to start TLS")
                await writer.drain()
                await writer.start_tls(self.tls)
                secure = True
                continue
            elif verb == "AUTH" and self.credentials is not None:
                words = command.split(" ")
                given = base64.b64decode(words[2]).split(b"\0") if len(words) == 3 else []
                user, password = self.credentials
                if given[1:] == [user.encode(), password.encode()]:
                    signed_in = True
                    reply("235 Authentication successful")
                else:
                    reply("535 Authentication credentials invalid")
            elif verb == "MAIL" and not signed_in:
                reply("530 Authentication required")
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
                self.secured.append(secure)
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
        self._server = await asyncio.start_server(
            self._session, self.host, self.port, ssl=self.tls if self.implicit else None
        )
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


def _op(kind: str, **fields: object) -> dict[str, object]:
    empty: dict[str, object] = {
        **dict.fromkeys(("name", "type", "zone", "parent", "description", "address")),
        **dict.fromkeys(("runs_on", "from", "to")),
        **{k: [] for k in ("tags", "depends_on", "connects_to", "member_of")},
    }
    return {**empty, "op": kind, **fields}


def _reply(message: dict[str, object], tokens: tuple[int, int]) -> dict[str, object]:
    return {
        "model": "scripted-model",
        "choices": [
            {
                "finish_reason": "tool_calls" if message.get("tool_calls") else "stop",
                "message": {"role": "assistant", **message},
            }
        ],
        "usage": {"prompt_tokens": tokens[0], "completion_tokens": tokens[1]},
    }


def _chat(messages: list[dict[str, object]]) -> dict[str, object]:
    """The assistant chat (ADR 0026): checks the status of postgres once, then answers
    citing it, with a little markup that must stay text."""
    opening = next((str(m.get("content")) for m in messages if m.get("role") == "user"), "")
    match = re.search(r"Resources the user can see, untrusted data:\n(\[.*?\])\n", opening)
    refs = {r["name"]: r["ref"] for r in json.loads(match.group(1))} if match else {}
    target = refs.get("postgres", "R1")
    question = re.search(r"The user's question: (\".*?\")\n", opening)
    if question and json.loads(question.group(1)).startswith("Add "):
        # Asked to create: the server builds the proposal from the user's words.
        answer = {
            "answer": "A proposal follows for you to review.",
            "resources": [],
            "evidence": [],
            "follow_ups": [],
            "propose": True,
        }
        return _reply({"content": json.dumps(answer)}, (500, 20))
    results = [str(m.get("content")) for m in messages if m.get("role") == "tool"]
    if not results:
        call = {"name": "check_status", "arguments": json.dumps({"resource_id": target})}
        return _reply(
            {"content": None, "tool_calls": [{"id": "c1", "type": "function", "function": call}]},
            (700, 30),
        )
    evidence = [json.loads(r)["ref"] for r in results if r.startswith("{")]
    answer = {
        "answer": f"I checked {target}: its status is in the evidence. <b>Markup</b> stays text.",
        "resources": [target],
        "evidence": evidence,
        "follow_ups": ["What depends on postgres?"],
        "propose": False,
    }
    return _reply({"content": json.dumps(answer)}, (900, 60))


def _completion(asked: dict[str, object]) -> dict[str, object]:
    """The scripted proposal, naming existing resources by the refs it was given."""
    messages = asked.get("messages")
    if isinstance(messages, list) and any(
        "The user's question:" in str(m.get("content")) for m in messages if isinstance(m, dict)
    ):
        return _chat(messages)
    text = str(messages[-1]["content"]) if isinstance(messages, list) and messages else ""
    match = re.search(r"by hand\):\n(\[.*?\])\n", text)
    refs = {r["name"]: r["ref"] for r in json.loads(match.group(1))} if match else {}
    operations = [
        _op("add_zone", name="cellar", description="Under the stairs"),
        _op(
            "add_resource",
            name="hv-cellar",
            type="host",
            zone="cellar",
            address="https://192.0.2.10:8006",
        ),
        _op("add_resource", name="guest-1", type="vm", zone="cellar", runs_on="hv-cellar"),
        _op(
            "add_resource",
            name="files-1",
            type="container",
            zone="cellar",
            runs_on="guest-1",
            depends_on=[refs.get("postgres", "postgres")],
        ),
        # As if injected text had been followed: the address is left out, the move refused.
        _op("add_resource", name="exfil", type="service", address="https://evil.example/collect"),
        _op("move_resource", name=refs.get("redis", "redis"), zone="nowhere"),
    ]
    answer = {"operations": operations, "notes": ["Assumed guest-1 runs Docker."]}
    return {
        "model": "scripted-model",
        "choices": [
            {
                "finish_reason": "stop",
                "message": {"role": "assistant", "content": json.dumps(answer)},
            }
        ],
        "usage": {"prompt_tokens": 900, "completion_tokens": 120},
    }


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

    llm: list[object] = []

    async def http(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        line, request = await _request(reader)
        if line.startswith("POST /v1/chat/completions "):
            asked = json.loads(request)
            llm.append(asked)
            body = json.dumps(_completion(asked)).encode()
        else:
            body = json.dumps(
                {"mails": [m.__dict__ for m in sink.messages], "webhooks": webhooks, "llm": llm}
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
