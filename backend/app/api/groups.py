"""One revocable, add-only invite bound to the host's current meal.

Group credentials never authenticate a browser session or an MCP principal.
Guest requests pass through the host's usual commerce checks under the same lock.
"""

import time
from copy import deepcopy

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete

from .. import db
from ..auth import User, guard, issue, resolve, throttle
from ..dish_records import OPTION_FIELDS, group_dishes
from ..errors import Problem
from ..operations import fingerprint, receipt, record, unwrap
from ..services.commerce import execute
from ..services.schemas import DishID, Ref

router = APIRouter(prefix="/api/groups", tags=["Group orders"])
TTL = 30 * 60


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Create(Body):
    expected_revision: int = Field(ge=0)


class Revoke(Body):
    id: Ref


class Visitor(Body):
    invite: str = Field(pattern=r"^[a-zA-Z0-9_-]{48}$")


class Addition(Visitor):
    request_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{8,72}$")
    dish_id: DishID
    quantity: int = Field(default=1, ge=1, le=5)
    nickname: str = Field(default="", max_length=32, pattern=r"^[\p{L}\p{M}\p{N} .'-]*$")


def active(state):
    # Only successful guest edits advance these two revisions together. A host
    # edit, a new review (even if later declined), or checkout ends this link.
    group = state.get("group")
    if (
        group
        and group["expires_at"] > time.time()
        and group["revision"] == state.get("revision", 0)
        and group["decision_version"] == state.get("decision_version", 0)
        and not state.get("preview")
        and not state.get("proposal")
        and state.get("lines")
    ):
        return group
    return None


def host_view(group):
    if not group:
        return {"active": False}
    fields = ("id", "expires_at", "revision", "restaurant", "additions")
    return {"active": True, **{key: group[key] for key in fields}}


async def clear(conn, uid, state):
    state.pop("group", None)
    await conn.execute(delete(db.tokens).where(db.tokens.c.kind == "group", db.tokens.c.owner == uid))


@router.get("")
async def status(uid: User):
    return host_view(active(await db.snapshot(uid)))


@router.post("")
async def create(uid: User, body: Create):
    throttle(("group-create", uid), 12)
    async with db.account_tx(uid) as (conn, state):
        cart = execute(state, "view_cart", {})
        if cart["revision"] != body.expected_revision:
            raise Problem("STALE_CART", "Refresh your cart before sharing it.")
        if not cart["lines"] or cart["preview"] or cart["proposal"] or cart["warnings"]:
            raise Problem(
                "GROUP_NOT_READY", "Resolve any pending review and add an eligible dish first."
            )
        if active(state):
            raise Problem(
                "GROUP_ACTIVE", "An invite is already active. Stop sharing before creating another."
            )
        await clear(conn, uid, state)
        raw, credential = await issue(conn, uid, "group", TTL)
        group = state["group"] = {
            "id": credential["id"],
            "digest": credential["digest"],
            "expires_at": credential["expires"],
            "restaurant_id": cart["restaurant"]["id"],
            "restaurant": cart["restaurant"]["name"],
            "revision": cart["revision"],
            "decision_version": state.get("decision_version", 0),
            "additions": [],
        }
        # The link secret is shown once. Only its digest is stored.
        return {**host_view(group), "invite": raw}


@router.delete("")
async def revoke(uid: User, body: Revoke):
    async with db.account_tx(uid) as (conn, state):
        if state.get("group", {}).get("id") == body.id:
            await clear(conn, uid, state)
        elif active(state):
            raise Problem("GROUP_CHANGED", "The invite changed. Refresh before stopping it.")
    return {"active": False}


def closed():
    return Problem("GROUP_CLOSED", "This link is no longer active. Ask the host for a new one.", 410)


async def host(request, invite):
    guard(request, "group-guest", 90)
    try:
        return await resolve(invite, ("group",))
    except Problem:
        raise closed() from None


def verify(state, invite):
    group = active(state)
    if not group or group["digest"] != db.digest(invite):
        raise closed()
    return group


def dishes(state, group):
    menu = execute(state, "get_menu", {"restaurant_id": group["restaurant_id"]})
    # Return the public menu even for ineligible dishes. Filtering by the host's
    # profile, exposing availability reasons or returning ETA would leak private data.
    shared = ("name", "veg_type", "jain_friendly", "allergens")
    fields = ("restaurant_id", *shared, *OPTION_FIELDS)
    records = group_dishes([{k: row[k] for k in fields} for row in menu["dishes"]])
    return [
        {
            **{k: row[k] for k in shared},
            "offers": [
                {k: variant[k] for k in OPTION_FIELDS} for variant in (row, *row.get("variants", []))
            ],
        }
        for row in records
    ]


@router.post("/menu")
async def guest_menu(request: Request, body: Visitor):
    uid = await host(request, body.invite)
    state = await db.snapshot(uid)
    group = verify(state, body.invite)
    return {
        "restaurant": group["restaurant"],
        "expires_at": group["expires_at"],
        "dishes": dishes(state, group),
    }


@router.post("/add")
async def guest_add(request: Request, body: Addition):
    uid = await host(request, body.invite)
    async with db.account_tx(uid) as (conn, state):
        # Check again under lock: revocation or a review may have won the race.
        group = verify(state, body.invite)
        rid = f"group-{group['id']}-{body.request_id}"
        signature = fingerprint("group-add", body.model_dump(exclude={"invite"}))
        previous = await receipt(conn, uid, rid, signature)
        if previous:
            return unwrap(previous)
        # A rejected guest request must never create a budget increase or a
        # restaurant replacement proposal on the host's behalf.
        trial = deepcopy(state)
        try:
            available_ids = {o["id"] for d in dishes(state, group) for o in d["offers"]}
            if body.dish_id not in available_ids:
                raise Problem("INVALID_OFFER", "Choose a listed offer.")
            cart = execute(
                trial,
                "add_to_cart",
                {
                    "dish_id": body.dish_id,
                    "quantity": body.quantity,
                    "expected_revision": group["revision"],
                },
            )
        except Problem:
            error = Problem(
                "GROUP_ITEM_UNAVAILABLE",
                "This selection doesn’t fit the shared order. Try another dish or ask the host.",
            )
            outcome = {"status": "failed", "result": error.body(), "http_status": error.status}
        else:
            if cart["restaurant"]["id"] != group["restaurant_id"]:
                raise closed()
            line = next(d for d in cart["lines"] if d["dish_id"] == body.dish_id)
            item = {
                "dish_id": body.dish_id,
                "name": line["name"],
                "quantity": body.quantity,
                "subtotal": line["price"] * body.quantity,
            }
            trial["group"]["revision"] = cart["revision"]
            trial["group"]["additions"].append({**item, "nickname": body.nickname.strip() or "Guest"})
            state.update(trial)
            outcome = {"status": "completed", "result": item}
        await record(conn, uid, rid, signature, outcome)
    return unwrap(outcome)
