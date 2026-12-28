"""Synthetic QoS 1 experiment. Use a dedicated test broker only."""

import argparse
import json
import os
import sqlite3
import time
from pathlib import Path
from threading import Event
from uuid import UUID

import paho.mqtt.client as mqtt


# Lab ledgers use a single clock domain for issue and confirmation.
# Never compare monotonic timestamps across unrelated hosts or reboots.
clock_ns = time.monotonic_ns if os.getenv("PAIRED_MONOTONIC") == "1" else time.time_ns


class Ledger:
    def __init__(self, path, run, policy, role, wal=False):
        self.db = sqlite3.connect(path, timeout=0.25, check_same_thread=False)
        self.db.execute(
            "PRAGMA journal_mode=WAL" if wal else "PRAGMA journal_mode=DELETE"
        )
        self.db.executescript("""
  PRAGMA synchronous=FULL;
  CREATE TABLE IF NOT EXISTS metadata (id integer primary key, run, policy, role);
  CREATE TABLE IF NOT EXISTS sent (seq integer primary key, born integer, attempts integer default 0, ack integer);
  CREATE TABLE IF NOT EXISTS received (seq integer primary key, born integer, arrival integer, copies integer default 1);
  """)
        with self.db:
            self.db.execute(
                "insert or ignore into metadata values(1,?,?,?)", (run, policy, role)
            )
            if self.db.execute("select run,policy,role from metadata").fetchone() != (
                run,
                policy,
                role,
            ):
                raise ValueError("use a separate ledger")

    def issue(self):
        with self.db:
            return self.db.execute(
                "insert into sent(born) values(?)", (clock_ns(),)
            ).lastrowid

    def store(self, seq, born):
        with self.db:
            self.db.execute(
                "insert into received(seq,born,arrival) values(?,?,?) on conflict(seq) do update set copies=copies+1",
                (seq, born, clock_ns()),
            )
            if self.db.execute(
                "select born from received where seq=?", (seq,)
            ).fetchone() != (born,):
                raise ValueError("conflicting sequence")

    def confirm(self, seq, born):
        with self.db:
            self.db.execute(
                "update sent set ack=? where seq=? and born=? and ack is null",
                (clock_ns(), seq, born),
            )

    def pending(self):
        return self.db.execute(
            "select seq,born from sent where ack is null order by attempts,seq limit 64"
        ).fetchall()


def run(args):
    from queue import Empty, Full, Queue

    confirmations = Queue(512)
    receiver = args.role == "receiver"
    ledger = Ledger(args.db, args.run, args.policy, args.role, args.wal)
    persistent = receiver and args.policy != "clean"
    prefix = "delivery/" + args.run + "/" + args.policy + "/"
    ready = Event()
    client = mqtt.Client(
        mqtt.CallbackAPIVersion.VERSION2,
        client_id=prefix + args.role,
        clean_session=not persistent,
        protocol=mqtt.MQTTv311,
    )
    client.max_queued_messages_set(256)

    def connect(c, u, flags, reason, props):
        if reason.is_failure:
            return
        c.subscribe(prefix + ("data" if receiver else "ack"), qos=1)

    def subscribed(c, u, mid, reasons, props):
        if reasons and not reasons[0].is_failure:
            ready.set()

    def message(c, u, msg):
        if msg.retain or len(msg.payload) > 128:
            return
        try:
            seq, born = json.loads(msg.payload)
            if not all(type(v) == int and 0 < v < 2**63 for v in (seq, born)):
                return
            if receiver:
                ledger.store(seq, born)
                c.publish(prefix + "ack", msg.payload, qos=1)
            else:
                confirmations.put_nowait((seq, born))
        except (ValueError, TypeError, Full, sqlite3.OperationalError) as error:
            print(
                json.dumps({"event": type(error).__name__, "clock_ns": clock_ns()}),
                flush=True,
            )

    client.on_connect = connect
    client.on_subscribe = subscribed
    client.on_disconnect = lambda *_: ready.clear()
    client.on_message = message
    client.connect_async(args.host, args.port, keepalive=10)
    client.loop_start()
    try:
        if not ready.wait(15):
            raise TimeoutError("no subscription")
        print("READY", flush=True)

        def drain():
            for _ in range(512):
                try:
                    ledger.confirm(*confirmations.get_nowait())
                except Empty:
                    break

        def send(seq, born):
            with ledger.db:
                ledger.db.execute(
                    "update sent set attempts=attempts+1 where seq=?", (seq,)
                )
            if ready.is_set():
                client.publish(prefix + "data", json.dumps([seq, born]), qos=1)

        if receiver:
            time.sleep(args.seconds)
            return
        if args.start_monotonic:
            time.sleep(max(0, args.start_monotonic - time.monotonic()))
        elif args.start_utc:
            time.sleep(max(0, args.start_utc - time.time()))
        start = time.monotonic()
        next_retry = start + 1
        for i in range(args.count):
            time.sleep(max(0, start + i * args.interval - time.monotonic()))
            drain()
            seq = ledger.issue()
            send(
                seq,
                ledger.db.execute(
                    "select born from sent where seq=?", (seq,)
                ).fetchone()[0],
            )
            if (
                args.policy == "durable"
                and ready.is_set()
                and time.monotonic() >= next_retry
            ):
                for n, b in ledger.pending():
                    if n != seq:
                        send(n, b)
                next_retry = time.monotonic() + 1
        end = time.monotonic() + args.grace
        while time.monotonic() < end:
            drain()
            if (
                args.policy == "durable"
                and ready.is_set()
                and time.monotonic() >= next_retry
            ):
                for row in ledger.pending():
                    send(*row)
                next_retry = time.monotonic() + 1
            time.sleep(0.025)
        drain()
        print(
            ledger.db.execute(
                "select count(*),count(ack),sum(attempts) from sent"
            ).fetchone()
        )
    finally:
        client.disconnect()
        client.loop_stop()
        ledger.db.close()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("role", choices=["receiver", "sender"])
    p.add_argument("policy", choices=["clean", "persistent", "durable"])
    p.add_argument("run", type=lambda x: str(UUID(x)))
    p.add_argument("db", type=Path)
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=18883)
    p.add_argument("--seconds", type=int, default=90)
    p.add_argument("--count", type=int, default=200)
    p.add_argument("--interval", type=float, default=0.1)
    p.add_argument("--grace", type=float, default=10)
    p.add_argument("--wal", action="store_true")
    group = p.add_mutually_exclusive_group()
    group.add_argument("--start-utc", type=float, default=0)
    group.add_argument("--start-monotonic", type=float, default=0)
    args = p.parse_args()
    if not (
        1 <= args.count <= 100000
        and 0.01 <= args.interval <= 5
        and 0 <= args.grace <= 600
        and 1 <= args.seconds <= 86400
    ):
        p.error("invalid run bounds")
    run(args)


if __name__ == "__main__":
    main()
