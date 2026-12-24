"""How fast the web app's pages are, from the repository root:

    python apps/agent/scripts/load/pages.py [--runs 3] [--only today approvals]

A production build of the web app against compose.load.yaml's api, signed in
with a token from fake.py, over a workspace holding the demo's rows. No real
account or model is touched. For each page: the server's time to the first
byte and to the whole document (median of 20), then Lighthouse with its
default mobile throttling (median of --runs).

The stack has no Supabase Realtime, so approvals and runs try to connect and
fail, which measures a little slower than a connection that works. And a
laptop's times drift: to compare two versions, measure them in turns.

Needs Docker, Node, Chrome and Lighthouse 12 (`npx lighthouse@12` once puts
it in npx's cache). Ports 3000, 8000 and 9000 must be free.
"""

from __future__ import annotations

import argparse
import base64
import http.client
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
WEB = ROOT / "apps" / "web"
LIGHTHOUSE = "lighthouse@12"
PAGES = [
    "/",
    "/onboarding", "/today", "/today/{letter}", "/approvals", "/clients", "/clients/{thread}",
    "/leads", "/money", "/activity", "/settings", "/intake/{account}",
]
#: Measured signed out: signed in, it is only a redirect.
PUBLIC = {"/"}
#: Publishes what the browser and the web server have to reach.
PORTS = 'services:\n  api:\n    ports: ["8000:8000"]\n  fake:\n    ports: ["9000:9000"]\n'
WEB_ENV = {
    "NEXT_PUBLIC_API_URL": "http://localhost:8000",
    "NEXT_PUBLIC_SENTRY_DSN": "",
    "SUPABASE_URL": "http://localhost:9000",
    "SUPABASE_ANON_KEY": "fake",
}


def run(*args: str, **kwargs) -> str:
    done = subprocess.run(
        args, capture_output=True, text=True, encoding="utf-8", errors="replace", **kwargs
    )
    if done.returncode:
        sys.exit(f"{' '.join(args)} failed:\n{(done.stdout + done.stderr)[-3000:]}")
    return done.stdout


def call(url: str, body: object = None, method: str = "GET") -> bytes:
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(
        url, data=data, method=method, headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        return response.read()


def wait_for(url: str) -> None:
    for _ in range(60):
        try:
            call(url)
            return
        except OSError:
            time.sleep(1)
    sys.exit(f"{url} never answered")


def start_api(compose: list[str]) -> tuple[dict, dict, str, str]:
    """The stack with a seeded workspace and an empty one, each as
    `{user_id, token}`, and a thread and a waiting letter of the first."""
    run(*compose, "down", "-v", "--remove-orphans", cwd=ROOT)
    run(*compose, "up", "-d", "--build", "api", cwd=ROOT)
    wait_for("http://localhost:8000/health")
    user, new = str(uuid.uuid4()), str(uuid.uuid4())

    def psql(query: str) -> str:
        return run(
            *compose, "exec", "-T", "db", "psql", "-U", "postgres", "-tA", "-c", query, cwd=ROOT
        ).strip()

    psql(f"insert into account (id) values ('{user}'), ('{new}')")
    run(*compose, "exec", "-T", "api", "python", "scripts/seed_demo.py", "--account", user, cwd=ROOT)
    thread = psql(f"select id from thread where user_id = '{user}' order by created_at limit 1")
    # insert says "INSERT 0 1" after the id
    letter = psql(
        "insert into approval (user_id, action_type, risk, payload, rationale) values "
        f"('{user}', 'send_reply', 'medium', jsonb_build_object('thread_id', '{thread}', 'body', "
        "'Hi,\n\nThanks for writing. Monday works for me.\n\nMaya'), 'They asked for a date.') "
        "returning id"
    ).split()[0]
    workspaces = [{"user_id": each, "threads": []} for each in (user, new)]
    call("http://localhost:9000/targets", workspaces, "PUT")
    seeded, empty = json.loads(call("http://localhost:9000/targets"))
    return seeded, empty, thread, letter


def session_cookie(workspace: dict) -> str:
    """What @supabase/ssr would have stored after a sign-in."""
    user, token = workspace["user_id"], workspace["token"]
    session = {
        "access_token": token,
        "refresh_token": "none",
        "token_type": "bearer",
        "expires_in": 3600,
        "expires_at": int(time.time()) + 3600,
        "user": {"id": user, "aud": "authenticated", "role": "authenticated"},
    }
    value = base64.urlsafe_b64encode(json.dumps(session).encode()).decode().rstrip("=")
    return f"sb-localhost-auth-token=base64-{value}"


def server_times(path: str, cookie: str, requests: int = 20) -> dict[str, float]:
    first, whole = [], []
    for _ in range(requests):
        connection = http.client.HTTPConnection("localhost", 3000, timeout=30)
        started = time.perf_counter()
        connection.request("GET", path, headers={"Cookie": cookie})
        response = connection.getresponse()
        response.read(1)
        first.append(time.perf_counter() - started)
        response.read()
        whole.append(time.perf_counter() - started)
        connection.close()
        if response.status != 200:
            sys.exit(f"{path} answered {response.status}")
    return {
        "first_byte_ms": statistics.median(first) * 1000,
        "document_ms": statistics.median(whole) * 1000,
    }


#: A run takes about 20 s. One that is still going after this has hung.
LIGHTHOUSE_SECONDS = 150


def attempt(command: list[str], log: Path) -> None:
    """Run it, and take down everything it started if it hangs."""
    with log.open("w") as said:
        process = subprocess.Popen(command, stdout=said, stderr=subprocess.STDOUT)
    try:
        process.wait(LIGHTHOUSE_SECONDS)
    except subprocess.TimeoutExpired:
        if os.name == "nt":
            # ending npx alone leaves node and Chrome running
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)], capture_output=True)
        process.kill()
        process.wait()


