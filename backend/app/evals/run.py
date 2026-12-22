"""Trusted evaluation CLI. Run beside the application with its database and loopback MCP."""

import argparse
import asyncio
import hashlib
import json
import os
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from .. import auth, db
from ..agent.settings import resolve_route
from ..errors import Problem
from .checks import Oracle, supplemental_cases
from .report import save, summarize, write_summary
from .scenario import journey


class Stop(Exception):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def parse(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default=os.getenv("TWIGGY_BASE_URL", "http://127.0.0.1:8077"))
    parser.add_argument(
        "--case",
        dest="ids",
        type=int,
        action="append",
        help="Select an original case ID. Repeat for more cases.",
    )
    parser.add_argument(
        "--limit", type=int, default=40, help="Number of selected cases per arm, 1 to 40."
    )
    parser.add_argument("--arm", choices=("agent", "baseline", "both"), default="agent")
    parser.add_argument(
        "--supplemental",
        action="store_true",
        help="Also run four separately scored scenarios for approvals, injection and quantity.",
    )
    parser.add_argument(
        "--output", type=Path, help="New .json report path. Also writes an adjacent .md summary."
    )
    parser.add_argument(
        "--resume", action="store_true", help="Continue the same --output with identical options."
    )
    parser.add_argument("--json", action="store_true", help="Print a machine-readable summary.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--dry-run",
        action="store_true",
        help="Check fixtures and settings without any network or database calls.",
    )
    mode.add_argument(
        "--live",
        action="store_true",
        help="Permit configured hosted inference against the evaluation allowance.",
    )
    return parser.parse_args(argv)


def origin(value):
    raw = value.rstrip("/")
    u = urlsplit(raw)
    if (
        u.scheme not in {"http", "https"}
        or not u.hostname
        or u.path
        or u.query
        or u.fragment
        or u.username is not None
        or u.password is not None
        or u.port == 0
    ):
        raise Stop(2, "Use an HTTP(S) server origin without credentials or a path.")
    if u.hostname not in {"127.0.0.1", "localhost", "::1"} and (
        u.scheme != "https" or raw != os.getenv("PUBLIC_URL", "").rstrip("/")
    ):
        raise Stop(2, "Use loopback or the configured public HTTPS origin.")
    return raw


def release_id():
    root = Path(__file__).resolve().parents[1]
    stamp = hashlib.sha256()
    for path in sorted(root.rglob("*.py")):
        stamp.update(path.relative_to(root).as_posix().encode())
        stamp.update(path.read_bytes())
    return stamp.hexdigest()


def configure(opts, oracle):
    ids = opts.ids or list(oracle.intents)
    if (
        len(ids) != len(set(ids))
        or any(k not in oracle.intents for k in ids)
        or not 1 <= opts.limit <= 40
    ):
        raise Stop(2, "Choose distinct supplied case IDs and a limit between 1 and 40.")
    arms = ["agent", "baseline"] if opts.arm == "both" else [opts.arm]
    base = origin(opts.base_url)
    provider, model = "builtin", "Baseline only"
    if "agent" in arms:
        route = resolve_route({}, evaluation=True)
        provider, model = route.provider, route.model
        if provider != "builtin":
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,126}", model):
                raise Stop(2, "Check the hosted model configuration.")
            if not opts.live and not opts.dry_run:
                raise Stop(3, "Paid inference is disabled. Set an allowance and use --live explicitly.")
            if opts.live and int(os.getenv("EVAL_TOKEN_BUDGET", "0")) < 16384:
                raise Stop(
                    3,
                    "Set EVAL_TOKEN_BUDGET to at least 16384 for one two-call turn before using --live.",
                )
    if opts.resume and not opts.output:
        raise Stop(2, "Use --resume with the same --output report.")
    if opts.output and opts.output.suffix.lower() != ".json":
        raise Stop(2, "Choose a new .json file for --output.")
    if (
        opts.output
        and not opts.resume
        and (opts.output.exists() or opts.output.with_suffix(".md").exists())
    ):
        raise Stop(2, "Choose a fresh output file or use --resume.")
    fingerprint = hashlib.sha256(
        json.dumps([oracle.restaurants, oracle.dishes, oracle.intents], sort_keys=True).encode()
    ).hexdigest()
    return {
        "release": release_id(),
        "fixtures": fingerprint,
        "ids": ids[: opts.limit],
        "supplemental": opts.supplemental,
        "arms": arms,
        "provider": provider,
        "model": model,
        "live": opts.live,
        "base_url": base,
        "script": "first-choice-v2",
        "clock": os.getenv("TWIGGY_MINUTE_SECONDS", "60"),
    }


def open_run(path, config, resume):
    if resume:
        if not path.is_file():
            raise Stop(2, "Resume requires an existing JSON report.")
        data = json.loads(path.read_text("utf-8"))
        if data.get("config") != config:
            raise Stop(2, "Release, model, fixtures or run options changed. Choose a new output path.")
        if data.get("pending"):
            raise Stop(
                4,
                "Uncertain write or inference in this report. Reconcile the recorded operation before a new run.",
            )
        return data
    if path.exists() or path.with_suffix(".md").exists():
        raise Stop(2, "Choose a fresh output file or use --resume.")
    path.parent.mkdir(parents=True, exist_ok=True)
    run = {
        "run_id": str(uuid4()),
        "started_at": datetime.now(UTC).isoformat(),
        "config": config,
        "cases": [],
        "pending": None,
    }
    if config.get("supplemental"):
        run["supplemental_cases"] = []
    with path.open("x", encoding="utf-8") as handle:
        json.dump(run, handle)
    return run


