"""Google OpenID Connect sign-in and explicit linking to a password account."""

import asyncio
import base64
import hashlib
import hmac
import os
import re
import secrets
import time
from urllib.parse import urlencode, urlsplit

import httpx
import jwt
from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, insert, select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from . import auth, db
from .errors import Problem

router = APIRouter(prefix="/api/auth/google", tags=["Account"])
AUTHORIZE = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"
JWKS = "https://www.googleapis.com/oauth2/v3/certs"
ISSUERS = ("https://accounts.google.com", "accounts.google.com")
COOKIE = "twiggy_google_flow"
COOKIE_PATH = "/api/auth/google"
TTL = 300


class Start(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    link: bool = False
    city: str | None = Field(default=None, min_length=1, max_length=64)


class Flow(BaseModel):
    """Authenticated, encrypted browser state. Only a one-use digest goes in SQL."""

    model_config = ConfigDict(extra="forbid", strict=True)
    state: str
    nonce: str
    verifier: str
    city: str
    link_uid: str | None
    session_digest: str
    redirect_uri: str
    client_id: str


class Identity(BaseModel):
    model_config = ConfigDict(strict=True)
    sub: str = Field(pattern=r"^[!-~]{1,255}$")
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=254)


class Rejected(Exception):
    """Only fixed, user-safe statuses may reach the redirect."""


def _redirect_uri() -> str:
    # Do not build an OAuth redirect from the request Host or forwarded headers.
    base = os.getenv("PUBLIC_URL", "").strip().rstrip("/")
    if not base and not db.PRODUCTION:
        base = f"http://127.0.0.1:{os.getenv('PORT', '8077')}"
    try:
        origin = urlsplit(base)
        local = not db.PRODUCTION and origin.hostname in {"127.0.0.1", "localhost", "::1"}
        if (
            not origin.hostname
            or origin.username is not None
            or origin.password is not None
            or origin.path
            or origin.query
            or origin.fragment
            or origin.port == 0
            or re.search(r"[\s\\?#]", base)
            or not (origin.scheme == "https" or local and origin.scheme == "http")
        ):
            return ""
    except ValueError:
        return ""
    return base + COOKIE_PATH + "/callback"


def enabled() -> bool:
    return bool(
        os.getenv("GOOGLE_CLIENT_ID", "").strip()
        and os.getenv("GOOGLE_CLIENT_SECRET", "").strip()
        and _redirect_uri()
    )


def _session(request: Request) -> str:
    return db.digest(request.cookies.get(auth.cookie, ""))


async def _web_owner(conn, digest: str):
    return await conn.scalar(
        select(db.tokens.c.owner)
        .where(
            db.tokens.c.digest == digest,
            db.tokens.c.kind == "web",
            db.tokens.c.expires > time.time(),
        )
        .with_for_update()
    )


@router.post("/start")
async def start(request: Request, response: Response, body: Start | None = None):
    if not enabled():
        raise Problem("GOOGLE_DISABLED", "Google sign-in is not configured.", 503)
    auth.guard(request, "google-start", 20)
    body = body or Start()
    uid = await auth.current_user(request) if body.link else None
    city = auth.Profile(city=body.city or "Bengaluru").city
    flow = Flow(
        state=secrets.token_urlsafe(32),
        nonce=secrets.token_urlsafe(32),
        verifier=secrets.token_urlsafe(64),
        city=city,
        link_uid=uid,
        session_digest=_session(request),
        redirect_uri=_redirect_uri(),
        client_id=os.environ["GOOGLE_CLIENT_ID"].strip(),
    )
    async with db.transaction() as conn:
        if uid:
            user = (
                await conn.execute(
                    select(db.users.c.password_hash, db.users.c.google_sub).where(db.users.c.id == uid)
                )
            ).one()
            if user.google_sub:
                raise Problem("ALREADY_LINKED", "This account already has Google sign-in.")
            if not user.password_hash:
                raise Problem("PASSWORD_REQUIRED", "Sign in with a password before linking Google.")
        elif await _web_owner(conn, flow.session_digest):
            raise Problem("ALREADY_SIGNED_IN", "Sign out before switching accounts.")
        await conn.execute(delete(db.google_flows).where(db.google_flows.c.expires <= time.time()))
        await conn.execute(
            insert(db.google_flows).values(
                digest=db.digest(flow.state),
                expires=time.time() + TTL,
            )
        )
    encrypted = Fernet(db.secret_key()).encrypt(flow.model_dump_json().encode()).decode()
    response.set_cookie(
        COOKIE,
        encrypted,
        max_age=TTL,
        httponly=True,
        samesite="lax",
        secure=flow.redirect_uri.startswith("https://"),
        path=COOKIE_PATH,
    )
    challenge = base64.urlsafe_b64encode(hashlib.sha256(flow.verifier.encode()).digest()).rstrip(b"=")
    params = {
        "response_type": "code",
        "scope": "openid email",
        "client_id": flow.client_id,
        "redirect_uri": flow.redirect_uri,
        "state": flow.state,
        "nonce": flow.nonce,
        "code_challenge": challenge.decode(),
        "code_challenge_method": "S256",
        "prompt": "select_account",
    }
    return {"url": AUTHORIZE + "?" + urlencode(params)}


