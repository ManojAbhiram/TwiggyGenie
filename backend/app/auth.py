"""Cookie credentials and scoped commerce tokens never share authorizations."""

import asyncio
import hmac
import secrets
import time
from collections import defaultdict, deque
from datetime import UTC, datetime
from typing import Annotated, Literal

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator
from sqlalchemy import case, delete, insert, select, update
from sqlalchemy.exc import IntegrityError

from . import db
from .errors import Problem
from .seed import cities
from .services.commerce import invalidate, normalize_allergen

router = APIRouter(prefix="/api", tags=["Account"])
hasher = PasswordHasher()
cookie = "twiggy_session"
IDLE_SECONDS = 600
MAX_WEB_AGE = 7 * 86400
hits = defaultdict(deque)
password_slots = asyncio.Semaphore(3)


def throttle(key, limit, seconds=60):
    now = time.monotonic()
    q = hits[key]
    while q and q[0] < now - seconds:
        q.popleft()
    if len(q) >= limit:
        raise Problem(
            "RATE_LIMIT", "Too many requests. Try again in a minute.", 429, retry_after=seconds
        )
    q.append(now)
    if len(hits) > 4096:
        for k, v in list(hits.items()):
            if not v or v[-1] < now - 3600:
                hits.pop(k, None)


def guard(req, category, limit):
    addr = req.client.host if req.client else "local"
    throttle((category, addr), limit)
    throttle(category, limit * 10)


class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    city: str
    diet: Literal["veg", "nonveg", "eggetarian", "jain"] = "nonveg"
    allergens: list[str] = Field(default_factory=list, max_length=15)
    budget: int | None = Field(default=None, ge=0, le=1000000, strict=True)
    address: str = Field(default="", max_length=240)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)

    @field_validator("city")
    @classmethod
    def supported(cls, value):
        for city in cities:
            if value.casefold() == city.casefold():
                return city
        raise ValueError("Unsupported city")

    @field_validator("allergens")
    @classmethod
    def exclusions(cls, value):
        return sorted({normalize_allergen(v) for v in value})

    def resolved(self):
        p = self.model_dump(include=set(Profile.model_fields))
        if (self.lng is None) != (self.lat is None):
            raise Problem("MISSING_COORDINATE", "Supply both latitude and longitude.", 422)
        if self.lat is None:
            p.update(cities[self.city])
        p["address"] = p["address"] or f"{self.city} · city centre"
        return p


class Login(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=254)
    password: SecretStr = Field(min_length=8, max_length=256)


class Registration(Login, Profile):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)


async def issue(conn, uid, kind, ttl):
    raw = secrets.token_urlsafe(36)
    now = time.time()
    values = {
        "digest": db.digest(raw),
        "id": db.new_id(),
        "owner": uid,
        "kind": kind,
        "created": now,
        "expires": now + ttl,
    }
    await conn.execute(insert(db.tokens).values(**values))
    return raw, values


async def resolve(raw, kinds):
    if raw and len(raw) <= 256:
        async with db.engine.connect() as conn:
            owner = await conn.scalar(
                select(db.tokens.c.owner).where(
                    db.tokens.c.digest == db.digest(raw),
                    db.tokens.c.kind.in_(kinds),
                    db.tokens.c.expires > time.time(),
                )
            )
            if owner:
                return owner
    raise Problem("UNAUTHORIZED", "Sign in or supply a valid token for this endpoint.", 401)


def csrf(raw):
    return db.digest("csrf:" + raw)


def session_info(row):
    return {"id": row["id"], "remaining_ms": max(0, int((row["expires"] - time.time()) * 1000))}


async def web_session(conn, raw, *, renew=False, expected=None):
    """Read-only requests, including SSE and polling, never count as human activity."""
    t = db.tokens.c
    now = time.time()
    active = (t.digest == db.digest(raw), t.kind == "web", t.expires > now)
    if expected:
        active += (t.id == expected,)
    fields = (t.owner, t.id, t.expires)
    if renew:
        cap = t.created + MAX_WEB_AGE
        expiry = case((cap < now + IDLE_SECONDS, cap), else_=now + IDLE_SECONDS)
        stmt = update(db.tokens).where(*active).values(expires=expiry).returning(*fields)
    else:
        stmt = select(*fields).where(*active)
    row = (await conn.execute(stmt)).mappings().first()
    if not row:
        raise Problem("UNAUTHORIZED", "Your session has expired. Sign in again.", 401)
    return row


