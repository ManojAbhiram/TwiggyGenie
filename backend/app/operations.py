"""Serialize each account's changes, including rejected edits which retire consent."""

import json
import time

from sqlalchemy import insert, select, update

from . import db, notifications
from .errors import Problem
from .services.commerce import execute


def operation_key(uid, rid):
    if not isinstance(rid, str) or not 1 <= len(rid) <= 160:
        raise Problem("REQUEST_ID_REQUIRED", "Provide a unique request ID.", 422)
    return db.digest(uid + "|" + rid)


def fingerprint(operation, body):
    return db.digest(operation + "|" + json.dumps(body, sort_keys=True))


async def receipt(conn, uid, rid, signature=None):
    r = db.requests.c
    row = (
        await conn.execute(
            select(r.result, r.fingerprint).where(r.id == operation_key(uid, rid), r.owner == uid)
        )
    ).first()
    if not row:
        return None
    if signature and row.fingerprint != signature:
        raise Problem("REQUEST_CONFLICT", "Use a fresh request ID for a different action.")
    return row.result


async def record(conn, uid, rid, signature, result):
    await conn.execute(
        insert(db.requests).values(
            id=operation_key(uid, rid),
            owner=uid,
            fingerprint=signature,
            created=time.time(),
            result=result,
        )
    )


async def finish(conn, uid, rid, result):
    await conn.execute(
        update(db.requests)
        .where(db.requests.c.id == operation_key(uid, rid), db.requests.c.owner == uid)
        .values(result=result)
    )


def unwrap(row):
    if row["status"] == "failed":
        err = row["result"]
        raise Problem(err["code"], err["message"], row.get("http_status", 409), **err["details"])
    return row["result"]


async def operate(uid, name, args, *, credential=None, first_party=False):
    rid = args.get("request_id")
    signature = fingerprint(name, args)
    async with db.account_tx(uid) as (conn, state):
        if credential:
            t = db.tokens.c
            kind = await conn.scalar(
                select(t.kind).where(
                    t.owner == uid, t.digest == db.digest(credential), t.expires > time.time()
                )
            )
            if kind not in ("agent", "linked", "eval"):
                raise Problem("UNAUTHORIZED", "This credential is no longer active.", 401)
            if kind == "agent":
                _, cid, tid = credential.split(".")
                if (cid and cid != db.digest(state["conversation_id"])) or (
                    tid and tid != db.digest(state.get("turn_id") or "")
                ):
                    raise Problem("STALE_TURN", "A newer request has replaced this turn.")
                first_party = True
        if rid is not None:
            prior = await receipt(conn, uid, rid, signature)
            if prior:
                return unwrap(prior)
        if (
            first_party
            and (
                name == "place_order"
                or args.get("action") == "decline"
                or args.get("operation") in ("approve_budget", "replace_restaurant")
            )
            and not args.get("decision_id")
        ):
            raise Problem("DECISION_REQUIRED", "Use the current review to approve or decline.", 422)
        oid = args.get("order_id")
        prior_order = (
            state.get("orders", {}).get(oid.strip())
            if name == "cancel_order" and isinstance(oid, str)
            else None
        )
        already_cancelled = prior_order and prior_order["schedule"][-1]["status"] == "CANCELLED"
        try:
            outcome = {"status": "completed", "result": execute(state, name, args)}
        except Problem as exc:
            outcome = {"status": "failed", "result": exc.body(), "http_status": exc.status}
        else:
            if name == "place_order" or (name == "cancel_order" and not already_cancelled):
                await notifications.enqueue(conn, uid, state, outcome["result"])
        if rid is not None:
            await record(conn, uid, rid, signature, outcome)
    return unwrap(outcome)
