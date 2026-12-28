"""Build a read-only analysis view of two stopped split recorders on the same host."""

import argparse
import contextlib
import os
from pathlib import Path
import sqlite3
import tempfile

from .paired import merged


def snapshot(path):
    with contextlib.closing(
        sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    ) as db:
        db.execute("begin")
        if db.execute("pragma integrity_check").fetchall() != [("ok",)]:
            raise ValueError("Recorder integrity failure")
        info = db.execute("select run,policy,role from metadata").fetchall()
        domain = db.execute("select domain from timing").fetchall()
        if (
            len(info) != 1
            or info[0][1:] != ("split", "receiver")
            or len(domain) != 1
            or not domain[0][0].startswith("monotonic:")
        ):
            raise ValueError("Expected a split receiver with a boot identifier")
        rows = db.execute("select seq,born,arrival,copies from received").fetchall()
        if any(type(n) is not int or n <= 0 for row in rows for n in row):
            raise ValueError("Invalid receiver data")
        return (info[0][0], domain[0][0]), rows


def consolidate(first, second, output):
    if first.samefile(second):
        raise ValueError("Two distinct ledger files required")
    meta, a = snapshot(first)
    other, b = snapshot(second)
    if meta != other:
        raise ValueError("Mismatched trial or clock domain")
    union = merged(a, b)
    counts = {seq: n for seq, _, _, n in a}
    fd, name = tempfile.mkstemp(dir=output.parent)
    os.close(fd)
    try:
        with contextlib.closing(sqlite3.connect(name)) as out, out:
            out.execute("create table source(run text,domain text)")
            out.execute("insert into source values(?,?)", meta)
            out.execute(
                "create table observations(seq integer primary key,born integer,first_arrival integer,primary_count integer,standby_count integer)"
            )
            out.executemany(
                "insert into observations values(?,?,?,?,?)",
                (
                    (seq, born, arrival, counts.get(seq, 0), n - counts.get(seq, 0))
                    for seq, born, arrival, n in union
                ),
            )
        os.link(name, output)
    finally:
        os.unlink(name)
    return len(union)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for field in ("primary", "standby", "output"):
        p.add_argument(field, type=Path)
    args = p.parse_args()
    print(consolidate(args.primary, args.standby, args.output), "unique observations")
