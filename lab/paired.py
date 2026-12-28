"""Matched physical pilot. Start both roles with the same nominal monotonic origin and UUID."""

import contextlib
import json
import os
import random
import select
import socket
import sqlite3
import subprocess as sp
import sys
import threading
import time
import uuid
from pathlib import Path

loopback = os.getenv("PAIRED_LOOPBACK") == "1"
primary_port = 29883 if loopback else 19883
proxy_port = primary_port + 1
backup_port = primary_port + 2
policies = [
    "dual" if os.getenv("PAIRED_DUAL") == "1" else "clean",
    "persistent",
    "durable",
]
if os.getenv("PAIRED_SPLIT") == "1":
    policies = ["split", "dual", "durable"]


def merged(primary, standby):
    """Union of committed identities, with all repeat arrivals counted."""
    records = {}
    for seq, born, arrival, copies in [*primary, *standby]:
        if seq in records:
            previous, stamp, count = records[seq]
            if previous != born:
                raise ValueError("Conflicting recorder identity")
            arrival = min(stamp, arrival)
            copies += count
        records[seq] = (born, arrival, copies)
    return [(seq, *values) for seq, values in sorted(records.items())]


faults = ["baseline", "receiver", "broker", "publisher", "link", "lock", "cpu"]


def wait(t):
    time.sleep(max(0, t - time.monotonic()))


def proxy(stop, paused):
    def relay(s):
        try:
            with (
                s,
                socket.create_connection(("127.0.0.1", primary_port), timeout=2) as t,
            ):
                while not paused.is_set() and not stop.is_set():
                    for sock in select.select([s, t], [], [], 0.03)[0]:
                        data = sock.recv(8192)
                        if not data:
                            return
                        (s if sock is t else t).sendall(data)
        except OSError:
            pass

    with socket.socket() as srv:
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("127.0.0.1", proxy_port))
        srv.listen()
        srv.settimeout(0.1)
        while not stop.is_set():
            try:
                s, _ = srv.accept()
            except TimeoutError:
                continue
            if paused.is_set():
                s.close()
            else:
                threading.Thread(target=relay, args=(s,), daemon=True).start()


def kill(p):
    if p.poll() is None:
        p.terminate()
    p.wait(timeout=4)


