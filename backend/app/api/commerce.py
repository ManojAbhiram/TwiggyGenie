import asyncio
import json

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from .. import db
from ..auth import Profile, User, cookie, current_user
from ..errors import Problem
from ..operations import operate, receipt
from ..services.commerce import execute, orders

router = APIRouter(prefix="/api", tags=["Commerce"])


async def browse(request, restaurant_id=None):
    args = dict(request.query_params)
    for k in (
        "min_price",
        "max_price",
        "min_spice",
        "max_spice",
        "max_eta",
        "offset",
        "limit",
        "quantity",
        "dish_limit",
        "min_rating",
    ):
        if k in args:
            try:
                args[k] = float(args[k]) if k == "min_rating" else int(args[k])
            except ValueError:
                raise Problem("INVALID_FILTER", "Choose a valid numeric filter.", 422, field=k)
    if "exclude_allergens" in args:
        args["exclude_allergens"] = [
            v for a in request.query_params.getlist("exclude_allergens") for v in a.split(",") if v
        ]
    if "open_only" in args:
        if args["open_only"] not in ("true", "false", "1", "0"):
            raise Problem("INVALID_FILTER", "Use true or false for open_only.", 422)
        args["open_only"] = args["open_only"] in ("true", "1")
    state = None
    if request.cookies.get(cookie):
        try:
            state = await db.snapshot(await current_user(request))
        except Problem as exc:
            if exc.status != 401:
                raise
    if state is None:
        state = db.initial(Profile(city=args.get("city", "Bengaluru")).resolved())
    if restaurant_id:
        return execute(state, "get_menu", {**args, "restaurant_id": restaurant_id})
    return execute(state, "search_restaurants", args)


@router.get("/restaurants")
async def search(request: Request):
    return await browse(request)


@router.get("/restaurants/{rid}/menu")
async def menu(request: Request, rid: str):
    return await browse(request, rid)


@router.get("/cart")
async def cart(uid: User):
    return await operate(uid, "view_cart", {})


@router.post("/cart/actions")
async def mutate(uid: User, body: dict):
    name = body.pop("tool", None)
    if name not in ("add_to_cart", "preview_order", "place_order"):
        raise Problem("UNKNOWN_TOOL", "Choose a valid cart action.", 422)
    if not body.get("request_id"):
        raise Problem("REQUEST_ID_REQUIRED", "Provide a unique request ID.", 422)
    return await operate(uid, name, body, first_party=True)


@router.patch("/cart/items/{dish_id}")
async def edit(uid: User, dish_id: str, body: dict):
    return await mutate(uid, {**body, "tool": "add_to_cart", "dish_id": dish_id, "operation": "set"})


@router.get("/requests/{rid}")
async def history(uid: User, rid: str):
    async with db.engine.connect() as conn:
        return await receipt(conn, uid, rid) or {"status": "unknown"}


@router.get("/order-actions/{aid}")
async def action(uid: User, aid: str):
    return await operate(uid, "track_order", {"action_id": aid})


@router.get("/orders")
async def all_orders(uid: User):
    return {"orders": orders(await db.snapshot(uid))}


@router.get("/orders/{oid}")
async def read(uid: User, oid: str):
    return await operate(uid, "track_order", {"order_id": oid})


@router.post("/orders/{oid}/cancel")
async def cancel(uid: User, oid: str, body: dict):
    return await operate(uid, "cancel_order", {**body, "order_id": oid}, first_party=True)


@router.get("/orders/{oid}/events")
async def events(uid: User, oid: str, request: Request):
    first = await read(uid, oid)

    async def stream():
        current = first
        for _ in range(900):
            yield "data: " + json.dumps(current) + "\n\n"
            if current["status"] in ("CANCELLED", "DELIVERED"):
                break
            await asyncio.sleep(3)
            try:
                await current_user(request)
                current = await read(uid, oid)
            except Problem:
                break

    return StreamingResponse(
        stream(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"}
    )
