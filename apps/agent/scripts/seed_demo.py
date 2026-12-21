"""Fill a workspace with the demo freelancer, for recordings.

The rows are the ones the "Try the demo" button writes (clockwork/demo.py),
so a recording shows the same screens on every take without depending on
job boards or a model provider being up. Every row is marked as demo data,
and `--wipe` removes only those.

    PYTHONPATH=src python scripts/seed_demo.py --account <id>
    PYTHONPATH=src python scripts/seed_demo.py --account <id> --wipe

The account is a signed-in user's id (Settings shows it in the intake link).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from clockwork import demo  # noqa: E402
from clockwork.db import as_user, close_pool, transaction  # noqa: E402
from clockwork.repo import accounts  # noqa: E402
from clockwork.repo.demo import wipe  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--account", required=True, help="workspace id to seed")
    parser.add_argument("--wipe", action="store_true", help="remove the demo rows and stop")
    args = parser.parse_args()

    with as_user(args.account), transaction() as conn:
        if not accounts.exists(conn, user_id=args.account):
            raise SystemExit(f"no workspace {args.account}: sign in once so it is made")
        removed = wipe(conn, user_id=args.account)  # re-seeding never doubles up
        if not args.wipe:
            demo.seed(conn, args.account)
    close_pool()
    print(f"wiped {removed} demo threads" if args.wipe else f"seeded {args.account}")


if __name__ == "__main__":
    main()
