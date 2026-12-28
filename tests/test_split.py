"""Exercise failover with two dedicated loopback brokers and independent ledgers."""

import contextlib
from pathlib import Path
import shutil
import socket
import sqlite3
import subprocess as sp
import sys
import time
import uuid
import pytest
from lab.paired import merged


def test_union():
    assert merged([(1, 10, 20, 2)], [(1, 10, 15, 1), (2, 30, 40, 1)]) == [
        (1, 10, 15, 3),
        (2, 30, 40, 1),
    ]
    with pytest.raises(ValueError):
        merged([(1, 10, 20, 2)], [(1, 11, 15, 1)])


def free():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.mark.skipif(not shutil.which("mosquitto"), reason="requires Mosquitto")
def test_independent_recorder(tmp_path):
    primary, secondary = free(), free()
    while primary == secondary:
        secondary = free()
    uid = str(uuid.uuid4())
    runner = str(Path(__file__).resolve().parents[1] / "lab" / "delivery.py")
    procs = []

    def launch(*args):
        p = sp.Popen(args, cwd=tmp_path, stdout=sp.DEVNULL, stderr=sp.DEVNULL)
        procs.append(p)
        return p

    def rows(name, table):
        with contextlib.closing(sqlite3.connect(tmp_path / name)) as db:
            return db.execute("select * from " + table).fetchall()

    try:
        for port in (primary, secondary):
            launch("mosquitto", "-p", str(port))
        time.sleep(0.4)
        assert all(p.poll() is None for p in procs)
        for port, db in [(primary, "first"), (secondary, "second")]:
            launch(
                sys.executable,
                runner,
                "receiver",
                "split",
                uid,
                db,
                "--port",
                str(port),
                "--seconds",
                "18",
                "--wal",
            )
        time.sleep(1.2)
        assert all(p.poll() is None for p in procs)
        with contextlib.closing(sqlite3.connect(tmp_path / "first")) as db:
            db.execute("BEGIN EXCLUSIVE")
            sender = launch(
                sys.executable,
                runner,
                "sender",
                "split",
                uid,
                "sent.db",
                "--port",
                str(primary),
                "--backup-port",
                str(secondary),
                "--count",
                "15",
                "--grace",
                "2",
                "--wal",
            )
            assert sender.wait(timeout=12) == 0
            tx = rows("sent.db", "sent")
            backup = rows("second", "received")
            assert len(backup) == len(tx) == 15
            assert all(row[3] is not None for row in tx)
            assert {r[:2] for r in tx} == {r[:2] for r in backup}
    finally:
        for p in reversed(procs):
            if p.poll() is None:
                p.kill()
            p.wait(timeout=4)


def test_consolidation(tmp_path, monkeypatch):
    from lab.delivery import Ledger
    from lab.consolidate import consolidate

    def create(name, run="test", boot="a"):
        path = tmp_path / name
        monkeypatch.setattr("lab.delivery.domain", lambda: "monotonic:" + boot)
        db = Ledger(path, run, "split", "receiver")
        db.store(1, 10)
        if name == "b":
            db.store(2, 20)
        db.db.close()
        return path

    a, b = create("a"), create("b")
    out = tmp_path / "union"
    assert consolidate(a, b, out) == 2
    with contextlib.closing(sqlite3.connect(out)) as db:
        assert db.execute(
            "select primary_count,standby_count from observations order by seq"
        ).fetchall() == [(1, 1), (0, 1)]
    with pytest.raises(FileExistsError):
        consolidate(a, b, out)
    with pytest.raises(ValueError):
        consolidate(a, a, tmp_path / "dup")
    with pytest.raises(ValueError):
        consolidate(a, create("c", boot="b"), tmp_path / "boot")
    with pytest.raises(ValueError):
        consolidate(a, create("d", run="mixed"), tmp_path / "mixed")