async def _consume(request: Request) -> Flow:
    try:
        data = Fernet(db.secret_key()).decrypt(request.cookies.get(COOKIE, "").encode(), ttl=TTL)
        flow = Flow.model_validate_json(data)
    except (InvalidToken, ValueError):
        raise Rejected("expired") from None
    states = request.query_params.getlist("state")
    if (
        len(states) != 1
        or not hmac.compare_digest(states[0].encode(), flow.state.encode())
        or flow.redirect_uri != _redirect_uri()
        or flow.client_id != os.environ["GOOGLE_CLIENT_ID"].strip()
    ):
        raise Rejected("expired")
    # Commit consumption before the network exchange, including cancellation and failure.
    async with db.transaction() as conn:
        removed = await conn.execute(
            delete(db.google_flows).where(
                db.google_flows.c.digest == db.digest(flow.state),
                db.google_flows.c.expires > time.time(),
            )
        )
        if removed.rowcount != 1:
            raise Rejected("expired")
    if not hmac.compare_digest(_session(request), flow.session_digest):
        raise Rejected("expired")
    if flow.link_uid and await auth.current_user(request) != flow.link_uid:
        raise Rejected("expired")
    return flow


_key_cache: tuple[float, dict[str, jwt.PyJWK]] = (0, {})


async def _key(client: httpx.AsyncClient, kid: str) -> jwt.PyJWK:
    """Google rotates signing keys. Refresh on a new kid, respecting max-age."""
    global _key_cache
    until, keys = _key_cache
    if kid in keys and time.monotonic() < until:
        return keys[kid]
    response = await client.get(JWKS)
    response.raise_for_status()
    data = response.json()
    if not isinstance(data, dict):
        raise Rejected("unavailable")
    keyset = jwt.PyJWKSet.from_dict(data)
    keys = {
        key.key_id: key
        for key in keyset.keys
        if key.key_type == "RSA" and key.public_key_use == "sig" and key.algorithm_name == "RS256"
    }
    control = response.headers.get("cache-control", "").lower()
    age = re.search(r"\bmax-age=(\d+)", control)
    if age and "no-store" not in control and "no-cache" not in control:
        _key_cache = (time.monotonic() + min(int(age[1]), 86400), keys)
    if kid not in keys:
        raise Rejected("invalid")
    return keys[kid]


