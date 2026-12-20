"""Apply db/*.sql in filename order, once each.

Applied files are recorded in schema_migrations (name, checksum). A file that
was already applied and has since changed is an error, not a re-run.

    DATABASE_URL=postgresql://... python scripts/migrate.py [--dir db] [--status]
"""

from __future__ import annotations

import argparse
import hashlib
import os
import sys
from pathlib import Path

import psycopg

DEFAULT_DIR = Path(__file__).resolve().parent.parent / "db"

CREATE_TABLE = """
create table if not exists schema_migrations (
    name text primary key,
    checksum text not null,
    applied_at timestamptz not null default now()
)
"""


def checksum(sql: str) -> str:
    return hashlib.sha256(sql.encode("utf-8")).hexdigest()


def migration_files(directory: Path) -> list[Path]:
    return sorted(directory.glob("*.sql"), key=lambda p: p.name)


def run(url: str, directory: Path, status_only: bool = False) -> int:
    files = migration_files(directory)
    if not files:
        print(f"no .sql files in {directory}", file=sys.stderr)
        return 1
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(CREATE_TABLE)
        applied = dict(conn.execute("select name, checksum from schema_migrations").fetchall())
        pending = []
        for f in files:
            sql = f.read_text(encoding="utf-8")
            if f.name in applied:
                if applied[f.name] != checksum(sql):
                    print(f"error: {f.name} changed after it was applied", file=sys.stderr)
                    return 1
                continue
            pending.append((f, sql))
        if status_only:
            print(f"applied {len(applied)}, pending {len(pending)}")
            for f, _ in pending:
                print(f"  pending {f.name}")
            return 0
        for f, sql in pending:
            with conn.transaction():
                conn.execute(sql)
                conn.execute(
                    "insert into schema_migrations (name, checksum) values (%s, %s)",
                    (f.name, checksum(sql)),
                )
            print(f"applied {f.name}")
        if not pending:
            print("up to date")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dir", type=Path, default=DEFAULT_DIR)
    parser.add_argument("--status", action="store_true", help="list pending, apply nothing")
    args = parser.parse_args()
    url = os.environ.get("DATABASE_URL")
    if not url:
        print("DATABASE_URL is not set", file=sys.stderr)
        return 1
    return run(url, args.dir, args.status)


if __name__ == "__main__":
    sys.exit(main())
