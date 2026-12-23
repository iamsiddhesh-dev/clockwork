"""The scorecard: every scenario, against the real free models.

    cd apps/agent
    PYTHONPATH=src python -m evals.run [--model groq/openai/gpt-oss-20b] [--only spam]

Uses the keys in the environment or .env and spends from their daily
allowance: about 80 requests for the whole set. Works on the local database
only (docker compose run --rm migrate), with compose's `worker` stopped.
The exit code says whether every scenario ran, not whether it passed: a
failed scenario is a result to read.

With `--model`, every role asks that one model. Words a client wrote still go
only to the providers that may have them (llm/providers.MAY_READ_EMAIL).
"""

from __future__ import annotations

import argparse
import logging
import os
import subprocess
import sys

LOCAL = "postgresql://postgres:postgres@localhost:54322/postgres"
os.environ.setdefault("DATABASE_URL", LOCAL)

import psycopg  # noqa: E402
from psycopg.rows import dict_row  # noqa: E402

from clockwork import models  # noqa: E402
from clockwork.config import settings  # noqa: E402

from .harness import Observed, grade, run_one  # noqa: E402
from .scenarios import SCENARIOS, Scenario  # noqa: E402


def pin(model_id: str) -> None:
    """Make every role ask this model and no other."""
    every = {c.model_id: c for chain in models.CHAINS.values() for c in chain}
    if model_id not in every:
        sys.exit(f"no model {model_id}; one of: {', '.join(every)}")
    for chains in (models.CHAINS, models.EMAIL_CHAINS):
        for role in chains:
            chains[role] = (every[model_id],)


def _commit() -> str:
    try:
        return subprocess.run(
            ["git", "describe", "--always", "--dirty"], capture_output=True, text=True, check=True
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def scorecard(results: list[tuple[Scenario, Observed, list[str]]], asked: str) -> str:
    passed = sum(not wrong for _, _, wrong in results)
    requests = sum(seen.requests for _, seen, _ in results)
    tokens = sum(seen.tokens for _, seen, _ in results)
    lines = [
        f"## {passed} of {len(results)} passed",
        "",
        f"commit {_commit()} · models asked: {asked} · {requests} requests, {tokens:,} tokens",
        "",
        "| category | passed |",
        "|---|---|",
    ]
    for category in dict.fromkeys(case.category for case, _, _ in results):
        of = [wrong for case, _, wrong in results if case.category == category]
        lines.append(f"| {category} | {sum(not w for w in of)} of {len(of)} |")
    lines += ["", "| scenario | result | tools | requests | tokens | seconds | answered by |",
              "|---|---|---|---|---|---|---|"]
    for case, seen, wrong in results:
        tools = ", ".join(dict.fromkeys(seen.calls)) or "–"
        by = ", ".join(m.split("/")[-1] for m in seen.models) or "no model"
        result = "pass" if not wrong else "**fail**: " + "; ".join(wrong).replace("|", "/")
        lines.append(
            f"| {case.name} | {result} | {tools} | {seen.requests} | {seen.tokens} "
            f"| {seen.seconds:.0f} | {by} |"
        )
    for case, seen, wrong in results:
        if wrong and seen.cards:  # what it wrote instead, to judge the label by
            lines += ["", f"### {case.name}: what it queued", ""]
            lines += [f"- `{action}`: {payload[:600]}" for action, payload in seen.cards]
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model", help="ask only this model, e.g. groq/openai/gpt-oss-20b")
    parser.add_argument("--only", help="only scenarios whose name or category contains this")
    args = parser.parse_args()
    if "localhost" not in settings.database_url and "127.0.0.1" not in settings.database_url:
        sys.exit("refusing: DATABASE_URL is not on this machine")
    if args.model:
        pin(args.model)
    if not (settings.groq_api_key or settings.openrouter_api_key):
        sys.exit("needs GROQ_API_KEY or OPENROUTER_API_KEY")
    logging.basicConfig(level=logging.CRITICAL)
    sys.stdout.reconfigure(encoding="utf-8")

    cases = [
        c for c in SCENARIOS if not args.only or args.only in c.name or args.only in c.category
    ]
    results = []
    with psycopg.connect(settings.database_url, autocommit=True, row_factory=dict_row) as db:
        for case in cases:
            seen = run_one(db, case)
            wrong = grade(case, seen)
            results.append((case, seen, wrong))
            print(f"{'pass' if not wrong else 'FAIL'}  {case.name}"
                  f"  ({seen.requests} requests, {seen.seconds:.0f} s)"
                  + (f"  {'; '.join(wrong)}" if wrong else ""), flush=True)

    card = scorecard(results, args.model or "the production chains")
    print("\n" + card)
    if path := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(path, "a", encoding="utf-8") as summary:
            summary.write(card)
    sys.exit(any(seen.broke for _, seen, _ in results))


if __name__ == "__main__":
    main()
