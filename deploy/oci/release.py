"""Pull a CI-approved release on the Micro VM. No GitHub or SSH tokens required."""

import json
import os
import re
import subprocess
import time
import urllib.request
from pathlib import Path

ROOT = Path("/opt/twiggygenie")
SRC = ROOT / "src"
REPO = "ManojAbhiram/TwiggyGenie"
REMOTE = f"https://github.com/{REPO}.git"
ORIGIN = "https://twiggygenie-abhiram.run.place"
GIT = ["git", "--git-dir", str(ROOT / "releases.git")]
COMPOSE = ["docker", "compose", "-p", "twiggygenie"]
OVERRIDE = SRC / "compose.override.yaml"
SITE = Path("/etc/nginx/sites-enabled/twiggy-tls")
CURRENT = ROOT / "active-sha"
SHA = re.compile("[0-9a-f]{40}")


def approved(runs, jobs, sha):
    if not runs or not SHA.fullmatch(sha):
        return False
    run = runs[0]
    states = {job["name"]: (job["status"], job["conclusion"]) for job in jobs}
    done = ("completed", "success")
    active = ("in_progress", None)
    return (
        run["path"] == ".github/workflows/checks.yml"
        and run["head_branch"] == "main"
        and run["event"] == "push"
        and run["head_sha"] == sha
        and (run.get("repository") or {}).get("full_name") == REPO
        and (run.get("head_repository") or {}).get("full_name") == REPO
        and (run["status"], run["conclusion"]) == active
        and states.get("checks") == done
        and states.get("deploy") == active
    )


def healthy(data, sha):
    return (
        data.get("status") == "ok"
        and data.get("cities") == 6
        and (
            sha is None
            or (SHA.fullmatch(sha) is not None and data.get("release") == sha)
        )
    )


def read_json(url):
    request = urllib.request.Request(url, headers={"Cache-Control": "no-cache"})
    with urllib.request.urlopen(request, timeout=15) as response:
        return json.load(response)


def run(*args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def output(*args):
    return run(*args, stdout=subprocess.PIPE, text=True).stdout.strip()


def target():
    line = output("git", "ls-remote", "--heads", REMOTE, "refs/heads/main")
    sha, _, ref = line.partition("\t")
    return sha if SHA.fullmatch(sha) and ref == "refs/heads/main" else None


def authorization(sha):
    api = f"https://api.github.com/repos/{REPO}/actions"
    runs = read_json(
        f"{api}/workflows/checks.yml/runs?event=push&branch=main&head_sha={sha}&per_page=1"
    )["workflow_runs"]
    if not runs or runs[0]["status"] != "in_progress":
        return None
    latest = runs[0]
    jobs = read_json(f"{api}/runs/{latest['id']}/jobs?filter=latest")["jobs"]
    if approved(runs, jobs, sha):
        return f"{latest['id']}.{latest['run_attempt']}"
    return None


def build(sha, previous):
    run(*GIT, "fetch", "--no-tags", "--quiet", REMOTE, "refs/heads/main")
    if output(*GIT, "rev-parse", "FETCH_HEAD") != sha:
        raise RuntimeError("Main moved before the build")
    run(*GIT, "merge-base", "--is-ancestor", previous, sha)
    # A new schema may prevent restarting the old image. Require a planned migration.
    run(
        *GIT, "diff", "--exit-code", "--stat", previous, sha, "--", "backend/migrations"
    )
    if output(*GIT, "ls-tree", "--name-only", sha, "--", ".env"):
        raise RuntimeError("Refusing a release containing a tracked .env")
    # Keep the host's .env, admin scripts and Compose files out of the build context.
    with subprocess.Popen(
        [
            *GIT,
            "archive",
            sha,
            "Dockerfile",
            ".dockerignore",
            "frontend",
            "backend",
            "data",
        ],
        stdout=subprocess.PIPE,
    ) as archive:
        run(
            "docker", "build", "-t", f"twiggygenie-app:{sha}", "-", stdin=archive.stdout
        )
        if archive.wait() != 0:
            raise RuntimeError("Could not export the release")


def write(path, contents):
    tmp = path.with_name(f".{path.name}.next")
    tmp.write_text(contents)
    tmp.replace(path)


def ready(base, sha, attempts):
    for _ in range(attempts):
        try:
            data = read_json(base + "/healthz")
            if healthy(data, sha):
                options = read_json(base + "/api/auth/options")
                if (
                    options.get("mail")
                    and options.get("google")
                    and options.get("idle_seconds") == 600
                ):
                    return
        except (OSError, ValueError):
            pass
        time.sleep(3)
    raise RuntimeError(f"Readiness failed on {base} for {sha}")


def restart():
    run(
        *COMPOSE,
        "up",
        "-d",
        "--no-deps",
        "--no-build",
        "--pull",
        "never",
        "--force-recreate",
        "--wait",
        "--wait-timeout",
        "180",
        "app",
    )


def route(config):
    write(SITE, config)
    run("nginx", "-t")
    run("systemctl", "reload", "nginx")


def switch(sha, approval):
    original = OVERRIDE.read_text()
    site = SITE.read_text()
    if "127.0.0.1:8077" not in site or "127.0.0.1:8078" in site:
        raise RuntimeError("Unexpected Nginx upstream")
    candidate = ROOT / "candidate.yaml"
    write(candidate, (ROOT / "release.template").read_text().replace("__SHA__", sha))
    # Use the already installed Compose policy. The newly checked out repository
    # cannot change ports, mounts or the database service on the running host.
    container = output(
        *COMPOSE,
        "-f",
        "compose.yaml",
        "-f",
        str(candidate),
        "run",
        "-d",
        "-T",
        "--rm",
        "--no-deps",
        "--pull",
        "never",
        "-p",
        "127.0.0.1:8078:8077",
        "-e",
        "TWIGGY_RELEASE_SHA=",
        "app",
        "python",
        "-m",
        "app",
    )
    try:
        # Only the permanent container can report the release to GitHub.
        ready("http://127.0.0.1:8078", None, 35)
        if target() != sha or authorization(sha) != approval:
            raise RuntimeError(
                "The exact main commit or the active deployment job changed"
            )
        try:
            route(site.replace("127.0.0.1:8077", "127.0.0.1:8078"))
            write(OVERRIDE, candidate.read_text())
            restart()
            ready("http://127.0.0.1:8077", sha, 4)
            route(site)
            ready(ORIGIN, sha, 5)
            write(CURRENT, sha + "\n")
        except Exception:
            print("Restoring the previous application image", flush=True)
            write(OVERRIDE, original)
            try:
                restart()
            finally:
                route(site)
            raise
    finally:
        subprocess.run(["docker", "stop", "-t", "15", container], check=False)


def main():
    os.chdir(SRC)
    previous = CURRENT.read_text().strip()
    if not SHA.fullmatch(previous):
        raise RuntimeError("Invalid installed revision")
    sha = target()
    if not sha or sha == previous:
        return
    approval = authorization(sha)
    if not approval:
        return
    attempted = ROOT / "last-promotion"
    if attempted.exists() and attempted.read_text().strip() == approval:
        return
    print(f"Building {sha} from GitHub Actions run {approval}", flush=True)
    build(sha, previous)
    write(attempted, approval + "\n")
    switch(sha, approval)
    print(f"Activated {sha}", flush=True)


if __name__ == "__main__":
    main()
