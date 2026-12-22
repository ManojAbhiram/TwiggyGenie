"""Run reproducible checks without using the developer's accounts, model keys or database."""

import argparse
import asyncio
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

import httpx
import uvicorn
from cryptography.fernet import Fernet

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
PYTHON = sys.executable


def run(*args, cwd=ROOT, timeout=360):
    print(f"\n> {' '.join(map(str, args))}", flush=True)
    subprocess.run(args, cwd=cwd, check=True, timeout=timeout)


def port():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


@contextmanager
def database(work, binaries):
    if not binaries:
        yield "sqlite+aiosqlite:///" + (work / "checks.sqlite").as_posix()
        return
    suffix = ".exe" if os.name == "nt" else ""
    private = work / "db"
    password_file = work / "password"
    password = secrets.token_urlsafe(32)
    password_file.write_text(password + "\n", encoding="ascii")
    run(
        binaries / ("initdb" + suffix),
        "-D",
        private,
        "--locale=C",
        "-E",
        "UTF8",
        "-A",
        "scram-sha-256",
        "-U",
        "verifier",
        "--pwfile",
        password_file,
    )
    pg = [binaries / ("pg_ctl" + suffix), "-D", private, "-w"]
    db_port = port()
    options = f"-p {db_port} -h 127.0.0.1"
    if os.name != "nt":
        options += " -c unix_socket_directories=''"
    run(*pg, "-l", work / "postgres.log", "-o", options, "start")
    try:
        yield f"postgresql+psycopg://verifier:{password}@127.0.0.1:{db_port}/postgres"
    finally:
        run(*pg, "-m", "fast", "stop")


@contextmanager
def local_app():
    """Use an owned thread and graceful shutdown so Windows releases database handles."""
    http_port = port()
    base = f"http://127.0.0.1:{http_port}"
    os.environ.update(MCP_URL=base + "/mcp", PORT=str(http_port))
    sys.path.insert(0, str(BACKEND))
    config = uvicorn.Config(
        "app.main:app",
        host="127.0.0.1",
        port=http_port,
        access_log=False,
        timeout_graceful_shutdown=5,
    )
    server = uvicorn.Server(config)

    def serve():
        loop = asyncio.SelectorEventLoop if sys.platform == "win32" else None
        asyncio.run(server.serve(), loop_factory=loop)

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 45
        while not server.started:
            if not thread.is_alive() or time.monotonic() >= deadline:
                raise RuntimeError("The isolated app did not become ready.")
            time.sleep(0.1)
        yield base
    finally:
        server.should_exit = True
        thread.join(timeout=20)
        if thread.is_alive():
            raise RuntimeError("The test service did not stop.")


def quality_checks():
    npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
    if not npm:
        raise RuntimeError("Install Node.js and npm first.")
    targets = [
        "backend",
        "examples",
        "frontend/tests",
        "scripts",
        "deploy/oci/release.py",
    ]
    run(PYTHON, "-m", "ruff", "check", *targets)
    run(PYTHON, "-m", "ruff", "format", "--check", *targets)
    run(PYTHON, "-m", "unittest", "discover", "-s", "scripts")
    run(npm, "--prefix", "frontend", "run", "format:check")
    run(npm, "--prefix", "frontend", "test")
    run(npm, "--prefix", "frontend", "run", "build")
    run(PYTHON, "-m", "pytest", "-q", "--tb=short")
    run(PYTHON, "-m", "app.evals.run", "--arm", "both", "--dry-run", cwd=BACKEND)


