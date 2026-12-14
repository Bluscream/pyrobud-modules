"""Tests for the command stream parser, the lookup gate and one real stream."""

from __future__ import annotations

import asyncio
import json
import logging

import aiohttp
from aiohttp import web
from aiohttp.test_utils import TestServer

from util.seenbook import Settings
from util.seenbook_commands import Command, LookupGate, SseParser, _stream_once

AT = 1_700_000_000_000


def lookup(
    command_id: str, account_id: str = "42", platform: str = "telegram"
) -> Command:
    return {
        "id": command_id,
        "type": "lookup_account",
        "at": AT,
        "account": {"platform": platform, "id": account_id, "username": "ada"},
    }


def test_sse_parser_events_comments_and_multiline_data() -> None:
    p = SseParser()
    lines = [": hi\n", "event: ping\n", "data:\n", "\n", "event: command\n"]
    lines += ['data: {"a":\r\n', "data: 1}\n", "\n", "\n"]
    out = [e for e in map(p.feed, lines) if e is not None]
    assert out == [("ping", ""), ("command", '{"a":\n1}')]


def test_gate_dedupes_ids_and_guards_accounts() -> None:
    g = LookupGate("telegram")
    assert g.admit(lookup("a"), AT) == lookup("a")["account"]
    assert g.admit(lookup("a"), AT + 700_000) is None
    assert g.admit(lookup("b"), AT + 1000) is None
    assert g.admit(lookup("c"), AT + 600_000) is not None
    assert g.admit(lookup("d", "43"), AT) is not None


def test_gate_ignores_other_platforms_types_and_junk() -> None:
    g = LookupGate("telegram")
    assert g.admit(lookup("a", platform="discord"), AT) is None
    assert g.admit({**lookup("b"), "type": "other"}, AT) is None
    assert g.admit({"id": "c", "type": "lookup_account"}, AT) is None
    assert g.admit("nope", AT) is None
    assert (
        g.admit({**lookup("e"), "account": {"platform": "telegram", "id": 42}}, AT)
        is None
    )


def test_gate_forgets_oldest_ids() -> None:
    g = LookupGate("telegram", guard_ms=0, max_ids=2)
    for i in range(3):
        assert g.admit(lookup(str(i)), AT + i) is not None
    assert g.admit(lookup("0"), AT + 10) is not None


async def test_stream_delivers_commands_and_sends_the_token() -> None:
    seen_auth: list[str] = []

    async def stream(request: web.Request) -> web.StreamResponse:
        seen_auth.append(request.headers.get("Authorization", ""))
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await resp.prepare(request)
        await resp.write(b"event: ping\ndata:\n\n")
        await resp.write(
            f"event: command\ndata: {json.dumps(lookup('x'))}\n\n".encode()
        )
        await resp.write(b"event: command\ndata: not json\n\n")
        return resp

    app = web.Application()
    app.router.add_get("/api/v1/commands/stream", stream)
    got: list[Command] = []
    async with TestServer(app) as server, aiohttp.ClientSession() as session:
        settings = Settings(str(server.make_url("/")).rstrip("/"), "sb_t", 10)
        ok = await asyncio.wait_for(
            _stream_once(session, settings, got.append, logging.getLogger("t")), 5
        )
    assert ok
    assert got == [lookup("x")]
    assert seen_auth == ["Bearer sb_t"]


async def test_refused_stream_reports_not_connected() -> None:
    async def refuse(_request: web.Request) -> web.Response:
        return web.json_response({"error": "bad token"}, status=401)

    app = web.Application()
    app.router.add_get("/api/v1/commands/stream", refuse)
    got: list[Command] = []
    async with TestServer(app) as server, aiohttp.ClientSession() as session:
        settings = Settings(str(server.make_url("/")).rstrip("/"), "sb_t", 10)
        ok = await _stream_once(session, settings, got.append, logging.getLogger("t"))
    assert not ok
    assert got == []
