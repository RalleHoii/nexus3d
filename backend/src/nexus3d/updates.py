"""Whether a newer release exists (ADR 0032). Opt-in: once a day, one GET of a fixed
address at GitHub, without anything about this installation (no version, no id, no
cookie); the answer is untrusted and only a version number and a link of the expected
form are taken from it."""

import asyncio
import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

import httpx2 as httpx

from nexus3d import __version__
from nexus3d.db import SessionFactory
from nexus3d.domain.clock import Clock
from nexus3d.preferences import store

log = logging.getLogger(__name__)

LATEST = "https://api.github.com/repos/RalleHoii/nexus3d/releases/latest"
RELEASES = "https://github.com/RalleHoii/nexus3d/releases/"
EVERY = timedelta(days=1)
WAKE_SECONDS = 3600.0
TIMEOUT_SECONDS = 10.0
MAX_BYTES = 256 * 1024
_VERSION = re.compile(r"^v?(\d{1,4})\.(\d{1,4})\.(\d{1,4})$")
_LOCAL = re.compile(r"^(\d{1,4})\.(\d{1,4})\.(\d{1,4})(?:\.dev\d+|(?:a|b|rc)\d+)?$")


def parse(tag: str) -> tuple[int, int, int] | None:
    match = _VERSION.fullmatch(tag)
    return (int(match[1]), int(match[2]), int(match[3])) if match else None


def newer(latest: str, current: str = __version__) -> bool:
    """A release ``latest`` (``v1.2.3``) is newer than this version; a pre-release of
    the same number (``0.1.0.dev0``) counts as older than its release."""
    released = parse(latest)
    local = _LOCAL.fullmatch(current)
    if released is None or local is None:
        return False
    mine = (int(local[1]), int(local[2]), int(local[3]))
    pre = local[0] != f"{mine[0]}.{mine[1]}.{mine[2]}"
    return released > mine or (released == mine and pre)


@dataclass(frozen=True, slots=True)
class Release:
    version: str
    url: str


def read_release(body: object) -> Release | None:
    """The version and the release page from GitHub's answer, or None."""
    if not isinstance(body, dict):
        return None
    tag, url = body.get("tag_name"), body.get("html_url")
    if not isinstance(tag, str) or parse(tag) is None:
        return None
    if body.get("draft") or body.get("prerelease"):
        return None
    if not isinstance(url, str) or not url.startswith(RELEASES) or len(url) > 300:
        url = RELEASES  # never a link the answer chose
    if any(ord(c) <= 0x20 or ord(c) >= 0x7F for c in url):
        url = RELEASES
    return Release(version=tag.removeprefix("v"), url=url)


@dataclass(slots=True)
class UpdateStatus:
    checked_at: datetime | None = None
    latest: Release | None = None
    failed: bool = False


class UpdateChecker:
    def __init__(
        self,
        factory: SessionFactory,
        clock: Clock,
        *,
        pinned: bool | None = None,
        http: Callable[[], httpx.AsyncClient] | None = None,
    ) -> None:
        """``pinned``: set by the operator (``NEXUS3D_UPDATE_CHECK``); None: the
        console's switch decides."""
        self._factory = factory
        self._clock = clock
        self.pinned = pinned
        self._http = http or (
            lambda: httpx.AsyncClient(
                timeout=TIMEOUT_SECONDS, follow_redirects=False, trust_env=True
            )
        )
        self.status = UpdateStatus()

    def enabled(self) -> bool:
        if self.pinned is not None:
            return self.pinned
        with self._factory() as session:
            return store.load(session).update_check

    async def check(self) -> UpdateStatus:
        """Ask once; keeps the last known release when asking fails."""
        now = self._clock.now()
        try:
            async with (
                self._http() as http,
                http.stream(
                    "GET",
                    LATEST,
                    headers={"Accept": "application/vnd.github+json", "User-Agent": "Nexus3d"},
                ) as response,
            ):
                if response.status_code == 404:  # no release yet
                    self.status = UpdateStatus(checked_at=now, latest=None)
                    return self.status
                response.raise_for_status()
                data = b""
                async for chunk in response.aiter_bytes():
                    data += chunk
                    if len(data) > MAX_BYTES:
                        raise ValueError("answer too large")
            release = read_release(json.loads(data))
            self.status = UpdateStatus(checked_at=now, latest=release)
        except (httpx.HTTPError, ValueError, RecursionError):
            log.warning("could not ask for a newer release")
            self.status = UpdateStatus(checked_at=now, latest=self.status.latest, failed=True)
        return self.status

    async def run_forever(self) -> None:
        while True:
            try:
                due = self.status.checked_at is None or (
                    self._clock.now() - self.status.checked_at >= EVERY
                )
                if due and await asyncio.to_thread(self.enabled):
                    await self.check()
            except Exception:
                log.exception("the update check failed")
            await asyncio.sleep(WAKE_SECONDS)
