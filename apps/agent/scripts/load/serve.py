"""The api or the worker, with fake.py in place of the model providers.

    python scripts/load/serve.py api|worker

The app has no setting for where the providers are, on purpose: a client's
words go to those addresses. So this swaps them in the process before starting
it, and nothing deployed can be told to do the same. Each free allowance is
made too large to run out, so that what is measured is the app. Its buckets
are still there and still locked at every call, as they are in production.
"""

from __future__ import annotations

import os
import sys
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]

from clockwork import models  # noqa: E402
from clockwork.llm import providers  # noqa: E402

PLENTY = 10**12


def point_at_fake(url: str) -> None:
    for name in providers.BASE_URLS:
        providers.BASE_URLS[name] = f"{url}/{name}"
    for chains in (models.CHAINS, models.EMAIL_CHAINS):
        for role, chain in chains.items():
            chains[role] = tuple(replace(c, budget=_roomy(c.budget)) for c in chain)


def _roomy(budget: providers.Budget) -> providers.Budget:
    return replace(budget, **{m: PLENTY for m, limit in budget.limits().items() if limit})


def main(what: str) -> None:
    point_at_fake(os.environ["FAKE_URL"])
    if what == "api":
        import uvicorn

        from app import app  # sets up logging, as the deployed entry point does

        uvicorn.run(app, host="0.0.0.0", port=8000, log_config=None)
    elif what == "worker":
        from clockwork import worker

        worker.main()
    else:
        sys.exit(f"api or worker, not {what}")


if __name__ == "__main__":
    main(sys.argv[1])
