"""Account-specific assistant settings, capability checks and usage accounting."""

import asyncio
import os
import time
from collections import Counter
from typing import Annotated, Literal
from uuid import uuid4

from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from app.auth import current_user
from app.db import locked, reserve_tokens, secret_key, snapshot
from app.errors import Problem
from app.services.commerce import invalidate

from .providers import GROQ_MODEL, VENDORS, Exchange, Route, list_models

router = APIRouter(prefix="/api/me/ai", tags=["Assistant"])
User = Annotated[str, Depends(current_user)]
ModelID = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,126}$")]
_busy: Counter = Counter()


class Revision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=0, strict=True)


class Connection(Revision):
    key: SecretStr = Field(min_length=8, max_length=1024)


class ModelTest(Revision):
    model: ModelID


class Preference(Revision):
    mode: Literal["hosted", "personal"]
    provider: str | None = None
    model: ModelID | None = None
    style: Literal["concise", "balanced", "detailed"] = "balanced"
    language: Literal["english", "hinglish"] = "english"


def _hosted() -> tuple[str, str]:
    vendor = os.getenv("AI_DEFAULT_PROVIDER", "builtin").strip().lower() or "builtin"
    if vendor == "groq":
        if os.getenv("GROQ_API_KEY", "").strip() or os.getenv("AI_DEFAULT_KEY", "").strip():
            return vendor, GROQ_MODEL
        return "builtin", "Genie Local"
    if vendor == "builtin":
        return "builtin", "Genie Local"
    return vendor, os.getenv("AI_DEFAULT_MODEL", "")


def _enabled(provider):
    enabled = os.getenv("AI_PERSONAL_PROVIDERS", ",".join(VENDORS)).lower().split(",")
    return provider in {p.strip() for p in enabled} and provider in VENDORS


def _provider(name: str):
    if not _enabled(name):
        raise Problem(
            "PROVIDER_DISABLED", "This provider is unavailable. Choose an enabled connection.", 400
        )


def _config(state, revision: int | None = None):
    config = state.setdefault(
        "ai",
        {"revision": 0, "connections": {}, "mode": "hosted", "style": "balanced", "language": "english"},
    )
    if revision is not None and config["revision"] != revision:
        raise Problem("STALE_SETTINGS", "Your settings have changed. Refresh and try again.")
    return config


def _connection(cfg, provider: str):
    if provider not in cfg["connections"]:
        raise Problem("NO_CONNECTION", "Save a connection first.", 404)
    return cfg["connections"][provider]


def _decrypt(version):
    try:
        return Fernet(secret_key()).decrypt(version["ciphertext"].encode()).decode()
    except (InvalidToken, ValueError):
        raise Problem("KEY_UNAVAILABLE", "Reconnect this provider before using it.", 503) from None


def _reset_chat(state):
    invalidate(state)
    state.update(conversation_id=str(uuid4()), messages=[], agent={}, turn_id=None)


def safe_settings(state):
    cfg = _config(state)
    hosted, default = _hosted()
    connections = []
    for name, entry in cfg["connections"].items():
        latest = entry.get("pending") or entry.get("active")
        connections.append(
            {
                "id": name,
                "provider": name,
                "suffix": latest["suffix"],
                "active_suffix": (entry.get("active") or {}).get("suffix"),
                "status": latest["status"],
                "verified_model": latest.get("verified_model"),
                "last_test": latest.get("last_test"),
                "error": latest.get("error"),
                "tested_model": latest.get("tested_model"),
            }
        )
    return {
        "revision": cfg["revision"],
        "mode": cfg["mode"],
        "conversation_id": state["conversation_id"],
        "style": cfg["style"],
        "language": cfg["language"],
        "hosted": {"provider": hosted, "model": default},
        "provider": cfg["provider"] if cfg["mode"] == "personal" else hosted,
        "model": cfg["model"] if cfg["mode"] == "personal" else default,
        "providers": [
            {
                "id": name,
                "name": vendor.name,
                "models": list_models(name),
                "enabled": _enabled(name),
                "reason": None if _enabled(name) else "Disabled on this server",
            }
            for name, vendor in VENDORS.items()
        ],
        "connections": connections,
        "usage": list(state.get("usage", {}).values()),
    }


