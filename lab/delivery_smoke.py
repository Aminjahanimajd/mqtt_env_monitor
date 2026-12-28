"""Isolated localhost integration check. Needs mosquitto on PATH."""

import socket
import sqlite3
import subprocess as sp
import sys
import time
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4


def stop(child):
    if child.poll() is None:
        child.terminate()
    child.wait(timeout=5)


def trial(root, port, policy, fault):
    run = str(uuid4())

    def start(role):
        proc = sp.Popen(
            [
                sys.executable,
                "-m",
                "lab.delivery",
                role,
                policy,
                run,
                str(root / (run + role)),
                "--port",
                str(port),
                "--count",
                "30",
                "--interval",
                ".05",
                "--grace",
                "1.6",
            ],
            stdout=sp.PIPE,
            text=True,
        )
        if proc.stdout.readline().strip() != "READY":
            stop(proc)
            raise RuntimeError("client startup failed")
        return proc

    receiver = start("receiver")
    try:
        if fault == "offline":
            stop(receiver)
        else:
            lock = sqlite3.connect(root / (run + "receiver"))
            lock.execute("BEGIN EXCLUSIVE")
        sender = start("sender")
        try:
            time.sleep(0.45 if fault == "offline" else 1.25)
            if fault == "offline":
                receiver = start("receiver")
            else:
                lock.close()
            if sender.wait(timeout=15):
                raise RuntimeError("sender failed")
            time.sleep(0.15)
        finally:
            stop(sender)
    finally:
        stop(receiver)
    with closing(sqlite3.connect(root / (run + "receiver"))) as db:
        rows = db.execute("select seq,born,copies from received").fetchall()
    with closing(sqlite3.connect(root / (run + "sender"))) as db:
        sent = db.execute("select seq,born,ack from sent").fetchall()
    if fault == "locked" and "OperationalError" not in receiver.stdout.read():
        raise RuntimeError("no observed DB fault")
    unique = {(i, t) for i, t, _ in rows}
    issued = {(i, t) for i, t, _ in sent}
    confirmed = {(i, t) for i, t, a in sent if a}
    print(
        fault,
        policy,
        len(issued),
        len(unique),
        len(confirmed),
        sum(c - 1 for _, _, c in rows),
        flush=True,
    )
    if not (len(issued) == 30 and confirmed <= unique <= issued):
        raise RuntimeError("inconsistent ledgers")
    expect_all = policy == "durable" or (policy == "persistent" and fault == "offline")
    if (unique == issued) != expect_all:
        raise RuntimeError("unexpected recovery")


def main():
    with TemporaryDirectory() as d:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        proc = sp.Popen(["mosquitto", "-p", str(port)], cwd=d, stderr=sp.DEVNULL)
        try:
            time.sleep(0.4)
            if proc.poll() is not None:
                raise RuntimeError("broker unavailable")
            for policy in ["clean", "persistent", "durable"]:
                trial(Path(d), port, policy, "offline")
                trial(Path(d), port, policy, "locked")
        finally:
            stop(proc)


if __name__ == "__main__":
    main()