async def verify_database(oracle):
    async with db.engine.connect() as conn:
        for table, raw in ((db.restaurants, oracle.restaurants), (db.dishes, oracle.records)):
            rows = await conn.scalars(select(table.c.data))
            if {row["id"]: row for row in rows} != raw:
                raise Stop(
                    3,
                    "Catalogue differs from the supplied fixtures. Verify the release and seed before running.",
                )


async def evaluate(opts, config, oracle, path):
    if urlsplit(config["base_url"]).hostname in {"localhost", "127.0.0.1", "::1"}:
        os.environ["MCP_URL"] = config["base_url"] + "/mcp"
    await verify_database(oracle)
    run = open_run(path, config, opts.resume)
    cases = {i: oracle.intents[i] for i in config["ids"]}
    extra = supplemental_cases(oracle.intents) if config["supplemental"] else {}
    settled = {(r["id"], r["arm"]) for r in run["cases"] + run.get("supplemental_cases", [])}
    try:
        async with httpx.AsyncClient(base_url=config["base_url"], timeout=15, trust_env=False) as client:
            for case_id, case in (cases | extra).items():
                for arm in config["arms"]:
                    if (case_id, arm) in settled:
                        continue

                    def mark(operation, ident=case_id, branch=arm):
                        op = str(uuid4())
                        run["pending"] = {
                            "id": ident,
                            "arm": branch,
                            "operation": operation,
                            "reference": op,
                        }
                        save(path, run)
                        return op

                    mark("create_user")
                    try:
                        response = await client.post("/api/eval/token", json=case["profile"])
                    except httpx.ConnectError:
                        run["pending"] = None
                        raise Stop(
                            3, "Cannot reach /api/eval/token. Check the service origin."
                        ) from None
                    if response.status_code >= 500:
                        raise Stop(
                            4, "Token issuance may have committed. Check the server before trying again."
                        )
                    if response.status_code != 200:
                        run["pending"] = None
                        raise Stop(
                            3,
                            f"Token issuance returned HTTP {response.status_code}. Check origin and rate limits.",
                        )
                    raw = response.json().get("token")
                    run["pending"] = None
                    if not isinstance(raw, str) or not raw:
                        raise Stop(3, "The evaluation token response was invalid.")
                    uid = await auth.resolve(raw, ("eval",))
                    row = await journey(uid, case, arm, oracle, mark)
                    if row.get("failure") in {
                        "STREAM_INTERRUPTED",
                        "TURN_TIMEOUT",
                        "TOOL_UNAVAILABLE",
                        "TURN_FAILED",
                        "PROVIDER_OFFLINE",
                    }:
                        raise Stop(
                            4,
                            "A turn may have committed. Check the outstanding operation before retrying.",
                        )
                    if case_id in extra:
                        run["supplemental_cases"].append(row)
                    else:
                        run["cases"].append(row)
                    run["pending"] = None
                    save(path, run)
                    if not opts.json:
                        print(
                            f"{case_id:2} {arm:8} {row['status']:11} {row.get('outcome', 'error')} {row['duration_ms']} ms",
                            flush=True,
                        )
                    if row.get("failure") in {
                        "QUOTA_EXCEEDED",
                        "PROVIDER_QUOTA",
                        "PROVIDER_AUTH",
                        "HOSTED_UNAVAILABLE",
                        "PROVIDER_UNAVAILABLE",
                    }:
                        raise Stop(
                            3,
                            "Inference unavailable. Check provider configuration, allowance and the last recorded case.",
                        )
    except (httpx.HTTPError, SQLAlchemyError) as exc:
        if run["pending"]:
            raise Stop(
                4, "Interrupted operation. Reconcile the recorded request before retrying."
            ) from exc
        raise
    finally:
        summarize(run, cases, extra)
        save(path, run)
        write_summary(path, run)
    return run


async def cli(opts):
    oracle = Oracle(db.BASE / "data")
    config = configure(opts, oracle)
    if opts.dry_run:
        print(json.dumps({"dry_run": True, "network_calls": 0, **config}))
        return 0
    path = opts.output or (db.BASE / "reports") / f"evaluation-{datetime.now(UTC):%Y%m%d-%H%M%S}.json"
    try:
        run = await evaluate(opts, config, oracle, path)
    finally:
        await db.engine.dispose()
    result = {"output": str(path), "metrics": run["metrics"]}
    if opts.supplemental:
        result["supplemental_metrics"] = run["supplemental_metrics"]
    print(json.dumps(result, indent=None if opts.json else 2))
    return int(
        any(r["status"] == "failed" for r in run["cases"])
        or any(r["status"] != "passed" for r in run.get("supplemental_cases", []))
    )


def main(argv=None):
    try:
        return asyncio.run(cli(parse(argv)))
    except Stop as exc:
        print(str(exc), file=sys.stderr)
        return exc.code
    except Problem as exc:
        print(
            f"{exc.code}. Verify the local service, database identity and model setup.", file=sys.stderr
        )
        return 3
    except (SQLAlchemyError, httpx.HTTPError):
        print("A dependency is unavailable. Verify service and database access.", file=sys.stderr)
        return 3
    except (ValueError, KeyError, OSError):
        print(
            "Invalid input. Verify the origin, fixtures, writable report path and environment.",
            file=sys.stderr,
        )
        return 2
    except KeyboardInterrupt:
        print("Interrupted. Check the pending operation in the report before resuming.", file=sys.stderr)
        return 4


if __name__ == "__main__":
    sys.exit(main())