async def current_user(request: Request):
    raw = request.cookies.get(cookie)
    if not raw or len(raw) > 256:
        raise Problem("UNAUTHORIZED", "Sign in to continue.", 401)
    writing = request.method not in ("GET", "HEAD")
    if writing and not hmac.compare_digest(
        csrf(raw).encode(), request.headers.get("X-CSRF-Token", "").encode()
    ):
        raise Problem("CSRF", "Refresh your session, then try again.", 403)
    async with db.transaction() if writing else db.engine.connect() as conn:
        row = await web_session(conn, raw, renew=writing, expected=request.headers.get("X-Session-ID"))
    uid = row["owner"]
    request.state.session = session_info(row)
    request.state.uid = uid
    return uid


User = Annotated[str, Depends(current_user)]


def auth_info(uid, email, state, raw, session, methods):
    return dict(
        **state["profile"],
        id=uid,
        email=email,
        conversation_id=state["conversation_id"],
        csrf=csrf(raw),
        session=session,
        email_verified=bool(state.get("email_verified")),
        google_linked=methods.google_linked,
        has_password=methods.has_password,
        order_emails=bool(state.get("email_verified") and state.get("order_emails", True)),
    )


def login_methods():
    return (
        db.users.c.google_sub.is_not(None).label("google_linked"),
        db.users.c.password_hash.is_not(None).label("has_password"),
    )


async def login_cookie(conn, res, uid, email, state):
    raw, row = await issue(conn, uid, "web", IDLE_SECONDS)
    res.set_cookie(
        cookie, raw, max_age=MAX_WEB_AGE, httponly=True, samesite="lax", secure=db.PRODUCTION, path="/"
    )
    methods = (await conn.execute(select(*login_methods()).where(db.users.c.id == uid))).one()
    return auth_info(uid, email, state, raw, session_info(row), methods)


@router.post("/auth/activity")
async def activity(uid: User, request: Request):
    return request.state.session


@router.get("/auth/session")
async def session_status(uid: User, request: Request):
    return request.state.session


@router.get("/cities")
async def locations():
    return {"cities": [dict(city=k, **v) for k, v in cities.items()]}


@router.post("/eval/token")
async def evaluation_token(profile: Profile, request: Request):
    guard(request, "eval", 180)
    uid = db.new_id()
    async with db.transaction() as conn:
        await conn.execute(
            insert(db.users).values(
                id=uid, state=db.initial(profile.resolved()), expires=time.time() + 86400 * 7
            )
        )
        raw, _ = await issue(conn, uid, "eval", 86400)
    return {"token": raw}


@router.post("/auth/register")
async def register(
    body: Registration, request: Request, response: Response, background_tasks: BackgroundTasks
):
    from .recovery import on_register

    guard(request, "register", 12)
    uid, email = db.new_id(), body.email.lower().strip()
    state = db.initial(body.resolved())
    async with password_slots:
        password = await asyncio.to_thread(hasher.hash, body.password.get_secret_value())
    try:
        async with db.transaction() as conn:
            await conn.execute(
                insert(db.users).values(id=uid, email=email, password_hash=password, state=state)
            )
            await on_register(conn, uid, email, background_tasks)
            return await login_cookie(conn, response, uid, email, state)
    except IntegrityError:
        raise Problem("EMAIL_TAKEN", "That email is registered. Sign in to continue.") from None


@router.post("/auth/login")
async def login(body: Login, request: Request, response: Response):
    guard(request, "login", 25)
    email = body.email.strip().lower()
    async with db.engine.connect() as conn:
        row = (await conn.execute(select(db.users).where(db.users.c.email == email))).first()
    if row and row.password_hash:
        try:
            async with password_slots:
                await asyncio.to_thread(
                    hasher.verify, row.password_hash, body.password.get_secret_value()
                )
            # A password reset may have committed during Argon2 verification.
            async with db.account_tx(row.id) as (conn, state):
                latest = await conn.scalar(
                    select(db.users.c.password_hash).where(db.users.c.id == row.id)
                )
                if latest == row.password_hash:
                    return await login_cookie(conn, response, row.id, email, state)
        except VerificationError:
            pass
    raise Problem("LOGIN_FAILED", "Check your email and password.", 401)