def demo():
    """Issue one disposable login for manual review. Never touch the regular app."""
    if not (ROOT / "frontend/dist/index.html").is_file():
        raise SystemExit("Build the client first with npm --prefix frontend run build.")
    run(PYTHON, "-m", "alembic", "upgrade", "head", cwd=BACKEND)
    run(PYTHON, "-m", "app.seed", cwd=BACKEND)
    with local_app() as base:
        credentials = {
            "email": "reviewer@example.test",
            "password": secrets.token_urlsafe(16),
        }
        with httpx.Client(base_url=base, trust_env=False, timeout=20) as client:
            profile = {
                **credentials,
                "address": "Sample street",
                "diet": "veg",
                "allergens": ["peanut"],
                "city": "Bengaluru",
            }
            client.post("/api/auth/register", json=profile).raise_for_status()
            client.cookies.clear()
            client.post("/api/auth/login", json=credentials).raise_for_status()
            client.get("/api/cart").raise_for_status()
        print(f"\nTemporary review app  {base}")
        print(f"Email                 {credentials['email']}")
        print(f"Temporary password    {credentials['password']}")
        try:
            input("\nPress Enter to stop the review app and discard its test data. ")
        except (EOFError, KeyboardInterrupt):
            pass


def release_checks(args, work):
    for script in (
        "frontend/tests/voice.py",
        "frontend/tests/recommendations.py",
        "frontend/tests/meal_limits.py",
        "frontend/tests/accounts.py",
        "backend/tests/group_smoke.py",
    ):
        run(PYTHON, script)
    with database(work, args.postgres_bin) as url:
        os.environ["DATABASE_URL"] = url
        run(PYTHON, "-m", "alembic", "upgrade", "head", cwd=BACKEND)
        for _ in range(2):
            run(PYTHON, "-m", "app.seed", cwd=BACKEND)
        with local_app() as base:
            origin = ["--base-url", base]
            run(PYTHON, "examples/first_order.py", *origin, "--preview")
            run(PYTHON, "backend/tests/browser_smoke.py", *origin)
            run(PYTHON, "frontend/tests/checkout.py", *origin)
            run(PYTHON, "backend/tests/catalogue_load.py", *origin)
            if args.inspector:
                run(PYTHON, "backend/tests/inspector.py", *origin)
            output = (
                ROOT
                / "artifacts"
                / datetime.now(UTC).strftime("check-%Y%m%d-%H%M%S")
                / "local.json"
            )
            run(
                PYTHON,
                "-m",
                "app.evals.run",
                *origin,
                "--arm",
                "both",
                "--limit",
                "40",
                "--supplemental",
                "--output",
                output,
                cwd=BACKEND,
            )
            print(f"Evaluation report saved to {output.with_suffix('.md')}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument(
        "--demo",
        action="store_true",
        help="Start a private local app with one temporary test login.",
    )
    modes.add_argument(
        "--full",
        action="store_true",
        help="Add browser, catalogue and evaluation checks.",
    )
    parser.add_argument(
        "--postgres-bin",
        type=Path,
        help="Create a temporary PostgreSQL cluster using this bin directory.",
    )
    parser.add_argument(
        "--inspector",
        action="store_true",
        help="Also exercise every tool with the locally installed MCP Inspector.",
    )
    args = parser.parse_args()
    if not args.full and (args.postgres_bin or args.inspector):
        parser.error("--postgres-bin and --inspector require --full")
    scratch = ROOT / ".local"
    scratch.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch, prefix="verification-") as name:
        work = Path(name)
        os.environ.update(
            APP_ENV="test",
            PYTHON_DOTENV_DISABLED="1",
            SMTP_HOST="",
            GOOGLE_CLIENT_ID="",
            GOOGLE_CLIENT_SECRET="",
            PUBLIC_URL="",
            HOST="127.0.0.1",
            PYTHONIOENCODING="utf-8",
            AI_DEFAULT_PROVIDER="builtin",
            AI_DEFAULT_MODEL="",
            AI_DEFAULT_KEY="",
            AI_ENCRYPTION_KEY=Fernet.generate_key().decode(),
            AI_TOKEN_BUDGET="0",
            EVAL_TOKEN_BUDGET="0",
            TWIGGY_WEATHER="0",
            TWIGGY_MINUTE_SECONDS="60",
            DATABASE_URL="sqlite+aiosqlite:///" + (work / "unit.sqlite").as_posix(),
        )
        if args.demo:
            demo()
            return
        quality_checks()
        if args.full:
            release_checks(args, work)
    print("All requested checks passed.")


if __name__ == "__main__":
    main()
