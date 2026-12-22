import logging
import os
import re
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError
from sqlalchemy import text
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.routing import Route

from . import auth, db, google, mail, notifications, recovery, seed
from .agent import settings
from .api import chat, commerce, groups, recommendations
from .errors import Problem
from .mcp_server import server

log = logging.getLogger(__name__)
mcp, transport = server.build()


@asynccontextmanager
async def lifespan(app):
    db.secret_key()
    await seed.load()
    try:
        async with mcp.session_manager.run(), notifications.worker():
            yield
    finally:
        await db.engine.dispose()


app = FastAPI(title="Twiggy Genie", lifespan=lifespan, version="1.0.0")
public = os.getenv("PUBLIC_URL", "").rstrip("/")
if db.PRODUCTION and not public.startswith("https://"):
    raise RuntimeError("Production requires an HTTPS PUBLIC_URL.")
app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=["localhost", "127.0.0.1", "testserver", "::1"]
    + ([urlsplit(public).hostname] if public else []),
)


@app.exception_handler(Problem)
async def problem(request, exc):
    return JSONResponse(exc.body(), status_code=exc.status)


@app.exception_handler(RequestValidationError)
@app.exception_handler(ValidationError)
async def invalid(request, exc):
    fields = [".".join(map(str, e["loc"])).removeprefix("body.") for e in exc.errors()[:5]]
    message = "Check " + (", ".join(fields) or "your request") + " and try again."
    return await problem(request, Problem("VALIDATION_ERROR", message, 422, fields=fields))


class Boundary:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"] == "/mcp":
            return await self.app(scope, receive, send)
        req = Request(scope, receive)
        if req.method not in ("HEAD", "GET", "OPTIONS"):
            source = req.headers.get("origin")
            if source and source not in {str(req.base_url).rstrip("/"), public}:
                return await JSONResponse(
                    {"code": "ORIGIN", "message": "Use the application origin."}, 403
                )(scope, receive, send)
            parts = []
            size = 0
            async for chunk in req.stream():
                size += len(chunk)
                if size > 65536:
                    return await JSONResponse(
                        {"code": "TOO_LARGE", "message": "Use a smaller request."}, 413
                    )(scope, receive, send)
                parts.append(chunk)

            async def buffered():
                if parts:
                    body = b"".join(parts)
                    parts.clear()
                    return {"type": "http.request", "body": body, "more_body": False}
                return await receive()
        else:
            buffered = receive

        async def secure(msg):
            if msg["type"] == "http.response.start":
                msg["headers"].extend(
                    [
                        (b"x-content-type-options", b"nosniff"),
                        (b"x-frame-options", b"DENY"),
                        (b"referrer-policy", b"no-referrer"),
                    ]
                )
                if scope["path"].startswith("/api") or scope["path"] == "/healthz":
                    msg["headers"].append((b"cache-control", b"no-store"))
            await send(msg)

        await self.app(scope, buffered, secure)


app.add_middleware(Boundary)
for mod in [auth, recovery, google, commerce, settings, chat, groups, recommendations]:
    app.include_router(mod.router)


@app.get("/api/auth/options", tags=["Account"])
async def auth_options():
    return {"mail": mail.enabled(), "google": google.enabled(), "idle_seconds": auth.IDLE_SECONDS}


@app.get("/api/mcp/tools", tags=["Commerce"])
async def tool_schemas():
    return {"tools": [t.model_dump(by_alias=True, exclude_none=True) for t in server.tools]}


@app.get("/healthz")
async def health():
    async with db.engine.connect() as conn:
        await conn.execute(text("SELECT 1"))
    payload = {"status": "ok", "cities": len(seed.cities), "version": "1.0.0"}
    release = os.getenv("TWIGGY_RELEASE_SHA", "")
    if re.fullmatch(r"[0-9a-f]{40}", release):
        payload["release"] = release
    return payload


class Endpoint:
    async def __call__(self, scope, receive, send):
        await transport(scope, receive, send)


app.router.routes.append(Route("/mcp", Endpoint(), methods=["GET", "POST", "DELETE"]))
static = db.BASE / "backend" / "app" / "static"
if not (static / "index.html").exists():
    static = db.BASE / "frontend" / "dist"
for path in ("assets", "food"):
    app.mount("/" + path, StaticFiles(directory=static / path, check_dir=False), name=path)


@app.get("/{path:path}", include_in_schema=False)
async def ui(path: str):
    if path.startswith(("api/", "mcp/")):
        raise Problem("NOT_FOUND", "Unknown endpoint.", 404)
    if (
        path
        and "/" not in path
        and path.endswith((".svg", ".ico", ".png", ".webmanifest", ".woff2"))
        and (static / path).is_file()
    ):
        return FileResponse(static / path)
    if not (static / "index.html").exists():
        raise Problem("BUILD_REQUIRED", "Run npm run build in frontend.", 503)
    return FileResponse(static / "index.html", headers={"Cache-Control": "no-cache"})