def lighthouse(path: str, headers: Path, out: Path) -> dict[str, float | None]:
    out.unlink(missing_ok=True)
    # on Windows it can fail to delete Chrome's temporary folder after writing
    # the report, so the report is what says whether it worked
    command = [
        shutil.which("npx"), "--no-install", LIGHTHOUSE, f"http://localhost:3000{path}",
        "--only-categories=performance", "--output=json", f"--output-path={out}",
        f"--extra-headers={headers}", "--chrome-flags=--headless=new", "--quiet",
    ]
    log = out.with_suffix(".log")
    for _ in range(2):
        attempt(command, log)
        if out.exists():
            break
    else:
        sys.exit(f"lighthouse on {path} failed:\n{log.read_text(errors='replace')[-3000:]}")
    report = json.loads(out.read_text(encoding="utf-8"))
    audits = report["audits"]
    if not report["finalDisplayedUrl"].endswith(path):
        sys.exit(f"{path} ended at {report['finalDisplayedUrl']}")
    requests = audits["network-requests"]["details"]["items"]
    score = report["categories"]["performance"]["score"]

    def number(audit: str, unit: float = 1) -> float | None:
        # none of these three when Chrome finds no largest paint to time
        value = audits[audit].get("numericValue")
        return None if value is None else value / unit

    return {
        "score": None if score is None else score * 100,
        "fcp_s": number("first-contentful-paint", 1000),
        "lcp_s": number("largest-contentful-paint", 1000),
        "tbt_ms": number("total-blocking-time"),
        "cls": number("cumulative-layout-shift"),
        "js_kb": sum(r["transferSize"] for r in requests if r.get("resourceType") == "Script") / 1024,
    }


def median(values: list[float | None], places: int) -> str:
    measured = [v for v in values if v is not None]
    return f"{statistics.median(measured):.{places}f}" if measured else "-"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=3, help="lighthouse runs a page")
    parser.add_argument("--only", nargs="+", help="only pages whose path holds one of these")
    args = parser.parse_args()
    work = Path(tempfile.mkdtemp(prefix="clockwork-pages-"))
    ports = work / "ports.yaml"
    ports.write_text(PORTS)
    compose = ["docker", "compose", "-f", "compose.load.yaml", "-f", str(ports)]
    env = os.environ | WEB_ENV

    seeded, empty, thread, letter = start_api(compose)
    npm = shutil.which("npm")
    run(npm, "run", "build", cwd=WEB, env=env)
    # next itself, not `npm start`: on Windows ending npm leaves the server running
    web = subprocess.Popen(
        [shutil.which("node"), "node_modules/next/dist/bin/next", "start", "-p", "3000"],
        cwd=WEB, env=env, stdout=(work / "web.log").open("w"), stderr=subprocess.STDOUT,
    )
    try:
        wait_for("http://localhost:3000/signin")
        headers = work / "headers.json"
        print("| page | first byte ms | document ms | score | fcp s | lcp s | tbt ms | cls | js kB |")
        print("|---|---|---|---|---|---|---|---|---|", flush=True)
        for page in PAGES:
            if args.only and not any(
                part == page or (part != "/" and part in page) for part in args.only
            ):
                continue
            path = page.format(thread=thread, letter=letter, account=seeded["user_id"])
            # setting up is only shown to a workspace that has no profile
            cookie = "" if page in PUBLIC else session_cookie(
                empty if page == "/onboarding" else seeded)
            headers.write_text(json.dumps({"Cookie": cookie}))
            server = server_times(path, cookie)
            runs = [lighthouse(path, headers, work / "report.json") for _ in range(args.runs)]
            lab = " | ".join(
                median([r[key] for r in runs], places)
                for key, places in (
                    ("score", 0), ("fcp_s", 1), ("lcp_s", 1), ("tbt_ms", 0), ("cls", 3), ("js_kb", 0)
                )
            )
            print(
                f"| {page} | {server['first_byte_ms']:.0f} | {server['document_ms']:.0f} | {lab} |",
                flush=True,
            )
    finally:
        web.terminate()
        web.wait()
        run(*compose, "down", "-v", "--remove-orphans", cwd=ROOT)
        print(f"reports and the web log are in {work}", file=sys.stderr)


if __name__ == "__main__":
    main()
