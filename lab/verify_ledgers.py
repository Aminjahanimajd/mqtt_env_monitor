"""Check a stopped paired experiment against its original SQLite ledgers."""

import argparse
import contextlib
from pathlib import Path
import sqlite3
from uuid import UUID, uuid5

from .delivery_report import report, index


def check_db(path, record, expected):
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Missing regular ledger: {path.name}")
    identity = (record["uid"], record["policy"], record["role"])
    with contextlib.closing(
        sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    ) as db:
        db.execute("begin")
        if db.execute("pragma integrity_check").fetchall() != [("ok",)]:
            raise ValueError(f"Integrity failure: {path.name}")
        if db.execute("select run,policy,role from metadata").fetchall() != [identity]:
            raise ValueError(f"Wrong trial metadata: {path.name}")
        clocks = db.execute("select domain from timing").fetchall()
        if len(clocks) != 1 or not clocks[0][0].startswith("monotonic:"):
            raise ValueError(f"Missing boot reference: {path.name}")
        boot = UUID(clocks[0][0].split(":", 1)[1])
        table = "sent" if record["role"] == "sender" else "received"
        rows = db.execute("select * from " + table + " order by seq").fetchall()
        if rows != sorted(map(tuple, expected)):
            raise ValueError(f"Export disagrees with ledger: {path.name}")
        return boot


def verify(sender, receiver, blocks=5):
    """Both logs must have the study UUID as stem, beside their ledger folders."""
    study = UUID(sender.stem)
    if str(study) != sender.stem or sender.stem != receiver.stem:
        raise ValueError("Mismatched study identifiers")
    report(sender, receiver, blocks)
    count = 0
    for role, log in [("sender", sender), ("receiver", receiver)]:
        folder = log.parent / str(study)
        boots = set()
        expected = set()
        for (block, fault, policy), record in index(log, role).items():
            uid = str(uuid5(study, f"{block}:{fault}"))
            if record["uid"] != uid:
                raise ValueError("Trial does not belong to this study")
            entries = [(policy, record["rows"])]
            if role == "receiver" and policy == "split":
                entries = [
                    (policy, record["primary_rows"]),
                    ("spare", record["standby_rows"]),
                ]
            for suffix, data in entries:
                path = folder / (uid + suffix + ".db")
                expected.add(path)
                boots.add(check_db(path, record, data))
                count += 1
        if len(boots) != 1:
            raise ValueError(f"Mixed boots on {role}")
        if set(folder.glob("*.db")) != expected:
            raise ValueError(f"Unexpected ledger set on {role}")
    return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sender", type=Path)
    parser.add_argument("receiver", type=Path)
    parser.add_argument("--blocks", type=int, default=5)
    opts = parser.parse_args()
    print(verify(opts.sender, opts.receiver, opts.blocks), "ledgers verified")