def resolve_route(state, evaluation: bool = False) -> Route:
    cfg = _config(state)
    if evaluation or cfg["mode"] == "hosted":
        provider, model = _hosted()
        key = os.getenv("AI_DEFAULT_KEY", "").strip()
        if provider == "groq":
            key = os.getenv("GROQ_API_KEY", "").strip() or key
        if provider != "builtin" and (not key or not model or provider not in VENDORS):
            raise Problem(
                "HOSTED_UNAVAILABLE",
                "The hosted connection is not configured. Use the menu or choose another provider.",
                503,
            )
        return Route(provider, model, key, "evaluation" if evaluation else "hosted", cfg["revision"])
    provider = cfg["provider"]
    _provider(provider)
    active = _connection(cfg, provider).get("active")
    if not active or cfg["credential"] != active["id"]:
        raise Problem("NO_CONNECTION", "Reconnect the current model or select the included option.")
    return Route(provider, cfg["model"], _decrypt(active), "personal", cfg["revision"], active["id"])


def _validate_pin(state, route, turn_id, conversation_id, attempt):
    cfg = _config(state)
    if attempt:
        entry = _connection(cfg, route.provider)
        version = entry.get("pending") or entry.get("active")
        if entry.get("attempt") != attempt or version["id"] != route.credential:
            raise Problem("STALE_TEST", "A newer connection or check has replaced this test.")
    elif turn_id != state.get("turn_id") or conversation_id != state["conversation_id"]:
        raise Problem("STALE_TURN", "The chat changed. Refresh before continuing.")
    elif route.payer == "personal":
        active = _connection(cfg, route.provider).get("active")
        if not active or active["id"] != route.credential:
            raise Problem("NO_CONNECTION", "The provider connection changed. Start a new request.")


class Meter:
    """Reserve before a paid call and reject late replies. No DB lock spans the network wait."""

    def __init__(self, uid, *, conversation_id=None, turn_id=None, attempt=None):
        self.uid = uid
        self.conversation_id = conversation_id
        self.turn_id = turn_id
        self.attempt = attempt
        self.calls = 0
        self.tokens = 0

    def validate(self, state, route):
        _validate_pin(state, route, self.turn_id, self.conversation_id, self.attempt)

    async def __call__(self, exchange: Exchange, work):
        route = exchange.route
        waiting = True
        claimed = False
        try:
            self.validate(await snapshot(self.uid), route)
            if self.calls >= 4 or _busy.total() >= 8 or _busy[self.uid] >= 2:
                raise Problem(
                    "PROVIDER_BUSY",
                    "Model capacity is busy. Try again in a minute or use the menu.",
                    429,
                )
            _busy[self.uid] += 1
            claimed = True
            if route.payer in {"hosted", "evaluation"}:
                await reserve_tokens(route.payer, 8192)
            self.calls += 1
            waiting = False
            at = time.time()
            outcome = "interrupted"
            exchange.tokens = 0
            try:
                value = await work
                outcome = "ok"
            except Problem as exc:
                outcome = exc.code
                raise
            finally:
                self.tokens += exchange.tokens
                async with locked(self.uid) as state:
                    operation = "test" if self.attempt else "order"
                    key = f"{route.provider}/{route.model}/{route.payer}/{operation}"
                    record = state.setdefault("usage", {}).setdefault(
                        key,
                        {
                            "provider": route.provider,
                            "model": route.model,
                            "operation": operation,
                            "payer": route.payer,
                            "calls": 0,
                            "tokens": 0,
                            "cost": None,
                        },
                    )
                    record["calls"] += 1
                    record["tokens"] += exchange.tokens
                    record.update(
                        last_outcome=outcome, last_at=at, latency_ms=int((time.time() - at) * 1000)
                    )
            self.validate(state, route)
            return value
        finally:
            if waiting:
                work.close()
            if claimed:
                _busy[self.uid] -= 1
                if not _busy[self.uid]:
                    del _busy[self.uid]