def main(role, start, study, blocks, offset=0.0):
    os.environ["PAIRED_MONOTONIC"] = "1"
    tx = role == "sender"
    broker = None
    paused = threading.Event()
    stop = threading.Event()
    directory = Path(study)
    directory.mkdir()
    log = (directory / (role + ".log")).open("a")
    clients = {}

    def launch(*args):
        return sp.Popen(args, stdout=log, stderr=log)

    def boot():
        return launch("./pkg/usr/sbin/mosquitto", "-p", str(primary_port))

    spare = None
    secondary = None
    if tx:
        broker = boot()
    else:
        threading.Thread(target=proxy, args=(stop, paused), daemon=True).start()
    rng = random.Random(2812)
    try:
        if tx and "dual" in policies:
            secondary = launch("./pkg/usr/sbin/mosquitto", "-p", str(backup_port))
        for block in range(blocks):
            for j, fault in enumerate(rng.sample(faults, len(faults))):
                nominal = start + (block * 7 + j) * 9
                target = nominal + offset
                uid = str(uuid.uuid5(uuid.UUID(study), f"{block}:{fault}"))
                order = rng.sample(policies, 3)

                def db(p):
                    return directory / (uid + p + ".db")

                def begin(n=24, restart=False):
                    for p in order:
                        clients[p] = launch(
                            sys.executable,
                            "delivery.py",
                            role,
                            p,
                            uid,
                            str(db(p)),
                            "--port",
                            str(primary_port if tx else proxy_port),
                            "--backup-port",
                            str(backup_port),
                            "--count",
                            str(n),
                            "--interval",
                            ".075",
                            "--grace",
                            "2.3",
                            "--seconds",
                            "14",
                            "--wal",
                            "--start-monotonic",
                            str(0 if restart else target),
                        )

                def halt():
                    for p in clients.values():
                        kill(p)

                wait(target - (0.8 if tx else 1.65))
                flags = sp.check_output(
                    ["vcgencmd", "get_throttled"], text=True
                ).strip()
                temp = int(Path("/sys/class/thermal/thermal_zone0/temp").read_text())
                if int(flags.split("=")[1], 16) & 15 or temp >= 74000:
                    raise RuntimeError("thermal or power event")
                if secondary is not None and secondary.poll() is not None:
                    raise RuntimeError("standby broker exited")
                if tx and broker.poll() is not None:
                    raise RuntimeError("broker exited")
                if time.monotonic() > target + 0.25:
                    raise RuntimeError("schedule overrun")
                if not tx and "split" in policies:
                    spare = launch(
                        sys.executable,
                        "delivery.py",
                        role,
                        "split",
                        uid,
                        str(db("spare")),
                        "--port",
                        str(backup_port),
                        "--seconds",
                        "14",
                        "--wal",
                    )
                begin(10 if tx and fault == "publisher" else 24)
                wait(target + 0.55 if fault != "publisher" else target + 1.15)
                if any(p.poll() is not None for p in clients.values()):
                    raise RuntimeError("early exit")
                onset = time.monotonic()
                locks = []
                if tx and fault == "broker":
                    kill(broker)
                if tx and fault == "publisher":
                    halt()
                if not tx:
                    if fault == "receiver":
                        halt()
                    if fault == "link":
                        paused.set()
                    if fault == "lock":
                        for p in order:
                            con = sqlite3.connect(db(p), timeout=0.5)
                            con.execute("BEGIN EXCLUSIVE")
                            locks.append(con)
                    if fault == "cpu":
                        workers = [
                            launch(
                                sys.executable,
                                "-c",
                                "import time;t=time.monotonic()+1.1\nwhile time.monotonic()<t: pass",
                            )
                            for _ in range(6)
                        ]
                wait(onset + 1.1)
                if tx and fault == "broker":
                    broker = boot()
                if tx and fault == "publisher":
                    begin(14, True)
                if not tx:
                    if fault == "link":
                        paused.clear()
                    if fault == "receiver":
                        begin()
                    for con in locks:
                        con.close()
                    if fault == "cpu":
                        for w in workers:
                            w.wait(timeout=2)
                restored = time.monotonic()
                wait(target + 7.1)
                if tx:
                    for proc in clients.values():
                        if proc.wait(timeout=1) != 0:
                            raise RuntimeError("sender failed")
                else:
                    if any(proc.poll() is not None for proc in clients.values()):
                        raise RuntimeError("receiver failed")
                    halt()
                    if spare is not None:
                        if spare.poll() is not None:
                            raise RuntimeError("Backup receiver failed")
                        kill(spare)
                        spare = None
                for p in order:
                    with contextlib.closing(sqlite3.connect(db(p))) as con:
                        if con.execute("pragma integrity_check").fetchone() != ("ok",):
                            raise RuntimeError("ledger damage")
                        rows = con.execute(
                            "select * from " + ("sent" if tx else "received")
                        ).fetchall()
                    parts = {}
                    if not tx and p == "split":
                        with contextlib.closing(sqlite3.connect(db("spare"))) as other:
                            if other.execute("pragma integrity_check").fetchone() != (
                                "ok",
                            ):
                                raise RuntimeError("Backup ledger damage")
                            backup = other.execute("select * from received").fetchall()
                        parts = dict(primary_rows=rows, standby_rows=backup)
                        rows = merged(rows, backup)
                    print(
                        json.dumps(
                            dict(
                                role=role,
                                block=block,
                                uid=uid,
                                fault=fault,
                                policy=p,
                                order=order,
                                target=nominal,
                                adjustment=offset,
                                onset=onset - offset,
                                restored=restored - offset,
                                temp=temp,
                                flags=flags,
                                rows=rows,
                                **parts,
                            )
                        ),
                        flush=True,
                    )
    finally:
        stop.set()
        if spare is not None:
            kill(spare)
        for proc in clients.values():
            kill(proc)
        if broker:
            kill(broker)
        if secondary:
            kill(secondary)
        log.close()


if __name__ == "__main__":
    main(
        sys.argv[1],
        float(sys.argv[2]),
        str(uuid.UUID(sys.argv[3])),
        int(sys.argv[4]),
        float(sys.argv[5]) if len(sys.argv) > 5 else 0.0,
    )
