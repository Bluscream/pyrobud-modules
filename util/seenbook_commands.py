"""Lookup commands from the seenbook server: the command stream and the local guards.

Platform-neutral. The server asks connected clients to look an account up again when someone
opens that person's page; the answer is an ordinary event batch, not a reply.
"""

from __future__ import annotations

import asyncio
import json
from typing import TYPE_CHECKING, Any, Final

import aiohttp
from yarl import URL

from .seenbook import Settings

if TYPE_CHECKING:
    import logging
    from collections.abc import Callable

Command = dict[str, Any]

STREAM_IDLE: Final = 90.0
BASE_RECONNECT: Final = 5.0
MAX_RECONNECT: Final = 300.0
GUARD_MS: Final = 600_000
MAX_IDS: Final = 10_000
HTTP_OK: Final = 200
STREAM_TIMEOUT: Final = aiohttp.ClientTimeout(total=None, sock_connect=30)


class SseParser:
    """Turns Server-Sent Events lines into (event, data) pairs, one at each blank line."""

    def __init__(self) -> None:
        self.event = ""
        self.data: list[str] = []

    def feed(self, line: str) -> tuple[str, str] | None:
        """Take one line; return the finished event when the line ends one."""
        line = line.rstrip("\r\n")
        if not line:
            if not self.event and not self.data:
                return None
            done = (self.event or "message", "\n".join(self.data))
            self.event, self.data = "", []
            return done
        if line.startswith(":"):
            return None
        name, _, value = line.partition(":")
        value = value.removeprefix(" ")
        if name == "event":
            self.event = value
        elif name == "data":
            self.data.append(value)
        return None


class LookupGate:
    """Admits lookup_account commands for one platform, each command once, each account once per guard."""

    def __init__(
        self, platform: str, guard_ms: int = GUARD_MS, max_ids: int = MAX_IDS
    ) -> None:
        self.platform = platform
        self.guard_ms = guard_ms
        self.max_ids = max_ids
        self.ids: dict[str, None] = {}
        self.last: dict[str, int] = {}

    def _remember(self, command_id: str) -> None:
        self.ids[command_id] = None
        if len(self.ids) > self.max_ids:
            del self.ids[next(iter(self.ids))]

    def admit(self, command: object, at: int) -> Command | None:
        """Return the command's account if it should be looked up now, else None."""
        if not isinstance(command, dict) or command.get("type") != "lookup_account":
            return None
        command_id = command.get("id")
        account = command.get("account")
        if (
            not isinstance(command_id, str)
            or command_id in self.ids
            or not isinstance(account, dict)
            or account.get("platform") != self.platform
            or not isinstance(account.get("id"), str)
        ):
            return None
        self._remember(command_id)
        key = account["id"]
        last = self.last.get(key)
        if last is not None and at - last < self.guard_ms:
            return None
        if len(self.last) >= self.max_ids:
            self.last.clear()
        self.last[key] = at
        return account


async def _stream_once(
    session: aiohttp.ClientSession,
    settings: Settings,
    handle: Callable[[Command], None],
    log: logging.Logger,
) -> bool:
    """Hold one stream until it ends. Return whether the server accepted it."""
    url = URL(settings.server_url) / "api/v1/commands/stream"
    headers = {
        "Authorization": f"Bearer {settings.token}",
        "Accept": "text/event-stream",
    }
    connected = False
    try:
        async with session.get(
            url, headers=headers, timeout=STREAM_TIMEOUT
        ) as response:
            if response.status != HTTP_OK:
                text = (await response.text())[:200]
                log.warning(
                    "The command stream was refused (HTTP %d): %s",
                    response.status,
                    text,
                )
                return False
            connected = True
            log.debug("Command stream connected")
            parser = SseParser()
            while True:
                raw = await asyncio.wait_for(response.content.readline(), STREAM_IDLE)
                if not raw:
                    return True
                done = parser.feed(raw.decode("utf-8", "replace"))
                if done is None or done[0] != "command":
                    continue
                try:
                    command = json.loads(done[1])
                except ValueError:
                    log.debug("Ignoring a command that is not JSON")
                    continue
                handle(command)
    except (aiohttp.ClientError, TimeoutError, ValueError) as e:
        log.debug("Command stream ended: %s", type(e).__name__)
    return connected


async def listen(
    session: aiohttp.ClientSession,
    settings: Settings,
    handle: Callable[[Command], None],
    log: logging.Logger,
) -> None:
    """Keep one command stream open for good, reconnecting with backoff. Never raises except on cancel."""
    failures = 0
    while True:
        try:
            if await _stream_once(session, settings, handle, log):
                failures = 0
        except Exception:  # the listener must outlive any single stream
            log.exception("The command stream failed")
        delay = min(MAX_RECONNECT, BASE_RECONNECT * 2**failures)
        failures += 1
        await asyncio.sleep(delay)
