import json
import logging
from typing import Literal

import anyio
from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from .. import db
from ..agent.orchestrator import run_turn
from ..auth import User, throttle
from ..errors import Problem
from ..operations import fingerprint, finish, receipt, record
from ..services.commerce import invalidate

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["Genie"])


class Turn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    turn_id: str = Field(min_length=1, max_length=128)
    text: str = Field(default="", max_length=2000)
    conversation_id: str = Field(min_length=1, max_length=100)
    action: Literal["approve", "decline"] | None = None
    decision_id: str | None = Field(default=None, max_length=160)


@router.post("/conversations")
async def reset(uid: User):
    async with db.locked(uid) as state:
        invalidate(state)
        state.update(conversation_id=db.new_id(), messages=[], agent={}, turn_id=None)
        return {"conversation_id": state["conversation_id"]}


@router.get("/conversations/{cid}")
async def fetch(uid: User, cid: str):
    state = await db.snapshot(uid)
    if state["conversation_id"] != cid:
        raise Problem("STALE_CHAT", "Refresh to load the current conversation.", 404)
    return {"conversation_id": cid, "messages": state.get("messages", [])}


async def begin(uid, turn):
    if not turn.text and not turn.action:
        raise Problem("EMPTY_REQUEST", "Describe a meal or choose an action.", 422)
    signature = fingerprint("chat", turn.model_dump())
    async with db.account_tx(uid) as (conn, state):
        if state["conversation_id"] != turn.conversation_id:
            raise Problem("STALE_CHAT", "Start from the active conversation.")
        prior = await receipt(conn, uid, turn.turn_id, signature)
        if prior and prior["status"] in ("completed", "failed"):
            return prior["result"]
        if prior:
            raise Problem(
                "ALREADY_RECEIVED",
                "This request was already received. Check its status.",
                409,
                request_id=turn.turn_id,
            )
        state["turn_id"] = turn.turn_id
        await record(conn, uid, turn.turn_id, signature, {"status": "pending"})


async def events(uid, turn, evaluation=False):
    result = {"text": ""}
    trace = []
    response = {}
    try:
        async for item in run_turn(
            uid,
            turn.text,
            turn.conversation_id,
            turn.turn_id,
            action=turn.action,
            decision_id=turn.decision_id,
            evaluation=evaluation,
        ):
            kind = item["type"]
            if kind == "Done":
                response = item
                break
            if kind == "TextDelta":
                result["text"] += item["text"]
            if kind == "ToolFinished":
                trace.append(item["name"] + " · " + item["summary"])
            if kind == "OrderUpdated":
                result["order"] = item["order"]
            if kind == "PreviewReady":
                result["preview"] = item["preview"]
            if kind == "Results":
                result["suggestions"] = {
                    "dishes": [
                        {
                            **d,
                            "quantity": item.get("quantity", 1),
                            "constraints": item.get("constraints"),
                        }
                        for d in item["dishes"]
                    ]
                }
            yield item
        if not response:
            raise Problem(
                "STREAM_INTERRUPTED", "Check your cart and order status before continuing.", 503
            )
    except Problem as exc:
        response = {"type": "Error", **exc.body()}
    except Exception as exc:  # noqa: BLE001 - the streaming response has already started
        ref = db.new_id()
        log.error("Turn failed [%s] %s", ref, type(exc).__name__)
        response = {
            "type": "Error",
            "code": "TURN_FAILED",
            "message": "Refresh your cart and check your orders.",
            "trace_id": ref,
        }
    ok = response["type"] == "Done"
    result.update(response)
    async with db.account_tx(uid) as (conn, state):
        if (
            ok
            and state["conversation_id"] == turn.conversation_id
            and state.get("turn_id") == turn.turn_id
        ):
            msgs = state.setdefault("messages", [])
            msgs.extend(
                [
                    {"role": "user", "content": turn.text or turn.action},
                    {
                        "role": "assistant",
                        "content": result["text"],
                        "tools": trace,
                        **result.get("suggestions", {}),
                    },
                ]
            )
            state["messages"] = msgs[-20:]
        await finish(
            conn, uid, turn.turn_id, {"status": "completed" if ok else "failed", "result": result}
        )
    yield response


@router.post("/chat")
async def chat(uid: User, turn: Turn):
    throttle(("chat", uid), 40)
    throttle("chat-global", 500)
    previous = await begin(uid, turn)

    async def stream():
        if previous:
            # Return the original terminal outcome without invoking the agent a second time.
            if previous.get("text"):
                yield json.dumps({"type": "TextDelta", "text": previous["text"]}) + "\n"
            for field, kind in (("preview", "PreviewReady"), ("order", "OrderUpdated")):
                if previous.get(field):
                    yield json.dumps({"type": kind, field: previous[field]}) + "\n"
            yield json.dumps({**previous, "replayed": True}) + "\n"
            return
        done = False
        try:
            async for item in events(uid, turn):
                done = item["type"] in ("Done", "Error")
                yield json.dumps(item, ensure_ascii=False, separators=(",", ":")) + "\n"
        finally:
            if not done:
                # Disable late loopback writes first. An action may already have committed.
                with anyio.CancelScope(shield=True):
                    async with db.account_tx(uid) as (conn, state):
                        if state.get("turn_id") == turn.turn_id:
                            state["turn_id"] = None
                        row = await receipt(conn, uid, turn.turn_id)
                        if row and row["status"] == "pending":
                            await finish(
                                conn,
                                uid,
                                turn.turn_id,
                                {
                                    "status": "interrupted",
                                    "result": {
                                        "code": "STREAM_INTERRUPTED",
                                        "message": "Check your cart and orders before continuing.",
                                    },
                                },
                            )

    return StreamingResponse(
        stream(), media_type="application/x-ndjson", headers={"X-Accel-Buffering": "no"}
    )
