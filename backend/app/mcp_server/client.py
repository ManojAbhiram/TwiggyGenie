"""One short-lived, owner-bound loopback client per agent turn."""

import os
import secrets
import time
from collections.abc import Callable
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from urllib.parse import urlsplit

import httpx2
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy import delete, insert

from .. import db
from ..errors import Problem

_discovery_observer: ContextVar[Callable[[str, dict], None] | None] = ContextVar(
    "discovery_observer", default=None
)


@contextmanager
def observe_discovery(observer: Callable[[str, dict], None]):
    """Observe only this evaluation task's catalogue reads, including its child turns."""
    token = _discovery_observer.set(observer)
    try:
        yield
    finally:
        _discovery_observer.reset(token)


class Caller:
    def __init__(self, session):
        self.session = session
        self.count = 0

    async def schemas(self):
        return {tool.name: tool.input_schema for tool in (await self.session.list_tools()).tools}

    async def __call__(self, name, **args):
        self.count += 1
        if self.count > 8:
            raise Problem("TURN_LIMIT", "Narrow the request to continue.", 429)
        result = await self.session.call_tool(name, args)
        data = result.structured_content or {}
        if result.is_error:
            raise Problem(
                data.get("code", "TOOL_ERROR"),
                data.get("message", "The tool failed. Review the cart."),
                data.get("status_code", 409),
                **data.get("details", {}),
            )
        if name in {"search_restaurants", "get_menu"} and (observe := _discovery_observer.get()):
            observe(name, data)
        return data


@asynccontextmanager
async def tools_for(uid, conversation_id=None, turn_id=None):
    url = os.getenv("MCP_URL", "http://127.0.0.1:8077/mcp")
    if urlsplit(url).hostname not in {"localhost", "127.0.0.1", "::1"} or urlsplit(url).path != "/mcp":
        raise Problem("INVALID_ENDPOINT", "Configure the local MCP URL.", 503)
    raw = ".".join(
        [
            secrets.token_urlsafe(32),
            db.digest(conversation_id) if conversation_id else "",
            db.digest(turn_id) if turn_id else "",
        ]
    )
    now = time.time()
    async with db.transaction() as conn:
        await conn.execute(
            insert(db.tokens).values(
                owner=uid,
                id=db.new_id(),
                digest=db.digest(raw),
                kind="agent",
                created=now,
                expires=now + 50,
            )
        )
    failure = None
    try:
        async with (
            httpx2.AsyncClient(
                headers={"Authorization": "Bearer " + raw}, timeout=12, trust_env=False
            ) as http,
            streamable_http_client(url, http_client=http) as streams,
            ClientSession(*streams, read_timeout_seconds=12) as session,
        ):
            await session.initialize()
            try:
                yield Caller(session)
            except Exception as exc:  # noqa: BLE001 - bubble up after the SDK task group closes
                failure = exc
    except Exception as exc:
        raise Problem(
            "TOOL_UNAVAILABLE", "Cannot reach the order service. Refresh the cart before retrying.", 503
        ) from exc
    finally:
        async with db.transaction() as conn:
            await conn.execute(delete(db.tokens).where(db.tokens.c.digest == db.digest(raw)))
    if failure:
        raise failure