@router.get("")
async def get_settings(uid: User):
    return safe_settings(await snapshot(uid))


@router.get("/usage")
async def get_usage(uid: User):
    return {"usage": list((await snapshot(uid)).get("usage", {}).values())}


@router.put("/connections/{provider}")
async def save_key(provider: str, body: Connection, uid: User):
    _provider(provider)
    key = body.key.get_secret_value().strip()
    if not key.isascii() or not key.isprintable() or " " in key or len(key) < 8:
        raise Problem("INVALID_KEY", "Paste a complete API key without spaces.", 422)
    async with locked(uid) as state:
        cfg = _config(state, body.revision)
        entry = cfg["connections"].setdefault(provider, {})
        entry.pop("attempt", None)
        entry["pending"] = {
            "id": str(uuid4()),
            "ciphertext": Fernet(secret_key()).encrypt(key.encode()).decode(),
            "suffix": key[-4:],
            "status": "saved",
        }
        cfg["revision"] += 1
        return safe_settings(state)


@router.get("/connections/{provider}/models")
async def candidates(provider: str, uid: User):
    _provider(provider)
    entry = _connection(_config(await snapshot(uid)), provider)
    latest = entry.get("pending") or entry["active"]
    return {
        "provider": provider,
        "models": list_models(provider),
        "verified_model": latest.get("verified_model"),
        "source": "shortlist",
        "requires_test": True,
    }


@router.post("/connections/{provider}/test")
async def test_model(provider: str, body: ModelTest, uid: User):
    _provider(provider)
    attempt = str(uuid4())
    async with locked(uid) as state:
        cfg = _config(state, body.revision)
        entry = _connection(cfg, provider)
        latest = entry.get("pending") or entry["active"]
        recent = [t for t in state.get("connection_tests", []) if time.time() - t < 60]
        if len(recent) >= 6:
            raise Problem("TEST_LIMIT", "Wait a minute before testing another model.", 429)
        state["connection_tests"] = recent + [time.time()]
        entry["attempt"] = attempt
        route = Route(provider, body.model, _decrypt(latest), "personal", cfg["revision"], latest["id"])
    meter = Meter(uid, attempt=attempt)
    error = None
    try:
        async with asyncio.timeout(27):
            await Exchange(route).check_model(meter)
    except Problem as exc:
        error = exc
    except TimeoutError:
        error = Problem("PROVIDER_TIMEOUT", "The connection timed out. Test again later.", 504)
    async with locked(uid) as state:
        meter.validate(state, route)
        cfg = _config(state)
        entry = _connection(cfg, provider)
        latest = entry.get("pending") or entry["active"]
        latest.update(
            status="failed" if error else "verified",
            last_test=time.time(),
            error=error.code if error else None,
            verified_model=None if error else body.model,
            tested_model=body.model,
        )
        cfg["revision"] += 1
        entry.pop("attempt", None)
    if error:
        raise error
    return safe_settings(state)


@router.patch("")
async def apply_settings(body: Preference, uid: User):
    async with locked(uid) as state:
        cfg = _config(state, body.revision)
        if body.mode == "personal":
            _provider(body.provider)
            entry = _connection(cfg, body.provider)
            selected = entry.get("pending") or entry["active"]
            if entry.get("attempt") or not body.model or selected.get("verified_model") != body.model:
                raise Problem(
                    "MODEL_UNVERIFIED", "Test this key and model successfully before applying them."
                )
            entry["active"] = selected
            entry.pop("pending", None)
            cfg.update(credential=selected["id"], provider=body.provider, model=body.model)
        cfg.update(
            mode=body.mode, style=body.style, language=body.language, revision=cfg["revision"] + 1
        )
        _reset_chat(state)
        return safe_settings(state)


@router.delete("/connections/{provider}")
async def disconnect(provider: str, revision: int, uid: User):
    async with locked(uid) as state:
        cfg = _config(state, revision)
        _connection(cfg, provider)
        del cfg["connections"][provider]
        if cfg["mode"] == "personal" and cfg.get("provider") == provider:
            _reset_chat(state)
        cfg["revision"] += 1
        return safe_settings(state)