@router.post("/auth/logout-all")
async def logout_all(uid: User, request: Request, response: Response):
    async with db.account_tx(uid) as (conn, state):
        await web_session(conn, request.cookies[cookie])
        await conn.execute(delete(db.tokens).where(db.tokens.c.owner == uid))
        state.pop("group", None)
        state["turn_id"] = None
        invalidate(state)
    response.delete_cookie(cookie, path="/")
    return {"ok": True}


@router.post("/auth/logout")
async def logout(uid: User, request: Request, response: Response):
    async with db.account_tx(uid) as (conn, state):
        await conn.execute(
            delete(db.tokens).where(db.tokens.c.digest == db.digest(request.cookies[cookie]))
        )
        if state.pop("group", None):
            await conn.execute(
                delete(db.tokens).where(db.tokens.c.kind == "group", db.tokens.c.owner == uid)
            )
        state["turn_id"] = None
        invalidate(state)
    response.delete_cookie(cookie, path="/")
    return {"ok": True}


class NotificationPreferences(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    order_emails: bool


@router.patch("/me/notifications")
async def notifications(uid: User, request: Request, body: NotificationPreferences):
    async with db.account_tx(uid) as (conn, state):
        await web_session(conn, request.cookies[cookie])
        if body.order_emails and not state.get("email_verified"):
            raise Problem("EMAIL_UNVERIFIED", "Verify your email before enabling order emails.", 403)
        state["order_emails"] = body.order_emails
    return body


@router.get("/profile")
async def profile(uid: User, request: Request):
    async with db.engine.connect() as conn:
        row = (
            await conn.execute(
                select(db.users.c.email, db.users.c.state, *login_methods()).where(db.users.c.id == uid)
            )
        ).first()
    return auth_info(uid, row.email, row.state, request.cookies[cookie], request.state.session, row)


@router.patch("/profile")
async def edit_profile(uid: User, request: Request, body: dict):
    async with db.locked(uid) as state:
        original = state["profile"]
        updated = {**original, **body}
        if updated["city"] != original["city"] and "lat" not in body and "lng" not in body:
            updated.update(lat=None, lng=None, address=body.get("address", ""))
        p = Profile.model_validate(updated).resolved()
        if original != p:
            state["profile"] = p
            invalidate(state, profile_changed=True)
            state["turn_id"] = None
    return await profile(uid, request)


def public_info(t):
    return {
        "id": t["id"],
        "created_at": datetime.fromtimestamp(t["created"], UTC).isoformat(),
        "expires_at": datetime.fromtimestamp(t["expires"], UTC).isoformat(),
    }


@router.get("/me/mcp-tokens")
async def linked(uid: User):
    async with db.engine.connect() as conn:
        rows = await conn.execute(
            select(db.tokens).where(
                db.tokens.c.owner == uid, db.tokens.c.kind == "linked", db.tokens.c.expires > time.time()
            )
        )
        return {"tokens": [public_info(r) for r in rows.mappings()]}


@router.post("/me/mcp-tokens")
async def link(uid: User, request: Request):
    throttle(("link", uid), 10)
    async with db.account_tx(uid) as (conn, _):
        await web_session(conn, request.cookies[cookie])
        raw, t = await issue(conn, uid, "linked", 3600)
    return {"token": raw, **public_info(t)}


@router.delete("/me/mcp-tokens/{token_id}")
async def unlink(uid: User, token_id: str):
    async with db.account_tx(uid) as (conn, state):
        result = await conn.execute(
            delete(db.tokens).where(
                db.tokens.c.id == token_id, db.tokens.c.kind == "linked", db.tokens.c.owner == uid
            )
        )
        if not result.rowcount:
            raise Problem("NOT_FOUND", "This connection is unavailable.", 404)
        invalidate(state)
    return {"ok": True}