async def _exchange(flow: Flow, code: str) -> Identity:
    async with asyncio.timeout(12), httpx.AsyncClient(timeout=8, trust_env=False) as client:
        response = await client.post(
            TOKEN,
            data={
                "code": code,
                "client_id": flow.client_id,
                "client_secret": os.environ["GOOGLE_CLIENT_SECRET"].strip(),
                "code_verifier": flow.verifier,
                "redirect_uri": flow.redirect_uri,
                "grant_type": "authorization_code",
            },
        )
        if response.status_code in {400, 401, 403}:
            raise Rejected("invalid")
        response.raise_for_status()
        # An access token is not needed for sign-in. No Google token is persisted.
        token = response.json()["id_token"]
        header = jwt.get_unverified_header(token)
        kid = header.get("kid")
        if header.get("alg") != "RS256" or not isinstance(kid, str) or not kid:
            raise Rejected("invalid")
        claims = jwt.decode(
            token,
            await _key(client, kid),
            algorithms=["RS256"],
            issuer=ISSUERS,
            audience=flow.client_id,
            options={
                "strict_aud": True,
                "require": ["iss", "sub", "aud", "iat", "exp", "nonce", "email", "email_verified"],
            },
        )
        if (
            claims.get("azp", flow.client_id) != flow.client_id
            or not (claims["email_verified"] is True or claims["email_verified"] == "true")
            or not isinstance(claims["nonce"], str)
            or not hmac.compare_digest(claims["nonce"].encode(), flow.nonce.encode())
        ):
            raise Rejected("invalid")
        return Identity.model_validate(claims)


def _redirect(status: str):
    response = RedirectResponse(
        "/#google=" + status, status_code=303, headers={"Cache-Control": "no-store"}
    )
    response.delete_cookie(
        COOKIE,
        path=COOKIE_PATH,
        httponly=True,
        samesite="lax",
        secure=_redirect_uri().startswith("https://"),
    )
    return response


async def _complete(flow: Flow, identity: Identity):
    email = identity.email.lower()
    async with db.transaction() as conn:
        if flow.link_uid:
            # Re-read both rows under lock after the Google exchange. Logout or
            # a concurrent link must win over a late response for a stale browser.
            user = (
                await conn.execute(
                    select(db.users).where(db.users.c.id == flow.link_uid).with_for_update()
                )
            ).first()
            if (
                not user
                or not user.password_hash
                or await _web_owner(conn, flow.session_digest) != user.id
            ):
                raise Rejected("expired")
            if user.google_sub:
                raise Rejected("conflict")
            if user.email != email:
                raise Rejected("mismatch")
            await conn.execute(
                update(db.users)
                .where(db.users.c.id == user.id)
                .values(
                    google_sub=identity.sub,
                    state={**user.state, "email_verified": True},
                )
            )
            return _redirect("linked")
        if await _web_owner(conn, flow.session_digest):
            raise Rejected("expired")
        # Only sub identifies a returning Google account. A matching email is
        # never sufficient to sign in or to attach a new login method.
        user = (
            await conn.execute(
                select(db.users).where(db.users.c.google_sub == identity.sub).with_for_update()
            )
        ).first()
        if user:
            if user.email != email:
                raise Rejected("mismatch")
            uid, state = user.id, user.state
        else:
            if await conn.scalar(select(db.users.c.id).where(db.users.c.email == email)):
                raise Rejected("conflict")
            uid = db.new_id()
            state = db.initial(auth.Profile(city=flow.city).resolved())
            state["email_verified"] = True
            await conn.execute(
                insert(db.users).values(
                    id=uid,
                    email=email,
                    google_sub=identity.sub,
                    state=state,
                )
            )
        response = _redirect("success")
        await auth.login_cookie(conn, response, uid, email, state)
        return response


@router.get("/callback")
async def callback(request: Request):
    if not enabled():
        return _redirect("disabled")
    try:
        flow = await _consume(request)
        if "error" in request.query_params:
            return _redirect(
                "cancelled" if request.query_params["error"] == "access_denied" else "invalid"
            )
        codes = request.query_params.getlist("code")
        if len(codes) != 1 or not 1 <= len(codes[0]) <= 4096:
            return _redirect("invalid")
        identity = await _exchange(flow, codes[0])
        return await _complete(flow, identity)
    except Rejected as exc:
        return _redirect(exc.args[0])
    except Problem:
        return _redirect("expired")
    except IntegrityError:
        return _redirect("conflict")
    except (httpx.HTTPError, TimeoutError, SQLAlchemyError):
        return _redirect("unavailable")
    except (jwt.PyJWTError, KeyError, TypeError, ValueError, OverflowError):
        return _redirect("invalid")
