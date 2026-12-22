"""Email verification and password recovery using purpose-specific, one-use credentials."""

import asyncio
import logging
import time

from fastapi import APIRouter, BackgroundTasks, Request
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from sqlalchemy import delete, select, update
from sqlalchemy.exc import SQLAlchemyError

from . import auth, db, mail
from .errors import Problem
from .services.commerce import invalidate

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/auth", tags=["Account"])
RESET = "reset"
VERIFY = "verify"
COOLDOWN = 60
RESET_TTL = 30 * 60
VERIFY_TTL = 24 * 60 * 60


class Forgot(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=254)


class Link(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: SecretStr = Field(max_length=256)


class Reset(Link):
    password: SecretStr = Field(min_length=8, max_length=256)


async def _issue(conn, uid, kind):
    """Caller holds the account lock or is creating the account in this transaction."""
    tokens = db.tokens.c
    same_kind = (tokens.owner == uid) & (tokens.kind == kind)
    latest = await conn.scalar(
        select(tokens.created).where(same_kind).order_by(tokens.created.desc()).limit(1)
    )
    if latest is not None and latest + COOLDOWN > time.time():
        return None
    await conn.execute(delete(db.tokens).where(same_kind))
    raw, _ = await auth.issue(conn, uid, kind, VERIFY_TTL if kind == VERIFY else RESET_TTL)
    return f"{mail.origin()}/#{kind}={raw}"


async def on_register(conn, uid: str, email: str, background_tasks: BackgroundTasks):
    """Queue a registration confirmation after the enclosing transaction commits."""
    if not mail.enabled():
        return
    link = await _issue(conn, uid, VERIFY)
    if link:
        background_tasks.add_task(
            mail.send,
            email,
            "Verify your Twiggy Genie email",
            "Only confirm if you created this Twiggy Genie account. "
            "Open this link within 24 hours to verify your email.\n\n"
            f"{link}\n\n"
            "If you did not create the account, ignore this message. Do not share the link.",
        )


async def _forgot(email: str):
    """Defer the account lookup too, so the HTTP response never waits on an account or SMTP."""
    if not mail.enabled():
        return
    try:
        account = db.users.c
        eligible = (account.email == email) & account.password_hash.is_not(None)
        async with db.engine.connect() as conn:
            uid = await conn.scalar(select(account.id).where(eligible))
        if uid is None:
            return
        async with db.account_tx(uid) as (conn, _):
            if not await conn.scalar(select(account.id).where(account.id == uid, eligible)):
                return
            link = await _issue(conn, uid, RESET)
        if link:
            await mail.send(
                email,
                "Reset your Twiggy Genie password",
                "Use this single-use link within 30 minutes to choose a new password.\n\n"
                f"{link}\n\n"
                "If you did not request this, ignore the email. Your password is unchanged. "
                "Do not share the link.",
            )
    except (OSError, SQLAlchemyError, Problem) as exc:
        # The response is already on the wire. Do not expose SQL parameters, tokens or mailboxes.
        log.warning("Password reset request processing failed (%s)", type(exc).__name__)


@router.post("/forgot-password")
async def forgot_password(body: Forgot, request: Request, background_tasks: BackgroundTasks):
    auth.guard(request, "forgot-password", 12)
    email = body.email.lower()
    try:
        auth.throttle(("reset-email", db.digest(email)), 1, COOLDOWN)
    except Problem:
        return {"ok": True}
    background_tasks.add_task(_forgot, email)
    return {"ok": True}


@router.post("/resend-verification")
async def resend_verification(uid: auth.User, request: Request, background_tasks: BackgroundTasks):
    auth.guard(request, "resend-verification", 12)
    if not mail.enabled():
        raise Problem("MAIL_DISABLED", "Email delivery is unavailable. Please try again later.", 503)
    async with db.account_tx(uid) as (conn, state):
        await auth.web_session(conn, request.cookies[auth.cookie])
        if not state.get("email_verified"):
            email = await conn.scalar(select(db.users.c.email).where(db.users.c.id == uid))
            if email:
                await on_register(conn, uid, email, background_tasks)
    return {"ok": True}


def _invalid():
    return Problem("INVALID_LINK", "This link is invalid or has expired. Request a new one.", 400)


async def _owner(token: str, kind: str) -> str:
    try:
        return await auth.resolve(token, (kind,))
    except Problem:
        raise _invalid() from None


async def _consume(conn, uid, token, kind):
    # The initial lookup does not authorize the write. Recheck expiry, owner and
    # purpose while deleting the credential under the same lock as the account update.
    t = db.tokens.c
    consumed = await conn.scalar(
        delete(db.tokens)
        .where(t.digest == db.digest(token), t.owner == uid, t.kind == kind, t.expires > time.time())
        .returning(t.id)
    )
    if consumed is None:
        raise _invalid()


@router.post("/verify-email")
async def verify_email(body: Link, request: Request):
    auth.guard(request, "verify-email", 30)
    token = body.token.get_secret_value()
    uid = await _owner(token, VERIFY)
    async with db.account_tx(uid) as (conn, state):
        await _consume(conn, uid, token, VERIFY)
        state["email_verified"] = True
    return {"ok": True}


@router.post("/reset-password")
async def reset_password(body: Reset, request: Request, background_tasks: BackgroundTasks):
    auth.guard(request, "reset-password", 15)
    token = body.token.get_secret_value()
    uid = await _owner(token, RESET)
    async with auth.password_slots:
        password_hash = await asyncio.to_thread(auth.hasher.hash, body.password.get_secret_value())
    async with db.account_tx(uid) as (conn, state):
        await _consume(conn, uid, token, RESET)
        account = db.users.c
        email = await conn.scalar(
            update(db.users)
            .where(account.id == uid, account.password_hash.is_not(None))
            .values(password_hash=password_hash)
            .returning(account.email)
        )
        if not email:
            raise _invalid()
        # Also revoke all web, linked MCP, guest, in-flight agent and old email credentials.
        await conn.execute(delete(db.tokens).where(db.tokens.c.owner == uid))
        state.pop("group", None)
        state.pop("agent", None)
        state.update(email_verified=True, turn_id=None)
        invalidate(state, profile_changed=True, reason="password_reset")
    background_tasks.add_task(
        mail.send,
        email,
        "Your Twiggy Genie password was changed",
        "Your password was reset. All sessions, connected assistant tokens and group invites "
        "were revoked. Sign in again with your new password.\n\n"
        "If you did not request this change, secure your email account and use Forgot password "
        "in Twiggy Genie to reset your password immediately.",
    )
    return {"ok": True}
