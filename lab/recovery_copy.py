"""Replay a durable trial on SQLite backup copies. Start the receiver first."""

import argparse
import contextlib
import json
import sqlite3
from pathlib import Path
from uuid import UUID

try:
    from .delivery import run
except ImportError:
    from delivery import run


def prepare(source, destination, uid, role, policy="durable"):
    if not source.is_file():
        raise FileNotFoundError(source)
    destination.touch(mode=0o600, exist_ok=False)
    with (
        contextlib.closing(
            sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)
        ) as a,
        contextlib.closing(sqlite3.connect(destination)) as b,
    ):
        if a.execute("select run,policy,role from metadata").fetchall() != [
            (uid, policy, role)
        ]:
            raise ValueError("incorrect source trial")
        a.backup(b)
        if b.execute("pragma integrity_check").fetchone() != ("ok",):
            raise ValueError("corrupt backup")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("role", choices=["sender", "receiver"])
    p.add_argument("source", type=Path)
    p.add_argument("db", type=Path)
    p.add_argument("run", type=lambda x: str(UUID(x)))
    p.add_argument("--port", type=int, default=19883)
    p.add_argument("--policy", choices=("durable", "dual", "split"), default="durable")
    p.add_argument("--backup-port", type=int, default=19885)
    args = p.parse_args()
    if (
        args.policy in ("dual", "split")
        and args.role == "sender"
        and (args.port == args.backup_port or not 1 <= args.backup_port <= 65535)
    ):
        p.error("choose a distinct backup port")
    prepare(args.source, args.db, args.run, args.role, args.policy)
    args.host = "127.0.0.1"
    args.wal = True
    args.start_utc = args.start_monotonic = 0
    args.count = 0
    args.seconds = 8
    args.grace = 4
    args.interval = 0.1
    run(args)
    with contextlib.closing(sqlite3.connect(args.db)) as db:
        table = "sent" if args.role == "sender" else "received"
        print(
            json.dumps(
                db.execute("select * from " + table + " order by seq").fetchall()
            )
        )


if __name__ == "__main__":
    main()
