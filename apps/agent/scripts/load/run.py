"""Load tests against compose.load.yaml, from the repository root:

    python apps/agent/scripts/load/run.py jobs [--messages 60] [--lanes 8]
    python apps/agent/scripts/load/run.py reads [--rates 10,20,40,80] [--seconds 30]

Each starts the stack with an empty database, seeds it, and prints what it
measured. `jobs` posts client replies as fast as they are taken and times the
queue draining. `reads` holds a rate of page reads, three times over, one rate
after another: a single run on a laptop can be anyone's (docs/measurements.md).
Docker only: the api and the worker have one processor each, and no model is
asked (fake.py).
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
import time

COMPOSE = ["docker", "compose", "-f", "compose.load.yaml"]
CONTAINERS = ("api", "worker", "db")


def compose(*args: str, check: bool = True) -> str:
    done = subprocess.run(
        [*COMPOSE, *args], capture_output=True, text=True, encoding="utf-8", errors="replace"
    )
    if check and done.returncode:
        sys.exit(f"docker compose {' '.join(args)} failed:\n{done.stderr[-2000:]}")
    return done.stdout


def sql(query: str) -> list[list[str]]:
    out = compose("exec", "-T", "db", "psql", "-U", "postgres", "-tA", "-F", "\t", "-c", query)
    return [line.split("\t") for line in out.splitlines() if line]


def cpu_stat() -> dict[str, dict[str, int]]:
    """Each container's cgroup counters since it started: processor time used,
    and in how many of its 100 ms periods it was held at its limit."""
    stats = {}
    for name in CONTAINERS:
        stat = compose("exec", "-T", name, "cat", "/sys/fs/cgroup/cpu.stat")
        stats[name] = {key: int(value) for key, value in (line.split() for line in stat.splitlines())}
    return stats


def k6(**env: object) -> dict:
    flags = [part for key, value in env.items() for part in ("-e", f"{key.upper()}={value}")]
    return json.loads(compose("run", "--rm", "-T", *flags, "k6", "run", "-q", "/load/load.js"))


def start(workspaces: int, threads: int) -> None:
    compose("down", "-v", "--remove-orphans")
    compose("up", "-d", "--build", "api", "worker")
    for _ in range(60):
        if "Application startup complete" in compose("logs", "api"):
            break
        time.sleep(1)
    compose(
        "exec", "-T", "-e", f"WORKSPACES={workspaces}", "-e", f"THREADS={threads}",
        "api", "python", "scripts/load/seed.py",
    )
    # the first requests fetch the signing keys and open the pool
    k6(scenario="reads", rate=5, seconds=5)


def waiting() -> int:
    return int(sql("select count(*) from job where status in ('queued', 'leased')")[0][0])


def costliest(how_many: int = 8) -> None:
    """The statements the database spent longest on, since the last reset."""
    rows = sql(
        f"""
        select calls, round(total_exec_time), left(regexp_replace(query, '\\s+', ' ', 'g'), 90)
        from pg_stat_statements order by total_exec_time desc limit {how_many}
        """
    )
    total = sql("select round(sum(total_exec_time)), sum(calls) from pg_stat_statements")[0]
    print(f"  statements: {total[1]} calls, {total[0]} ms in all. the costliest:")
    for calls, ms, query in rows:
        print(f"    {calls:>7} calls {ms:>7} ms  {query}")


def jobs(args: argparse.Namespace) -> None:
    if args.lanes:
        os.environ["WORKER_LANES"] = str(args.lanes)
    start(args.workspaces, args.messages // args.workspaces + 1)
    sql("create extension if not exists pg_stat_statements")
    sql("select pg_stat_statements_reset()")
    size = "select pg_database_size(current_database())"
    bytes_before, cpu_before = int(sql(size)[0][0]), cpu_stat()
    posted = k6(scenario="messages", messages=args.messages)
    deadline = time.monotonic() + 900
    while waiting() and time.monotonic() < deadline:
        time.sleep(2)
    cpu_after = cpu_stat()

    done, dead, retried, span, lag50, lag95, took50, took95 = sql(
        """
        select count(*) filter (where status = 'succeeded'),
               count(*) filter (where status <> 'succeeded'),
               count(*) filter (where attempts > 1),
               extract(epoch from max(finished_at) - min(created_at)),
               percentile_cont(0.5) within group (order by extract(epoch from leased_at - created_at)),
               percentile_cont(0.95) within group (order by extract(epoch from leased_at - created_at)),
               percentile_cont(0.5) within group (order by extract(epoch from finished_at - leased_at)),
               percentile_cont(0.95) within group (order by extract(epoch from finished_at - leased_at))
        from job where kind = 'run_agent'
        """
    )[0]
    requests, tokens = sql(
        "select sum(requests), sum(input_tokens + output_tokens) from token_ledger"
    )[0]
    drafts = int(sql("select count(*) from approval where status = 'pending'")[0][0])
    grown = int(sql(size)[0][0]) - bytes_before
    n = int(done)

    lanes = os.environ.get("WORKER_LANES", "8")
    print(f"{args.messages} replies, {args.workspaces} workspaces, {lanes} lanes")
    print(f"  posting: p95 {posted['http_req_duration']['values']['p(95)']:.0f} ms")
    print(f"  jobs: {n} succeeded, {dead} not, {retried} retried, {drafts} drafts")
    print(f"  drained in {float(span):.0f} s: {n / float(span):.2f} jobs/s")
    print(f"  waited for a lane: p50 {float(lag50):.1f} s, p95 {float(lag95):.1f} s")
    print(f"  one job: p50 {float(took50):.1f} s, p95 {float(took95):.1f} s")
    print(f"  per job: {int(requests) / n:.1f} model calls, {int(tokens) / n:.0f} fake tokens,"
          f" {grown / n / 1024:.0f} KB of database")
    for name in CONTAINERS:
        def grew(key: str) -> int:
            return cpu_after[name][key] - cpu_before[name][key]

        used = grew("usage_usec") / 1e6
        held = grew("nr_throttled") / max(grew("nr_periods"), 1)
        print(f"  {name} cpu: {used / n * 1000:.0f} ms per job, {used / float(span):.2f} cores,"
              f" at its limit in {held:.0%} of periods")
    costliest()


def reads(args: argparse.Namespace) -> None:
    start(args.workspaces, 50)
    print(f"the median of {args.repeat} runs of {args.seconds} s at each rate")
    print("asked/s  served/s  p50 ms  p95 ms  (p95 of each)    failed  dropped  api cores"
          "  db cores  api cpu ms")
    for rate in args.rates:
        runs = [_read_at(rate, args.seconds) for _ in range(args.repeat)]
        middle = {key: statistics.median(run[key] for run in runs) for key in runs[0]}
        each = " ".join(f"{run['p95']:.0f}" for run in runs)
        print(f"{rate:7}  {middle['served']:8.1f}  {middle['p50']:6.0f}  {middle['p95']:6.0f}"
              f"  {each:15}  {middle['failed']:6.1%}  {middle['dropped']:7.0f}"
              f"  {middle['api']:9.2f}  {middle['db']:8.2f}  {middle['cpu_ms']:10.1f}")


def _read_at(rate: int, seconds: int) -> dict[str, float]:
    before = cpu_stat()
    metrics = k6(scenario="reads", rate=rate, seconds=seconds)
    after = cpu_stat()
    duration = metrics["http_req_duration"]["values"]
    count = metrics["http_reqs"]["values"]["count"] - 1  # less setup's one
    api, db = ((after[n]["usage_usec"] - before[n]["usage_usec"]) / 1e6 for n in ("api", "db"))
    # k6 takes a few seconds to start, so cores are over the load itself
    return {
        "served": count / seconds,
        "p50": duration["med"],
        "p95": duration["p(95)"],
        "failed": metrics["http_req_failed"]["values"]["rate"],
        "dropped": metrics.get("dropped_iterations", {}).get("values", {}).get("count", 0),
        "api": api / seconds,
        "db": db / seconds,
        "cpu_ms": api / max(count, 1) * 1000,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("what", choices=["jobs", "reads"])
    parser.add_argument("--workspaces", type=int, default=20)
    parser.add_argument("--messages", type=int, default=60)
    parser.add_argument("--rates", type=lambda s: [int(r) for r in s.split(",")],
                        default=[10, 20, 40, 80])
    parser.add_argument("--seconds", type=int, default=30)
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--lanes", type=int, help="WORKER_LANES for the jobs test")
    args = parser.parse_args()
    {"jobs": jobs, "reads": reads}[args.what](args)


if __name__ == "__main__":
    main()
